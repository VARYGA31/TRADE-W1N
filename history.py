"""Local historical range experiment. No execution or online predictions."""
import json
import math
import random
from decimal import Decimal
from statistics import median, mean
from datetime import datetime, timezone

DAY = 1440
VERSION = "range-1"


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS candles(
      asset TEXT, t INTEGER, o TEXT, h TEXT, l TEXT, c TEXT, volume TEXT, quote TEXT,
      PRIMARY KEY(asset,t)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS range_runs(
      version TEXT, asset TEXT, span INTEGER, end_minute INTEGER,
      train_n INTEGER, test_n INTEGER, mae REAL, naive_mae REAL, weights TEXT,
      PRIMARY KEY(version,asset,span,end_minute));
    """)


class Bars(dict):
    def __init__(self, rows, now):
        super().__init__()
        self.archive = []
        for row in rows:
            ms = row[0]
            if ms%60000 or row[6]!=ms+59999 or row[6]>=now*1000:
                continue
            values = [Decimal(str(row[i])) for i in (1,2,3,4,5,7)]
            o,h,l,c,v,q = values
            if (not all(x.is_finite() for x in values) or
                not 0<l<=min(o,c)<=max(o,c)<=h or min(v,q)<0):
                raise ValueError("invalid minute")
            t = ms//60000
            if t in self:
                raise ValueError("duplicate minute")
            self[t] = o,c
            self.archive.append((t,*map(str,values)))


def save(db,asset,bars):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.executemany("INSERT OR IGNORE INTO candles VALUES(?,?,?,?,?,?,?,?)",
                       ((asset,*row) for row in bars.archive))


def samples(db,asset,span,end):
    # Every feature uses earlier, contiguous completed intervals.
    rows = db.execute("""SELECT t,o,h,l FROM candles WHERE asset=? AND t>=? AND t<?
                         ORDER BY t""",(asset,end-8*DAY,end))
    intervals = {}
    for t,o,h,l in rows:
        k = t-t%span
        intervals.setdefault(k,[]).append((float(o),float(h),float(l)))
    ranges = {t:10000*(max(x[1] for x in xs)-min(x[2] for x in xs))/xs[0][0]
              for t,xs in intervals.items() if len(xs)==span}
    train,test = [],[]
    for t,value in ranges.items():
        past = [ranges.get(t-i*span) for i in range(1,5)]
        if None not in past:
            (train if t<end-DAY else test).append((past,value))
    return train,test


def fit(train):
    # Fixed 4-5-1 tanh network, normalized using training observations only.
    scale = max(median(v for _,v in train),0.01)
    rng = random.Random(42)
    w = [[rng.uniform(-.25,.25) for _ in range(5)] for _ in range(5)]
    out = [rng.uniform(-.2,.2) for _ in range(5)]+[1.]
    data = [([min(6,v/scale) for v in x]+[1.],min(6,y/scale)) for x,y in train]
    for _ in range(5):
        rng.shuffle(data)
        for x,y in data:
            hidden = layer(w,x)
            error = max(-1,min(1,dot(out,hidden+[1.])-y))
            for j,h in enumerate(hidden):
                delta = .005*error*out[j]*(1-h*h)
                for i,v in enumerate(x):
                    w[j][i] -= delta*v
                out[j] -= .005*error*h
            out[-1] -= .005*error
    return scale,w,out


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def layer(w,x):
    return [math.tanh(dot(row,x)) for row in w]


def evaluate(db,asset,span,end):
    key = VERSION,asset,span,end
    if db.execute("SELECT 1 FROM range_runs WHERE version=? AND asset=? AND span=? AND end_minute=?",key).fetchone():
        return
    train,test = samples(db,asset,span,end)
    if len(train)<2*DAY//span or len(test)<math.ceil(.9*DAY/span):
        return
    scale,w,out = fit(train)
    errors = []
    for past,y in test:
        hidden = layer(w,[min(6,v/scale) for v in past]+[1.])
        errors.append(abs(max(0,dot(out,hidden+[1.]))*scale-y))
    naive = mean(abs(x[0]-y) for x,y in test)
    db.execute("INSERT OR IGNORE INTO range_runs VALUES(?,?,?,?,?,?,?,?,?)",
               (*key,len(train),len(test),mean(errors),naive,json.dumps([scale,w,out])))


def daily(db,assets,minute):
    end = minute-minute%DAY
    for a in assets:
        for span in (5,15):
            evaluate(db,a,span,end)


def report(db):
    lines = ["🧠 Обучение   ·   Размах цены\n\n📚 Минутные свечи Binance"]
    for a,n in db.execute("SELECT asset,count(*) FROM candles GROUP BY asset"):
        lines.append(f"{a} • {n}")
    runs = db.execute("""SELECT asset,span,max(end_minute),train_n,test_n,mae,naive_mae
                        FROM range_runs WHERE version=? GROUP BY asset,span""",(VERSION,)).fetchall()
    if not runs:
        lines.append("\n⏳ Для оценки нужно чуть больше двух суток данных и отдельный день проверки по UTC.\n\nМодель изучает разницу между максимумом и минимумом свечи. Направление она не предсказывает.")
    else:
        lines.append("\n📐 Средняя ошибка в базисных пунктах\nСлева — сеть, справа — повтор прошлого размаха. Чем меньше, тем лучше. 1 пункт = 0,01 %.")
        for a,s,end,n,m,mae,base in runs:
            date = datetime.fromtimestamp((end-DAY)*60,timezone.utc).date()
            lines.append(f"\n{a} · {s} мин · {date} UTC\n{mae:.2f} / {base:.2f} • обучение {n}, тест {m}")
    return "\n".join(lines)

"""Personal shadow journal. Python 3.12, standard library only."""
import json
import paper
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from getpass import getpass
from urllib.request import Request, urlopen
from astra import config, _authorized, _candidate_id

MSK = timezone(timedelta(hours=3))
ASSETS = ("BTC", "ETH", "BNB")
LABEL = {1:"выше", -1:"ниже", 0:"равно"}
HOSTS = ("https://data-api.binance.vision", "https://api.binance.com")


def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS trials(
      asset TEXT, span INTEGER, t INTEGER, prediction INTEGER, ref TEXT,
      created INTEGER, uid TEXT, outcome INTEGER, last TEXT,
      PRIMARY KEY(asset,span,t));
    CREATE TABLE IF NOT EXISTS manual(
      asset TEXT, span INTEGER, t INTEGER, outcome INTEGER,
      PRIMARY KEY(asset,span,t));
    """)
    paper.setup(db)
    return db


def get(db, k, default=""):
    row = db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def put(db, k, v):
    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, str(v)))


def stamp(t):
    return datetime.fromtimestamp(t*60, MSK).strftime("%Y-%m-%d %H:%M")


def direction(a, b):
    return int(b > a) - int(b < a)


def decide(bars):
    # Frozen baseline v1. Only the closed prefix of the window is supplied.
    a = bars[0][0]
    b = bars[-1][1]
    travel = sum(abs(y-x) for x,y in bars)
    if abs(b-a) < a*Decimal("0.0005") or abs(b-a)*2 < travel:
        return 0
    return direction(a,b)


def process(db, asset, data, now, active=True):
    minute = now//60
    reports = []
    for span, prefix in [(15,5),(5,2)]:
        start = minute - minute%span
        if active and minute == start+prefix and all(i in data for i in range(start,minute)):
            pred = decide([data[i] for i in range(start,minute)])
            uid = _candidate_id(asset, f"v1-{span}", pred, start)
            with db:
                db.execute("BEGIN IMMEDIATE")
                added = db.execute("INSERT OR IGNORE INTO trials VALUES(?,?,?,?,?,?,?,NULL,NULL)",
                                   (asset,span,start,pred,str(data[start][0]),now,uid))
                if added.rowcount:
                    db.execute("INSERT INTO shadow VALUES(?,?,?,?)",
                               (asset,span,start,direction(*data[minute-1])))
        pending = db.execute("""SELECT t,prediction,ref FROM trials WHERE asset=?
          AND span=? AND outcome IS NULL AND t+span<=?""",(asset,span,minute)).fetchall()
        for t,pred,ref in pending:
            if t+span-1 not in data:
                continue
            last = data[t+span-1][1]
            fact = direction(Decimal(ref),last)
            db.execute("UPDATE trials SET outcome=?,last=? WHERE asset=? AND span=? AND t=?",
                       (fact,str(last),asset,span,t))
            if span == 15:
                reports.append(f"{asset} {stamp(t)} МСК • {ref} → {last}\n"
                               f"Гипотеза {LABEL[pred] if pred else 'пропуск'}, факт {LABEL[fact]}")
    return reports


def stats(db):
    result = ["Верно / оценено, пропуски и равенства отдельно"]
    for title,join,field in [("Binance USDT","","b.outcome"),
                             ("1win вручную","JOIN manual m USING(asset,span,t)","m.outcome")]:
        result.append(title)
        rows = db.execute(f"""SELECT b.span,b.asset,sum(prediction={field} AND prediction<>0),
          sum(prediction<>0 AND {field}<>0),sum(prediction=0),sum({field}=0)
          FROM trials b {join} WHERE {field} IS NOT NULL
          GROUP BY b.span,b.asset ORDER BY b.span DESC,b.asset""").fetchall()
        result.extend([f"{a} {s}м   {w}/{n}   проп. {p}   равно {e}"
                       for s,a,w,n,p,e in rows] or ["Нет закрытых наблюдений"])
    return "\n".join(result)


def manual(db, text, now):
    usage = "Пример для закрытого окна МСК\n/fact BTC 15 2026-12-28 23:45 выше"
    try:
        _,a,s,date,h,out = text.split()
        a,s = a.upper(),int(s)
        t = int(datetime.strptime(date+" "+h,"%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp()//60)
        fact = {v:k for k,v in LABEL.items()}[out.lower()]
        if s not in (5,15) or a not in ASSETS or t%s or t+s > now//60:
            return usage
    except (ValueError, KeyError, OverflowError, OSError):
        return usage
    if not db.execute("SELECT 1 FROM trials WHERE asset=? AND span=? AND t=?", (a,s,t)).fetchone():
        return "В этот период гипотеза не зафиксирована."
    if db.execute("SELECT 1 FROM levels WHERE asset=? AND span=? AND t=?", (a,s,t)).fetchone():
        return "Порог задан. Внесите цену через /finish."
    db.execute("INSERT OR REPLACE INTO manual VALUES(?,?,?,?)",(a,s,t,fact))
    return f"1win • {a} {stamp(t)} МСК, {s} мин • {LABEL[fact]} записано вручную."


def request(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(url,data,{"Content-Type":"application/json"}),timeout=7) as r:
        return json.load(r)


def market(asset):
    for host in HOSTS:
        try:
            rows = request(host+f"/api/v3/klines?symbol={asset}USDT&interval=1m&limit=1000")
            now = int(time.time())
            bars = {r[0]//60000:(Decimal(r[1]),Decimal(r[4])) for r in rows
                    if r[0]%60000 == 0 and r[6]==r[0]+59999 and r[6] < now*1000}
            if now//60-1 in bars and all(min(pair)>0 for pair in bars.values()):
                return bars,now
        except (OSError,ValueError,KeyError,IndexError,TypeError,ArithmeticError):
            continue
    raise RuntimeError("Нет свежих данных")


def command(db,msg,pin):
    chat = msg.get("chat",{})
    cid = chat.get("id")
    if chat.get("type")!="private" or not cid or msg.get("from",{}).get("id") != cid:
        return
    text = msg.get("text","").strip()
    if not config.TELEGRAM_CHAT_ID and secrets.compare_digest(text.encode(),pin.encode()):
        config.TELEGRAM_CHAT_ID = str(cid)
        put(db,"owner",cid)
        text = "/start"
    if not _authorized(cid):
        return
    if text in ("/start","Старт"):
        put(db,"active",1)
        return "Наблюдение включено. Отчёт после закрытия 15 минут. Сравнение с 5 минутами в /stats."
    if text in ("/pause","Пауза"):
        put(db,"active",0)
        return "Новые гипотезы на паузе. Открытые окна отслеживаются."
    if text in ("/balance","Счёт"):
        return paper.account(db)
    if text in ("/lab","Сравнение"):
        return paper.account(db, True)
    if text.startswith(("/level","/finish")):
        try:
            op,a,s,d,h,v = text.split()
            s = int(s)
            t = int(datetime.strptime(d+" "+h,"%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp()//60)
            if op not in ("/level","/finish") or a.upper() not in ASSETS or s not in (5,15) or t%s:
                raise ValueError()
            return paper.price(db,(a.upper(),s,t),v,int(time.time()),op=="/finish")
        except (ValueError,OverflowError,OSError):
            return "Пример по началу окна МСК\n/level BTC 15 2026-12-29 23:45 50000\n/finish BTC 15 2026-12-29 23:45 50001"
    if text in ("/stats","Статистика"):
        return stats(db)
    if text.startswith("/fact"):
        return manual(db,text,int(time.time()))
    return ("Включено" if get(db,"active")=="1" else "Пауза")+"\n"+get(db,"feed","Данных пока нет")+"\n/fact — внести итог 1win"


def run():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if os.getenv("RAILWAY_SERVICE_ID"):
        if not token or not config.TELEGRAM_CHAT_ID.isdecimal() or os.getenv("RAILWAY_VOLUME_MOUNT_PATH")!="/data":
            raise SystemExit("Required: TELEGRAM_BOT_TOKEN, numeric TELEGRAM_CHAT_ID, volume /data")
    token = token or getpass("BotFather token (hidden): ").strip()
    if not token:
        return
    def tg(method, **params):
        res = request(f"https://api.telegram.org/bot{token}/{method}",params)
        if not res["ok"]:
            raise RuntimeError()
        return res["result"]

    def send(text):
        tg("sendMessage",chat_id=config.TELEGRAM_CHAT_ID,text=text,
           reply_markup={"keyboard":[["Старт","Пауза"],["Статус","Статистика"],["Счёт","Сравнение"]],"resize_keyboard":True})

    me = tg("getMe")
    print("@"+me["username"])
    db = connect("journal.sqlite")
    config.TELEGRAM_CHAT_ID = config.TELEGRAM_CHAT_ID or get(db,"owner")
    pin = secrets.token_hex(8)
    if not config.TELEGRAM_CHAT_ID:
        print("Send this one-time code to your bot in a private chat:",pin)
    key = "offset"+str(me["id"])
    checked = -1
    while True:
        try:
            for update in tg("getUpdates",offset=int(get(db,key,"0")),timeout=3,allowed_updates=["message"]):
                answer = command(db,update.get("message",{}),pin)
                put(db,key,update["update_id"]+1)
                if answer:
                    send(answer)
            now = int(time.time())
            active = get(db,"active")=="1"
            pending = db.execute("SELECT 1 FROM trials WHERE outcome IS NULL AND t+span>? LIMIT 1",
                                 (now//60-1000,)).fetchone()
            if (active or pending) and now//60!=checked and now%60>=3:
                checked = now//60
                reports,feed = [],[]
                for asset in ASSETS:
                    try:
                        bars,ts = market(asset)
                        reports.extend(process(db,asset,bars,ts,active))
                        feed.append(asset+" OK")
                    except RuntimeError:
                        feed.append(asset+" нет данных")
                put(db,"feed",stamp(checked)+" МСК • "+", ".join(feed))
                if reports or any("нет" in f for f in feed) and checked%15==0:
                    send("Демо 15 мин • Binance USDT\n"+"\n".join(reports)+"\n"+get(db,"feed"))
        except (OSError,RuntimeError,ValueError) as err:
            print("Connection failed",type(err).__name__)
            time.sleep(5)


if __name__=="__main__":
    try:
        run()
    except (OSError, RuntimeError,ValueError) as err:
        print("Check Telegram token and network:",type(err).__name__)
        raise SystemExit(1)

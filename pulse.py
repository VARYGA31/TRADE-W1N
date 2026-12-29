"""Personal shadow journal. Python 3.12, Pillow for chart rendering."""
import json
import charts
import panel
import history
import gpt_review
from queue import Queue, Empty, Full
from threading import Thread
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
    history.setup(db)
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
                mark = "⏭" if not pred else "➖" if not fact else "✅" if fact==pred else "❌"
                prices = " → ".join(format(Decimal(v).normalize(),"f") for v in (ref,last))
                reports.append(f"{mark} {asset}   ·   {stamp(t)[-5:]}–{stamp(t+15)[-5:]} МСК\n{prices}\n"
                               f"Гипотеза — {LABEL[pred] if pred else 'пропуск'} · итог — {LABEL[fact]}")
    return reports


def stats(db):
    result = ["🎯 Точность   ·   Все закрытые окна", "Пропуски и равенства не входят в процент верных ответов."]
    for title,join,field in [("Binance USDT","","b.outcome"),
                             ("1win вручную","JOIN manual m USING(asset,span,t)","m.outcome")]:
        result.append("\n📍 "+title)
        rows = db.execute(f"""SELECT b.span,b.asset,sum(prediction={field} AND prediction<>0),
          sum(prediction<>0 AND {field}<>0),sum(prediction=0),sum({field}=0)
          FROM trials b {join} WHERE {field} IS NOT NULL
          GROUP BY b.span,b.asset ORDER BY b.span DESC,b.asset""").fetchall()
        if not rows:
            result.append("Пока нет закрытых наблюдений.")
        for s,a,w,n,p,e in rows:
            percent = f"{100*w/n:.1f}%".replace(".",",") if n else "нет оценки"
            result.append(f"{a} · {s} мин   {percent}   ({w}/{n})\nОшибок {n-w} · пропусков {p} · равенств {e}")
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
            bars = history.Bars(rows,now)
            if now//60-1 in bars:
                return bars,now
        except (OSError,ValueError,KeyError,IndexError,TypeError,ArithmeticError):
            continue
    raise RuntimeError("Нет свежих данных")


def chart(asset,span):
    for host in HOSTS:
        try:
            rows = request(host+f"/api/v3/klines?symbol={asset}USDT&interval={span}m&limit=120")
            bars = charts.closed(rows,span,time.time())
            return charts.render(asset,span,bars)
        except (OSError,ValueError,TypeError,KeyError,IndexError,ArithmeticError,ImportError):
            continue
    return "График недоступен. Проверьте полноту свечей Binance и установку Pillow."


def audit(db,minute):
    lines = ["🔎 Проверка   ·   Последние 24 часа", "Закрыто из всех окон суток. Учтено время до запуска и на паузе."]
    for span in (5,15):
        lines.append(f"\n⏱ {span} минут")
        end = minute-minute%span
        for asset in ASSETS:
            done,missing,matched,diff = db.execute("""SELECT count(b.outcome),
                count(*)-count(b.outcome),count(m.outcome) FILTER(WHERE b.outcome IS NOT NULL),
                count(*) FILTER(WHERE b.outcome<>m.outcome)
                FROM trials b LEFT JOIN manual m USING(asset,span,t)
                WHERE b.span=? AND b.asset=? AND b.t>=? AND b.t<?""",
                (span,asset,end-1440,end)).fetchone()
            manual = f"расхождений {diff}/{matched}" if matched else "нет сверки"
            lines.append(f"{asset}   {done}/{1440//span} · без итога {missing}\n1win · {manual}")
    return "\n".join(lines)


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
    text = panel.navigate(db,text)
    if text in panel.GUIDES:
        return panel.GUIDES[text]
    if text in ("/menu","/status"):
        return panel.dashboard(db)
    if text=="/gpt":
        return panel.gpt_info(db,int(time.time()))
    if text in ("/gpt_on","/gpt_off","/review"):
        return gpt_review.handle(db,text,int(time.time()))
    if text == "/start":
        put(db,"active",1)
        return panel.dashboard(db,"Наблюдение включено. Итоги за 15 минут придут после закрытия окна.")
    if text == "/pause":
        put(db,"active",0)
        return panel.dashboard(db,"Завершу уже начатые наблюдения. Новые пока не открываю.")
    if text == "/history":
        return history.report(db)
    if text == "/audit":
        return audit(db,int(time.time())//60)
    if text.startswith("/chart"):
        try:
            _,a,s = text.split()
            if a.upper() in ASSETS and s in ("5","15"):
                return chart(a.upper(),int(s))
        except ValueError:
            pass
        return "/chart BTC 15 • BTC, ETH или BNB • период 5 или 15"
    if text == "/balance":
        return paper.account(db)
    if text == "/lab":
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
    if text == "/stats":
        return stats(db)
    if text.startswith("/fact"):
        return manual(db,text,int(time.time()))
    return "❓ Не узнал команду\n\nВыберите кнопку в меню или откройте /help."


def tick(db,minute):
    reports,feed = [],[]
    for asset in ASSETS:
        try:
            bars,ts = market(asset)
            if ts//60 != minute:
                raise RuntimeError("late")
            if isinstance(bars,history.Bars):
                history.save(db,asset,bars)
            reports.extend(process(db,asset,bars,ts,get(db,"active")=="1"))
            complete = all(i in bars for i in range(minute-15,minute))
            feed.append(asset+(" OK" if complete else " разрыв"))
        except RuntimeError:
            feed.append(asset+" нет данных")
    put(db,"feed",stamp(minute)+" МСК • "+", ".join(feed))
    if reports or (any(not f.endswith(" OK") for f in feed) and minute%15==0):
        title = "📊 Итоги за 15 минут" if reports else "⚠️ Проверьте данные"
        return (title+"   ·   Binance USDT\n\n"+"\n\n".join(reports)
                +"\n\n🕒 "+get(db,"feed").replace(" OK"," ✓"))


def collect(path,queue):
    db = connect(path)
    checked = -1
    while True:
        now = int(time.time())
        if now//60!=checked and now%60>=3:
            pending = db.execute("SELECT 1 FROM trials WHERE outcome IS NULL AND t+span>? LIMIT 1",
                                 (now//60-1000,)).fetchone()
            if get(db,"active")=="1" or pending:
                checked = now//60
                report = tick(db,checked)
                if report:
                    try:
                        queue.put_nowait(report)
                    except Full:
                        print("Notification buffer full; history retained")
                hour = str(checked//60)
                if get(db,"training_hour") != hour:
                    history.daily(db,ASSETS,checked)
                    put(db,"training_hour",hour)
        time.sleep(1)


def startup():
    token = os.getenv("TELEGRAM_BOT_TOKEN","").strip()
    if os.getenv("RAILWAY_SERVICE_ID"):
        if not token or not token.isascii() or not token.partition(":")[0].isdigit() or not token.partition(":")[2]:
            raise SystemExit("Check TELEGRAM_BOT_TOKEN in Railway Variables")
        owner = config.TELEGRAM_CHAT_ID
        if not (owner.isascii() and owner.isdecimal() and not owner.startswith("0")):
            raise SystemExit("Set TELEGRAM_CHAT_ID to your numeric private chat ID")
        if os.getenv("RAILWAY_VOLUME_MOUNT_PATH")!="/data":
            raise SystemExit("Attach a persistent Railway volume at /data")
        return token, "/data/journal.sqlite"
    token = token or getpass("BotFather token (hidden): ").strip()
    return token, "journal.sqlite"


def run():
    token,path = startup()
    if not token:
        return
    def tg(method, **params):
        res = request(f"https://api.telegram.org/bot{token}/{method}",params)
        if not res["ok"]:
            raise RuntimeError()
        return res["result"]

    def send(text):
        if isinstance(text,bytes):
            data,boundary = charts.multipart(config.TELEGRAM_CHAT_ID,text)
            req = Request(f"https://api.telegram.org/bot{token}/sendPhoto",data,
                          {"Content-Type":"multipart/form-data; boundary="+boundary})
            with urlopen(req, timeout=12) as res:
                if not json.load(res)["ok"]:
                    raise RuntimeError()
            return
        tg("sendMessage",chat_id=config.TELEGRAM_CHAT_ID,text=panel.html(text),
           parse_mode="HTML",reply_markup=panel.keyboard(db))

    db = connect(path)
    queue = Queue(maxsize=12)
    worker = Thread(target=collect,args=(path,queue),daemon=True)
    worker.start()
    while worker.is_alive():
        try:
            me = tg("getMe")
            break
        except (OSError,RuntimeError,ValueError) as err:
            print("Telegram getMe failed",type(err).__name__,getattr(err,"code",""))
            time.sleep(15)
    else:
        raise SystemExit("Collector stopped")
    print("@"+me["username"])
    config.TELEGRAM_CHAT_ID = config.TELEGRAM_CHAT_ID or get(db,"owner")
    pin = secrets.token_hex(8)
    if not config.TELEGRAM_CHAT_ID:
        print("Send this one-time code to your bot in a private chat:",pin)
    key = "offset"+str(me["id"])
    while worker.is_alive():
        try:
            for update in tg("getUpdates",offset=int(get(db,key,"0")),timeout=3,allowed_updates=["message"]):
                answer = command(db,update.get("message",{}),pin)
                put(db,key,update["update_id"]+1)
                if answer:
                    send(answer)
            try:
                send(queue.get_nowait())
            except Empty:
                pass
        except (OSError,RuntimeError,ValueError) as err:
            print("Telegram failed",type(err).__name__,getattr(err,"code",""))
            time.sleep(5)
    raise SystemExit("Collector stopped")


if __name__=="__main__":
    try:
        run()
    except (OSError, RuntimeError,ValueError) as err:
        print("Check Telegram token and network:",type(err).__name__)
        raise SystemExit(1)

"""Read-only paper accounts derived from frozen observations, no order API."""
from decimal import Decimal
import re

INITIAL = 1000


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS levels(
      asset TEXT, span INTEGER, t INTEGER, threshold TEXT, final TEXT,
      PRIMARY KEY(asset,span,t));
    CREATE TABLE IF NOT EXISTS shadow(
      asset TEXT, span INTEGER, t INTEGER, baseline INTEGER,
      PRIMARY KEY(asset,span,t));
    """)


def price(db, key, value, now, closing):
    asset, span, start = key
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,12})?", value) or Decimal(value)<=0:
        return "Нужна положительная цена с точкой."
    if not closing:
        delay = 2 if span==5 else 5
        if now >= (start+delay)*60:
            return "Время фиксации уже наступило. Порог не изменён."
        cursor = db.execute("INSERT OR IGNORE INTO levels VALUES(?,?,?,?,NULL)", (*key,value))
        return "Порог сохранён." if cursor.rowcount else "Порог уже зафиксирован."
    if now < (start+span)*60:
        return "Окно ещё не закрыто."
    row = db.execute("""SELECT threshold FROM levels JOIN trials USING(asset,span,t)
      WHERE asset=? AND span=? AND t=?""",key).fetchone()
    if not row:
        return "Нет порога или гипотезы для этого окна."
    delta = (Decimal(value)>Decimal(row[0])) - (Decimal(value)<Decimal(row[0]))
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE levels SET final=? WHERE asset=? AND span=? AND t=?", (value,*key))
        db.execute("INSERT OR REPLACE INTO manual VALUES(?,?,?,?)",(*key,delta))
    return "Порог "+row[0]+" → "+value+" • "+{-1:"ниже",0:"равно",1:"выше"}[delta]


def account(db, lab=False):
    lines = ["⚖️ Сравнение   ·   Одинаковые окна\nВерных ответов из числа проверенных." if lab else "🧮 Демо-счёт   ·   Старт с 1 000 очков\nВерно +1 · ошибка −1 · пропуск и равенство 0."]
    for source,join,field in [("Binance","","b.outcome"),
                              ("1win вручную","JOIN manual m USING(asset,span,t)","m.outcome")]:
        lines.append("\n📍 "+source)
        for span in (5,15):
            rows = db.execute(f"""SELECT b.t,b.prediction,{field},s.baseline FROM trials b
                LEFT JOIN shadow s USING(asset,span,t) {join}
                WHERE b.span=? AND {field} IS NOT NULL ORDER BY b.t,b.asset""",(span,))
            equity = peak = INITIAL
            wins = losses = drawdown = matches = base = count = 0
            by_window = {}
            for t,pred,actual,naive in rows:
                if not pred or not actual:
                    continue
                wins += pred==actual
                losses += pred!=actual
                by_window[t] = by_window.get(t,0)+pred*actual
                if naive:
                    matches += pred==actual
                    base += naive==actual
                    count += 1
            for change in by_window.values():
                equity += change
                peak = max(peak,equity)
                drawdown = max(drawdown,peak-equity)
            if lab and not count:
                lines.append(f"{span} мин · нет общих наблюдений")
            elif lab:
                lines.append(f"{span}м • фильтр {matches}/{count}, последняя минута {base}/{count}")
            else:
                lines.append(f"{span}м • {equity} очков\nВерно {wins} · ошибок {losses} · просадка до {drawdown}")
    return "\n".join(lines)

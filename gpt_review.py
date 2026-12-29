"""Optional data-quality reports. Only aggregate counts leave the journal."""
import json
import os
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen
from urllib.error import HTTPError

MSK = timezone(timedelta(hours=3))
LIMIT = 5


def summary(db, minute):
    result = []
    for span in (5, 15):
        end = minute - minute % span
        for asset in ("BTC", "ETH", "BNB"):
            recorded, closed, skipped, ties = db.execute("""
                SELECT count(*), count(outcome),
                  count(*) FILTER(WHERE prediction=0 AND outcome IS NOT NULL),
                  count(*) FILTER(WHERE outcome=0)
                FROM trials WHERE asset=? AND span=? AND t>=? AND t<?
            """, (asset, span, end-1440, end)).fetchone()
            result.append(dict(asset=asset, minutes=span, calendar=1440//span,
                               recorded=recorded, closed=closed, skipped=skipped, ties=ties))
    return result


def ask(key, rows):
    payload = {
        "model": os.getenv("OPENAI_MODEL","").strip() or "gpt-6-luna",
        "store": False,
        "max_output_tokens": 1500,
        "instructions": (
            "Ты проверяешь полноту журнала свечей Binance за последние 24 часа. "
            "Ответь по-русски кратко. Сопоставь recorded и calendar, closed и recorded. "
            "Укажи аномалии и одну техническую проверку. Время до запуска и паузы входят "
            "в calendar. skipped и ties могут пересекаться и не являются сбоями. "
            "Не делай выводов о причинах пропусков без данных. Не давай прогнозов, "
            "торговых рекомендаций или советов о ставках."
        ),
        "input": json.dumps(rows)
    }
    if payload["model"] in ("gpt-6-luna","gpt-6.3-astra"):
        payload["reasoning"] = {"effort":"low"}
    req = Request("https://api.openai.com/v1/responses",json.dumps(payload).encode(),
                  {"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    with urlopen(req,timeout=20) as r:
        obj = json.load(r)
    if obj.get("status") != "completed":
        return "OpenAI не завершил отчёт. Локальная проверка доступна через /audit."
    report = "\n".join(part["text"] for item in obj["output"] if item.get("type")=="message"
                       for part in item["content"] if part.get("type")=="output_text").strip()
    if not report:
        raise ValueError()
    return "🤖 GPT   ·   Качество данных за 24 часа\n\n"+report[:3500]


def handle(db, text, now):
    key = os.getenv("OPENAI_API_KEY","").strip()
    if text in ("/gpt_off","GPT выкл"):
        db.execute("INSERT OR REPLACE INTO settings VALUES('gpt','0')")
        return "GPT выключен. Сбор данных работает в прежнем режиме."
    if not key:
        return "Нет OPENAI_API_KEY. Добавьте ключ в переменные сервиса, не в чат."
    if text in ("/gpt_on","GPT вкл"):
        db.execute("INSERT OR REPLACE INTO settings VALUES('gpt','1')")
        return "GPT включён. Для одного платного разбора полноты журнала нажмите «Запросить отчёт». До 5 попыток в сутки."
    if not db.execute("SELECT 1 FROM settings WHERE k='gpt' AND v='1'").fetchone():
        return "GPT выключен. Нажмите «Включить GPT»."
    rows = summary(db,now//60)
    if not any(row["closed"] for row in rows):
        return "Нет закрытых наблюдений за сутки. Запрос не отправлен."
    day = datetime.fromtimestamp(now,MSK).date().isoformat()
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS gpt_usage(day TEXT PRIMARY KEY, attempts INTEGER)")
        db.execute("INSERT OR IGNORE INTO gpt_usage VALUES(?,0)",(day,))
        if not db.execute("UPDATE gpt_usage SET attempts=attempts+1 WHERE day=? AND attempts<?",
                          (day,LIMIT)).rowcount:
            return "Лимит GPT исчерпан до полуночи МСК. Доступна /audit."
    try:
        return ask(key,rows)
    except HTTPError as err:
        hint = {401:"проверьте API-ключ",403:"проверьте доступ проекта",404:"проверьте модель",
                429:"проверьте лимиты и баланс API"}.get(err.code,"проверьте настройки API")
        return f"OpenAI HTTP {err.code} • {hint}. Доступна /audit."
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return "Ошибка связи или ответа OpenAI. Доступна /audit."

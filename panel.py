"""Russian Telegram reply keyboard for the owner's private chat."""
from datetime import datetime, timezone, timedelta
from html import escape
import os

import gpt_review

MSK = timezone(timedelta(hours=3))
HOME = "🏠 Главное меню"
CHARTS = "📈 Графики"
RESULTS = "📊 Результаты"
GPT = "🤖 Разбор GPT"
HELP = "❓ Помощь"
STATUS = "📡 Состояние"
TRAIN = "🧠 Обучение"
CHECK = "🔎 Проверка"
START = "▶️ Запустить"
PAUSE = "⏸ Пауза"
ON = "🟢 Включить GPT"
OFF = "⚪ Выключить GPT"
REPORT = "📝 Запросить отчёт"
STATS = "🎯 Точность"
SCORE = "🧮 Демо-счёт"
LAB = "⚖️ Сравнение"
MANUAL = "📒 Ручная сверка"
COINS = ("BTC","ETH","BNB")
CHART_KEYS = {f"{a} · {s} мин":f"/chart {a} {s}" for a in COINS for s in (5,15)}
ACTIONS = {HOME:"/menu", START:"/start", PAUSE:"/pause", STATUS:"/status",
           CHARTS:"/charts", RESULTS:"/results", GPT:"/gpt", HELP:"/help",
           TRAIN:"/history", CHECK:"/audit", ON:"/gpt_on", OFF:"/gpt_off",
           REPORT:"/review", STATS:"/stats", SCORE:"/balance", LAB:"/lab",
           MANUAL:"/manual", **CHART_KEYS}
LEGACY = {"Старт":"/start","Пауза":"/pause","Статус":"/status","История":"/history",
          "Статистика":"/stats","Счёт":"/balance","Сравнение":"/lab","Проверка":"/audit",
          "GPT вкл":"/gpt_on","GPT выкл":"/gpt_off","Разбор GPT":"/gpt","Меню":"/menu"}
SECTIONS = {"/charts":"charts", "/chart":"charts", "/results":"results",
            "/stats":"results", "/balance":"results", "/lab":"results",
            "/manual":"results","/level":"results","/finish":"results","/fact":"results",
            "/gpt":"gpt", "/review":"gpt", "/gpt_on":"gpt", "/gpt_off":"gpt"}


def setting(db,name):
    row = db.execute("SELECT v FROM settings WHERE k=?", (name,)).fetchone()
    return row[0] if row else ""


def allowed(db):
    return bool(os.getenv("OPENAI_API_KEY","").strip()) and setting(db,"gpt")=="1"


def navigate(db,text):
    text = ACTIONS.get(text,LEGACY.get(text,text))
    if text.startswith("График "):
        text = "/chart "+text[7:]
    section = SECTIONS.get(text.partition(" ")[0],"home")
    db.execute("INSERT OR REPLACE INTO settings VALUES('section',?)",(section,))
    return text


def keyboard(db):
    section = setting(db,"section")
    styles = {START:"success", STATUS:"primary", HOME:"primary", ON:"success"}
    if section=="charts":
        rows = [list(CHART_KEYS)[i:i+2] for i in range(0,6,2)]+[[HOME]]
    elif section=="results":
        rows = [[STATS,SCORE],[LAB,MANUAL],[HOME]]
    elif section=="gpt":
        rows = [[REPORT],[OFF],[HOME]] if allowed(db) else [[ON],[HOME]]
    else:
        toggle = PAUSE if setting(db,"active")=="1" else START
        rows = [[toggle,STATUS],[CHARTS,RESULTS],[TRAIN,CHECK],[GPT,HELP]]
    def button(s):
        return {"text":s,"style":styles[s]} if s in styles else {"text":s}
    return {"keyboard":[[button(s) for s in row] for row in rows],
            "is_persistent":True,"resize_keyboard":True,
            "input_field_placeholder":"Выберите действие или введите /menu"}


def html(text):
    # A model response and manual data are always text, never Telegram markup.
    title,sep,body = text.partition("\n")
    return "<b>"+escape(title,quote=False)+"</b>"+sep+escape(body,quote=False)


def gpt_state(db):
    if not os.getenv("OPENAI_API_KEY","").strip():
        return "ключ не задан"
    return "включён" if allowed(db) else "выключен"


def dashboard(db,notice=""):
    active = setting(db,"active")=="1"
    state = "🟢 Включено" if active else "⏸ На паузе"
    lines = ["✦ АСТРА   ·   Демо", ""]
    if notice:
        lines.extend([notice,""])
    lines += [state+"   ·   5 и 15 минут", "🤖 GPT   ·   "+gpt_state(db),""]
    feed = setting(db,"feed")
    if feed:
        stamp,_,items = feed.partition(" • ")
        lines.append("📡 Последняя проверка · "+stamp)
        for item in items.split(", "):
            if item.endswith(" OK"):
                lines.append("🟢 "+item[:-3]+"  ·  данные полные")
            elif item:
                lines.append("🟠 "+item)
    elif active:
        lines.append("⏳ Жду первые свечи BTC, ETH и BNB. Через минуту откройте «Состояние».")
    else:
        lines.append("Нажмите «Запустить», чтобы собирать свечи BTC, ETH и BNB.")
    lines.extend(["","📈 Графики — выберите монету и период.",
                  "📊 Результаты — итоги закрытых окон.",
                  "❓ Помощь — что делает каждая кнопка."])
    return "\n".join(lines)


def gpt_info(db,now):
    day = datetime.fromtimestamp(now,MSK).date().isoformat()
    used = 0
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gpt_usage'").fetchone():
        row = db.execute("SELECT attempts FROM gpt_usage WHERE day=?",(day,)).fetchone()
        used = row[0] if row else 0
    return (f"🤖 Разбор GPT   ·   {gpt_state(db)}\n\n"
            "Проверяет полноту журнала за прошедшие 24 часа. Получает только сводные числа.\n\n"
            f"Попыток сегодня — {used} из {gpt_review.LIMIT}. Лимит обновляется в полночь по Москве.\n\n"
            "Включение бесплатно. «Запросить отчёт» отправляет один платный запрос. "
            "«Выключить GPT» блокирует новые запросы. Сбор свечей продолжится в прежнем режиме.")


GUIDES = {
    "/charts": "📈 Графики   ·   Binance\n\nВыберите монету и длительность свечи. Слева 5 минут, справа 15 минут. На графике 36 закрытых свечей. Время московское.\n\n🟡 EMA 9 — средняя цена с большим весом последних свечей.\n🔵 VWAP 20 — средняя цена с учётом объёма.\n┄ Пунктир — максимум и минимум за 36 свечей.\n\nВыбор графика не меняет режим наблюдения.",
    "/results": "📊 Результаты   ·   Демо\n\n🎯 Точность — верные гипотезы, ошибки и пропуски.\n🧮 Демо-счёт — очки и максимальное снижение от пика.\n⚖️ Сравнение — как справились два правила на одних и тех же окнах.\n📒 Ручная сверка — как добавить итог 1win.\n\nИтоги Binance и ручные записи считаются отдельно.",
    "/manual": "📒 Ручная сверка   ·   1win\n\nДля закрытого окна с сохранённой гипотезой укажите монету, период, дату и время начала по Москве и итог.\n\n/fact BTC 15 2026-12-28 23:45 выше\n\nДопустимые итоги — выше, ниже, равно. Повторный ввод заменит запись.\n\nЕсли порог уже записан через /level, внесите конечную цену через /finish. Отправьте команду без параметров, чтобы увидеть пример.",
    "/help": "❓ Как пользоваться Астрой\n\n▶️ Запустить — собирать данные каждые 60 секунд по трём монетам сразу.\n⏸ Пауза — не открывать новые наблюдения. Уже начатые завершатся.\n📡 Состояние — режим и время последней проверки.\n\n📈 Графики — свечи и объёмы за 5 или 15 минут.\n📊 Результаты — точность, очки, сравнение правил и ручная сверка.\n🧠 Обучение — сколько свечей сохранено и как модель оценивает размах цены.\n🔎 Проверка — пропуски за сутки и расхождения источников.\n🤖 Разбор GPT — проверка качества записей по запросу.\n\n🏠 Главное меню или /menu — вернуться без изменения режима. /start возобновляет наблюдение.\n\nДемо работает без денежных операций."
}

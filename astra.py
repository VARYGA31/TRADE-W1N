"""Adapted from VARYGA31/astra-trader-core, telegram_control and adaptive_trainer."""
import hashlib
import os as config_env
from types import SimpleNamespace

config = SimpleNamespace(TELEGRAM_CHAT_ID=config_env.getenv("TELEGRAM_CHAT_ID","").strip())

def _authorized(chat_id):
    return str(chat_id)==str(config.TELEGRAM_CHAT_ID)


def _candidate_id(asset,strategy,direction,candle_id):
    raw=f"{asset}|{strategy}|{direction}|{candle_id}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

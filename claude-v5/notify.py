"""تنبيهات الهاتف عبر Telegram (اختيارية)."""
import json

from bybit import http


def enabled(cfg):
    return bool(cfg.get("telegram_token") and cfg.get("telegram_chat"))


def send(cfg, text):
    """يعيد True فقط إن قبلت Telegram الرسالة."""
    if not enabled(cfg):
        return False
    try:
        body = json.dumps({"chat_id": cfg["telegram_chat"], "text": text}).encode()
        url = f"https://api.telegram.org/bot{cfg['telegram_token']}/sendMessage"
        return bool(json.loads(http(url, body, {"Content-Type": "application/json"}))["ok"])
    except Exception:
        return False          # لا نطبع الخطأ حتى لا يظهر الرمز السري

"""تنبيهات الهاتف عبر Telegram (اختيارية)."""
import json
import time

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


def _ledger(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def once(cfg, path, kind, text, day):
    """رسالة واحدة فقط لكل نوع في اليوم. يعيد True إن قبلت Telegram الرسالة الآن."""
    if not enabled(cfg):
        return False          # لا رمز ولا محادثة: صامت تماماً، بلا قراءة ملف ولا سجل
    data = _ledger(path)
    if data.get("day") != day:
        data = {"day": day, "sent": {}}
    if kind in (data.get("sent") or {}):
        return False
    if not send(cfg, text):
        return False
    data.setdefault("sent", {})[kind] = time.strftime("%H:%M:%S", time.gmtime())
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return True


"""يشغل كمهمة مجدولة كل 5 دقائق: ينبه إن توقف البرنامج عن كتابة النبض."""
import json
import os
import time
from pathlib import Path

import notify

HERE = Path(__file__).resolve().parent
STALE, REPEAT = 600, 3600


def load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check(folder, cfg, now=None):
    now = now or time.time()
    beat = load(folder / "heartbeat.json").get("time")
    stale = not isinstance(beat, (int, float)) or now - beat > STALE
    record = folder / "watchdog.json"
    state = load(record)
    if stale and ("alerted" not in state or now - state["alerted"] >= REPEAT):
        age = f"منذ {int((now - beat) / 60)} دقيقة" if isinstance(beat, (int, float)) else "(لا يوجد نبض)"
        print("البرنامج متوقف", age)
        if notify.send(cfg, f"🛑 برنامج التداول متوقف {age}. راجع الكمبيوتر وحسابك على Bybit"):
            record.write_text(json.dumps({"alerted": now}), encoding="utf-8")
    elif not stale and state.get("alerted"):
        if notify.send(cfg, "✅ برنامج التداول عاد للعمل"):
            record.write_text("{}", encoding="utf-8")


if __name__ == "__main__":
    config = load(HERE / "config.json")
    for key, env in (("telegram_token", "TELEGRAM_TOKEN"), ("telegram_chat", "TELEGRAM_CHAT")):
        config[key] = os.environ.get(env) or config.get(key)
    if not notify.enabled(config):
        print("تنبيه: Telegram غير مفعل، لن تصلك رسائل")
    check(HERE, config)


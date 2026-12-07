"""معايير اجتياز الاختبارات قبل فتح التداول الحقيقي."""
import hashlib
import json
import math
import random
from pathlib import Path

import engine

FILE = "validation_ok.json"
MONTH = 720                    # شمعة ساعة: 30 يوماً
REGIMES = ("صاعد", "جانبي", "هابط")
# المعايير
MIN_WINDOWS = 2                # عدد أشهر على الأقل من كل نوع سوق
MIN_HOLDOUT_TRADES = 20
MAX_DRAWDOWN = 15.0
MAX_FEES_MONTH = 2.0           # رسوم شهرية كنسبة من الميزانية
SETTINGS = ("interval", "budget_usdt", "trade_fraction", "max_trade_fraction", "stop_loss_pct",
            "take_profit_pct", "max_daily_loss_pct", "max_volatility_pct", "min_closed_trades",
            "min_hold_candles", "cooldown_candles", "max_buys_per_168_candles",
            "learn_scale", "learn_clip", "stop_trigger_direction", "live_url")


def fingerprint(cfg):
    """يتغير مع أي تعديل في إعدادات الاستراتيجية أو كودها، فتلغى النتيجة السابقة."""
    h = hashlib.sha256(json.dumps({k: cfg[k] for k in SETTINGS}, sort_keys=True).encode())
    for name in ("engine.py", "agents.py", "validation.py", "app.py", "bybit.py"):
        h.update((Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def problem(cfg, folder, symbols):
    path = folder / FILE
    if not path.exists():
        return "شغل python validate.py أولاً"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        if report["fingerprint"] != fingerprint(cfg):
            return "تغيرت الإعدادات أو الكود. أعد python validate.py"
        failed = [s for s in symbols if report["symbols"].get(s, {}).get("passed") is not True]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return f"الملف {FILE} تالف. أعد python validate.py"
    return "لم تنجح الاختبارات في: " + "، ".join(failed) if failed else ""


def regime(change_pct):
    return "صاعد" if change_pct > 10 else "هابط" if change_pct < -10 else "جانبي"


def evaluate(c, cfg, rules):
    """1) كل شهر من أول 70% مصنف حسب نوع السوق.
    2) آخر 30%: العتبة تختار من أول 70% فقط، ومقارنة التعلم مفعلاً ومعطلاً."""
    n = len(c["close"])
    cut = engine.WINDOW + int((n - engine.WINDOW) * 0.7)
    months = {name: [] for name in REGIMES}
    for start in range(engine.WINDOW, cut - MONTH + 1, MONTH):      # لا نلمس فترة الاختبار
        r = engine.backtest(c, cfg, 0.25, start, start + MONTH, rules)
        months[regime(r["buy_hold_pct"])].append(r)
    mean = lambda rows, k: sum(r[k] for r in rows) / len(rows)
    summary = {name: {"months": len(rows),
                      **({k: mean(rows, k) for k in ("return_pct", "buy_hold_pct", "trades", "fees_pct")}
                         if rows else {})}
               for name, rows in months.items()}
    train = engine.slice_candles(c, 0, cut)
    threshold = engine.tune(train, cfg, 0.25, rules)
    learned = engine.backtest(train, cfg, threshold, engine.WINDOW, cut, rules)["learned"]
    test = engine.backtest(c, cfg, threshold, cut, n, rules, learned)
    frozen = engine.backtest(c, {**cfg, "min_closed_trades": 10 ** 9}, threshold, cut, n, rules)
    reasons = []
    if learned[1] < cfg["min_closed_trades"]:
        reasons.append("صفقات التدريب لا تكفي لتفعيل التعلم، فلم يختبر")
    elif test["return_pct"] < frozen["return_pct"] - 1:
        reasons.append("التعلم يضر بالنتيجة في فترة لم يتدرب عليها")
    for name, rows in months.items():
        if len(rows) < MIN_WINDOWS:
            reasons.append(f"بيانات السوق ال{name} غير كافية")
        elif max(r["max_drawdown_pct"] for r in rows) > MAX_DRAWDOWN:
            reasons.append(f"تراجع كبير في السوق ال{name}")
        elif sum(r["stopped_candles"] for r in rows):
            reasons.append(f"توقف لنقص رأس المال في السوق ال{name}")
    if months["جانبي"] and mean(months["جانبي"], "return_pct") < -2:
        reasons.append("خسارة في السوق الجانبي")
    if months["صاعد"] and mean(months["صاعد"], "return_pct") <= 0:
        reasons.append("لا ربح في السوق الصاعد")
    if test["return_pct"] <= 0:
        reasons.append("خسارة في فترة الاختبار المنفصلة")
    if test["trades"] < MIN_HOLDOUT_TRADES:
        reasons.append("صفقات قليلة في فترة الاختبار")
    if test["max_drawdown_pct"] > MAX_DRAWDOWN:
        reasons.append("تراجع كبير في فترة الاختبار")
    if test["fees_pct_month"] > MAX_FEES_MONTH:
        reasons.append("الرسوم مرتفعة")
    if test["stopped_candles"]:
        reasons.append("توقف لنقص رأس المال في فترة الاختبار")
    return {"passed": not reasons, "reasons": reasons, "regimes": summary, "threshold": threshold,
            "test": {k: v for k, v in test.items() if k != "learned"},
            "test_without_learning": {k: v for k, v in frozen.items() if k != "learned"}}


def synthetic(plan, seed):
    """أسعار مصطنعة لفحص السلوك فقط. لا تثبت ربحية، ولا تفتح التداول الحقيقي."""
    rnd, price = random.Random(seed), 60000.0
    c = {k: [] for k in ("time", "open", "high", "low", "close", "volume")}
    drift = {"صاعد": 0.25, "جانبي": 0.0, "هابط": -0.25}
    parts = [("جانبي", engine.WINDOW)] + [(name, MONTH) for name, count in plan for _ in range(count)]
    for name, length in parts:
        base = math.log(price)
        noise = [rnd.gauss(0, 0.005) for _ in range(length)]
        bias = sum(noise) / length
        level = 0.0
        for i, e in enumerate(noise):
            level += e - bias                       # يضمن اتجاه الشهر المطلوب
            open_ = price
            wave = 0.02 * math.sin(i / 30) if name == "جانبي" else 0.0
            price = math.exp(base + drift[name] * (i + 1) / length + level + wave)
            row = (len(c["time"]) * 3_600_000, open_, max(open_, price) * 1.002,
                   min(open_, price) * 0.998, price, rnd.uniform(10, 100))
            for key, value in zip(c, row):
                c[key].append(value)
    return c


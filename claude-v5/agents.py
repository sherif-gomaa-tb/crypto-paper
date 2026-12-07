"""الوكلاء العشرة: تسعة يصوّتون من -1 (بيع) إلى +1 (شراء)، والعاشر مدير مخاطر له حق الرفض."""
from statistics import mean, pstdev


def ema(xs, n):
    k, v, out = 2 / (n + 1), xs[0], []
    for x in xs:
        v += k * (x - v)
        out.append(v)
    return out


def clip(x):
    return max(-1.0, min(1.0, x))


def trend(c, x):
    f, s = ema(c["close"], 12)[-1], ema(c["close"], 26)[-1]
    return clip((f / s - 1) * 100)


def long_trend(c, x):
    return clip((c["close"][-1] / mean(c["close"][-200:]) - 1) * 20)


def rsi(c, x):
    p = c["close"][-15:]
    d = [b - a for a, b in zip(p, p[1:])]
    up, down = sum(max(i, 0) for i in d), sum(max(-i, 0) for i in d)
    value = 50 if up + down == 0 else 100 * up / (up + down)
    return clip((50 - value) / 25)


def macd(c, x):
    line = [a - b for a, b in zip(ema(c["close"], 12), ema(c["close"], 26))]
    return clip((line[-1] - ema(line, 9)[-1]) / c["close"][-1] * 500)


def bollinger(c, x):
    p = c["close"][-20:]
    sd = pstdev(p)
    return 0.0 if sd == 0 else clip(-(p[-1] - mean(p)) / (2 * sd))


def breakout(c, x):
    price = c["close"][-1]
    if price > max(c["high"][-21:-1]):
        return 1.0
    if price < min(c["low"][-21:-1]):
        return -1.0
    return 0.0


def volume(c, x):
    avg = mean(c["volume"][-21:-1])
    if avg == 0:
        return 0.0
    move = c["close"][-1] - c["close"][-2]
    direction = (move > 0) - (move < 0)
    return clip(direction * (c["volume"][-1] / avg - 1))


def sentiment(c, x):
    """مؤشر الخوف والطمع (عكسي) مع معدل التمويل. يمتنع إن لم تتوفر البيانات."""
    parts = []
    if x.get("fear_greed") is not None:
        parts.append((50 - x["fear_greed"]) / 40)
    if x.get("funding") is not None:
        parts.append(-x["funding"] * 2000)
    return clip(mean(parts)) if parts else None


GOOD = ("surge", "rally", "approval", "approved", "adoption", "inflow", "record high", "upgrade")
BAD = ("hack", "exploit", "crash", "lawsuit", "ban", "outflow", "liquidation", "fraud")


def news(c, x):
    """تقدير بسيط بالكلمات المفتاحية لعناوين الأخبار الإنجليزية."""
    titles = x.get("headlines")
    if not titles:
        return None
    text = " " + " ".join(titles).lower().replace(",", " ").replace(".", " ") + " "
    good = sum(text.count(f" {w} ") for w in GOOD)
    bad = sum(text.count(f" {w} ") for w in BAD)
    if good + bad < 3:          # عينة أصغر من أن يعتمد عليها
        return None
    return clip((good - bad) / (good + bad))


VOTERS = {
    "الاتجاه القصير": trend,
    "الاتجاه الطويل": long_trend,
    "القوة النسبية RSI": rsi,
    "الزخم MACD": macd,
    "التذبذب بولنجر": bollinger,
    "الاختراق": breakout,
    "حجم التداول": volume,
    "معنويات السوق": sentiment,
    "الأخبار": news,
}
RISK_NAME = "مدير المخاطر"


def votes(candles, extra):
    return {name: fn(candles, extra) for name, fn in VOTERS.items()}


def consensus(v, weights):
    active = {n: s for n, s in v.items() if s is not None}
    total = sum(weights[n] for n in active)
    return sum(weights[n] * s for n, s in active.items()) / total if total else 0.0


def risk_veto(candles, day_loss_pct, cfg):
    """يعيد سبب الرفض، أو None إن كان الشراء مسموحاً. التقلب لم يعد رفضاً بل يقلل الحجم."""
    if day_loss_pct >= cfg["max_daily_loss_pct"]:
        return "بلغت حد الخسارة اليومي"
    return None


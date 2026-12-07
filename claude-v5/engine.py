"""محرك القرار: التعلم، فحص المخاطر، المحفظة، والاختبار على بيانات سابقة."""
import math

import agents
from statistics import pstdev

FEE = 0.001        # رسوم تقديرية 0.1%
SLIP = 0.0005      # انزلاق سعري تقديري
WINDOW = 220       # عدد الشموع التي يراها الوكلاء
# تدرج حجم الصفقة بحسب تقلب السوق (نفس مقياس الرفض السابق: انحراف 24 عائداً ساعياً)
VOL_TIERS = ((2.5, 1.0), (5.0, 0.5), (float("inf"), 0.25))


def volatility(candles):
    p = candles["close"][-25:]
    return pstdev([b / a - 1 for a, b in zip(p, p[1:])]) * 100


def size_factor(vol):
    for bound, factor in VOL_TIERS:
        if vol <= bound:
            return factor
    return VOL_TIERS[-1][1]
BOOK_RATE_DIVISOR = 4      # معدل تعلم الكتاب = معدل السوق ÷ 4 (عيّناته أكثر بكثير)
BOOK_SHRINK_K = 80         # تقليص أوزان الكتاب نحو 1.0 (60 قفلة تعطي 0.43 من الأثر)
PRIOR = {"الأخبار": 0.3}   # خبير الأخبار مجرد عد كلمات، لذلك وزنه مخفف
# قيم احتياطية للاختبار على الماضي فقط. التشغيل يقرأ الحدود الفعلية من المنصة.
RULES = {"min_amt": 5.0, "min_qty": 0.0, "step": "0.000001", "tick": "0.01"}


def new_state(cfg):
    return {
        "budget": float(cfg["budget_usdt"]), "closed": 0, "fees": 0.0, "bar": 0, "buy_bar": 0,
        "sold_bar": None, "buys": [], "stopped": "", "alerted": "", "days": [], "stop": None,
        "entry_vol": None, "size_factor": 1.0,
        "warn": "", "force_sell": False, "voted_at": 0, "stop_retry_at": 0, "notices": {},
        "dust": 0.0, "dust_cost": 0.0, "dust_value": 0.0,
        "cash": float(cfg["budget_usdt"]), "qty": 0.0, "entry": 0.0, "cost": 0.0,
        "weights": {n: 1.0 for n in agents.VOTERS}, "threshold": 0.25,
        "last_candle": 0, "last_votes": {}, "last_close": 0.0, "last_score": 0.0,
        "day": "", "day_start": float(cfg["budget_usdt"]),
        "paused": False, "halted": "", "pending": None, "note": "",
        "exit_fill_rule": "level", "exit_fill_rule_at": None,
        "trades": [], "last_tune": "",
    }


def equity(s, price):
    return s["cash"] + s["qty"] * price


def learn(weights, last_votes, ret, scale=0.02, limit=3.0, rate=0.02):
    """يزيد وزن من أصاب اتجاه الشمعة التالية وينقص وزن من أخطأ."""
    move = max(-limit, min(limit, ret / scale))
    for name, vote in last_votes.items():
        if vote is not None:
            weights[name] *= math.exp(rate * vote * move)
    avg = sum(weights.values()) / len(weights)
    for name in weights:
        weights[name] = min(1.6, max(0.6, weights[name] / avg))


def new_book():
    """أوزان الكتاب المشتركة: عينة واحدة من كل الأسواق، لا سوق واحد."""
    return {"weights": {n: 1.0 for n in agents.VOTERS}, "updates": 0}


def learn_book(book, last_votes, ret, scale=0.02, limit=3.0, rate=0.02):
    """نفس قاعدة التعلم، لكن على أوزان الكتاب المشتركة.

    7 ديسمبر 2026 (موافقة صريحة من صاحب الحساب): التعلم انتقل من السوق الواحد إلى
    الكتاب كله. السبب أن كل سوق كان يتعلم من قفلة أو قفلتين، أي من ضجة، فلا يتحرك
    الوزن أبداً. الآن كل الأسواق تغذي قاموس أوزان واحد، وطبقة السوق تبقى نائمة حتى
    يجمع السوق دليله بنفسه.
    """
    if not last_votes:
        return book
    learn(book["weights"], last_votes, ret, scale, limit, rate)
    book["updates"] = int(book.get("updates", 0)) + 1
    return book


def shrink(weights, sample, k):
    """تقليص نحو 1.0: العينة الصغيرة تحرك الوزن قليلاً، والكبيرة تقترب من كامل الأثر."""
    factor = (float(sample) / (float(sample) + float(k))) if sample and k else 1.0
    return {n: 1.0 + (float(w) - 1.0) * factor for n, w in weights.items()}


def effective_weights(s, cfg, closed_total=None, book=None):
    """مصدر الأوزان: طبقة السوق لو جمعت دليلها، وإلا طبقة الكتاب، وإلا محايد 1.0.

    - طبقة السوق: تبقى نائمة حتى يبلغ هذا السوق نفسه min_closed_trades قفلة (30)،
      وحين تستيقظ تعمل بلا تقليص تماماً كما كانت قبل هذا التغيير.
    - طبقة الكتاب: تعمل بعد book_min_closed_trades قفلة في الكتاب كله (60)، ومقلَّصة
      نحو 1.0 بمعامل closed_total/(closed_total+book_shrink_k=80) حتى لا تقفز.
    - لا تغيير في الحجم ولا الوقف ولا قواعد الخروج: هذه الدالة تُرجع أوزاناً فقط.
    """
    own = int(s.get("closed") or 0)
    book_closed = int(s.get("closed") or 0) if closed_total is None else int(closed_total or 0)
    if own >= cfg["min_closed_trades"]:
        base = s["weights"]   # طبقة السوق كما كانت: لا تقليص، سلوكها لم يتغير
    elif book and int(book.get("updates", 0)) > 0 and book_closed >= cfg.get("book_min_closed_trades", 60):
        base = shrink(book["weights"], book_closed, cfg.get("book_shrink_k", BOOK_SHRINK_K))
    else:
        base = {n: 1.0 for n in s["weights"]}
    return {n: base[n] * PRIOR.get(n, 1.0) for n in base}


def on_candle(s, candles, extra, cfg, closed_total=None, book=None):
    """يعالج شمعة مغلقة جديدة ويعيد 'buy' أو 'sell' أو None."""
    close = candles["close"][-1]
    # بعد فراغ (الجهاز كان مقفولاً) نقدم العداد بعدد الشموع الفائتة ولا نتعلم من الفرق كله
    now, times, elapsed = candles["time"][-1], candles["time"], 1
    if s["voted_at"]:
        elapsed = max(1, round((now - s["voted_at"]) / (times[-1] - times[-2])))
    s["bar"] += elapsed
    s["voted_at"] = now
    if s["last_close"] and elapsed == 1:
        move = close / s["last_close"] - 1
        learn(s["weights"], s["last_votes"], move, cfg["learn_scale"], cfg["learn_clip"])
        if book is not None:
            # الكتاب يرى نحو 100 ضعف عينات السوق، فمعدل تعلمه أبطأ أربع مرات حتى لا يقفز
            learn_book(book, s["last_votes"], move, cfg["learn_scale"], cfg["learn_clip"],
                       rate=cfg["learn_scale"] / BOOK_RATE_DIVISOR)
    v = agents.votes(candles, extra)
    score = agents.consensus(v, effective_weights(s, cfg, closed_total, book))
    s.update(last_votes=v, last_close=close, last_score=score)

    if s["qty"] > 0:
        if s["bar"] - s["buy_bar"] < cfg["min_hold_candles"]:
            s["note"] = "الاحتفاظ بالمركز (أقل مدة احتفاظ)"
            return None
        if score <= -s["threshold"]:
            s["note"] = "الخبراء يصوتون للبيع"
            return "sell"
        s["note"] = "الاحتفاظ بالمركز"
        return None
    if score < s["threshold"]:
        s["note"] = "لا توجد أغلبية كافية للشراء"
        return None
    if s["sold_bar"] is not None and s["bar"] - s["sold_bar"] < cfg["cooldown_candles"]:
        s["note"] = "فترة انتظار بعد البيع لتقليل الرسوم"
        return None
    if sum(s["bar"] - b < 168 for b in s["buys"]) >= cfg["max_buys_per_168_candles"]:
        s["note"] = "بلغ الحد الأقصى لعدد مرات الشراء"
        return None
    eq = equity(s, close)
    day_loss = max(0.0, (s["day_start"] - eq) / s["day_start"] * 100)
    veto = agents.risk_veto(candles, day_loss, cfg)
    if s["paused"]:
        veto = "الشراء متوقف بأمرك"
    if veto:
        s["note"] = "مرفوض: " + veto
        return None
    vol = volatility(candles)
    s["entry_vol"], s["size_factor"] = round(vol, 2), size_factor(vol)
    s["note"] = "الخبراء يصوتون للشراء"
    return "buy"


def exit_reason(s, price, cfg):
    """وقف الخسارة وجني الربح، يفحصان باستمرار بين الشموع."""
    if s["qty"] <= 0:
        return None
    change = (price / s["entry"] - 1) * 100
    if change <= -cfg["stop_loss_pct"]:
        return "وقف الخسارة"
    if change >= cfg["take_profit_pct"]:
        return "جني الربح"
    return None


def min_trade(price, cfg, rules):
    """أقل صفقة آمنة، بهامش حتى يظل المركز قابلاً للبيع بعد الرسوم ووقف الخسارة."""
    return max(rules["min_amt"], rules["min_qty"] * price) / (1 - cfg["stop_loss_pct"] / 100) * 1.1


def trade_limit(cash, eq, cfg):
    return min(cash, eq * max(cfg["max_trade_fraction"], cfg["trade_fraction"]))


def capital_stop(s, price, cfg, rules, pool=None):
    """رسالة إن صار رأس المال أصغر من أن يفتح أي صفقة، وإلا نص فارغ.

    القياس على ما يمكن إنفاقه فعلاً: pool = (النقد الحر، المتاح تحت سقف التشغيل) من خطة
    المحفظة، لأن حجم الأمر يأتي من المحفظة لا من شريحة السوق. بلا pool يُقاس على الشريحة.
    """
    if s["qty"] > 0 or s["pending"]:
        return ""
    floor = min_trade(price, cfg, rules)
    limit = min(pool) if pool else trade_limit(s["cash"], equity(s, price), cfg)
    if limit + 1e-9 >= floor:
        return ""
    return f"البوت متوقف: رأس المال لا يكفي. أقل صفقة {floor:.2f} والمسموح {limit:.2f} USDT"


def buy_amount(s, price, cfg, rules):
    """يعيد مبلغ الشراء بعد تدرج التقلب، أو 0 إن كان الحد الأدنى للمنصة أكبر من المسموح."""
    eq = equity(s, price)
    floor = min_trade(price, cfg, rules)
    amount = max(eq * cfg["trade_fraction"] * s.get("size_factor", 1.0), floor)
    limit = trade_limit(s["cash"], eq, cfg)
    if amount > limit + 1e-9:
        s["note"] = f"الميزانية صغيرة: أقل صفقة آمنة {floor:.2f} والمسموح {limit:.2f} USDT"
        return 0.0
    return amount


def apply_buy(s, qty, spent, when, why):
    """qty: الكمية المستلمة بعد الرسوم. spent: المبلغ المدفوع بالدولار الرقمي."""
    s["cash"] -= spent
    s["buy_bar"] = s["bar"]
    s["buys"] = [b for b in s["buys"] if s["bar"] - b < 168] + [s["bar"]]
    s["qty"], s["cost"], s["entry"] = qty, spent, spent / qty
    s["trades"].append({"time": when, "side": "شراء", "price": s["entry"], "pnl": None, "why": why,
                        "vol": s.get("entry_vol"), "factor": s.get("size_factor"),
                        "size": round(spent, 2)})


def apply_sell(s, qty, received, when, why, rules=RULES):
    share = min(1.0, qty / s["qty"])
    basis = s["cost"] * share                  # تكلفة الجزء المباع: أساس حساب العائد %
    pnl = received - s["cost"] * share
    price = received / qty
    s["cash"] += received
    s["qty"] -= qty
    s["cost"] *= 1 - share
    if s["qty"] > 1e-12 and s["qty"] * price < rules["min_amt"] and share > 0.9:
        # بقايا لا يمكن بيعها: تسجل وتخصم تكلفتها من ربح الصفقة
        pnl -= s["cost"]
        s["dust"] += s["qty"]
        s["dust_cost"] += s["cost"]
        s["dust_value"] += s["qty"] * price
        s["qty"] = 0.0
    s["trades"].append({"time": when, "side": "بيع", "price": price, "pnl": pnl, "why": why,
                        "notional": round(basis, 4),
                        "fill": s.get("exit_fill_rule", "level"),
                        "pnl_pct": round(pnl / basis * 100, 4) if basis else None})
    if s["qty"] <= 1e-12:
        s["cost"] = s["entry"] = 0.0
        s["qty"], s["force_sell"] = 0.0, False
        s["closed"] += 1
        s["sold_bar"] = s["bar"]
    s["trades"] = s["trades"][-200:]


def paper_fill(s, side, price, cfg, when, why, rules=RULES, amount=None):
    if side == "buy":
        spent = buy_amount(s, price, cfg, rules) if amount is None else float(amount)
        if spent > 0:
            s["fees"] += spent * FEE
            apply_buy(s, spent * (1 - FEE) / (price * (1 + SLIP)), spent, when, why)
    elif s["qty"] > 0:
        gross = s["qty"] * price * (1 - SLIP)
        s["fees"] += gross * FEE
        apply_sell(s, s["qty"], gross * (1 - FEE), when, why, rules)


def slice_candles(c, a, b):
    return {k: v[a:b] for k, v in c.items()}


def backtest(c, cfg, threshold, start=WINDOW, end=None, rules=RULES, learned=None):
    """يعيد تشغيل الاستراتيجية على الماضي. الأخبار والمعنويات غير داخلة لعدم توفر تاريخها."""
    end = end or len(c["close"])
    s = new_state(cfg)
    s["threshold"] = threshold
    if learned:                     # ما تعلمه من فترة سابقة: الأوزان وعدد الصفقات
        s["weights"], s["closed"] = dict(learned[0]), learned[1]
    before = s["closed"]
    peak, drawdown, stopped = s["cash"], 0.0, 0
    for i in range(start, end):
        w = slice_candles(c, i + 1 - WINDOW, i + 1)
        price, day = w["close"][-1], w["time"][-1] // 86_400_000
        if day != s["day"]:
            s["day"], s["day_start"] = day, equity(s, price)
        if s["qty"] > 0:
            stop = s["entry"] * (1 - cfg["stop_loss_pct"] / 100)
            take = s["entry"] * (1 + cfg["take_profit_pct"] / 100)
            if w["low"][-1] <= stop:
                paper_fill(s, "sell", min(stop, w["open"][-1]), cfg, 0, "وقف الخسارة", rules)
            elif w["high"][-1] >= take:
                paper_fill(s, "sell", take, cfg, 0, "جني الربح", rules)
        action = on_candle(s, w, {}, cfg)
        if action:
            paper_fill(s, action, price, cfg, 0, "تصويت", rules)
        stopped += bool(capital_stop(s, price, cfg, rules))
        eq = equity(s, price)
        peak = max(peak, eq)
        drawdown = max(drawdown, (peak - eq) / peak * 100)
    budget = cfg["budget_usdt"]
    first, last = c["close"][start], c["close"][end - 1]
    return {
        "return_pct": (equity(s, last) / budget - 1) * 100,
        "max_drawdown_pct": drawdown,
        "trades": s["closed"] - before,
        "learned": (s["weights"], s["closed"]),
        "fees_pct": s["fees"] / budget * 100,
        "fees_pct_month": s["fees"] / budget * 100 * 720 / max(end - start, 1),
        "stopped_candles": stopped,
        "buy_hold_pct": (last / first - 1) * 100,
    }


def tune(c, cfg, current, rules=RULES):
    """يختار عتبة على أول 60% ولا يعتمدها إلا إذا تفوقت بهامش واضح على فترتين
    لاحقتين لم تدخلا في الاختيار، مع عدد كاف من الصفقات."""
    n, need = len(c["close"]), cfg["min_closed_trades"]
    if n < WINDOW + 400:
        return current
    cut = WINDOW + int((n - WINDOW) * 0.6)
    mid = cut + (n - cut) // 2
    train = {t: backtest(c, cfg, t, WINDOW, cut, rules) for t in (0.25, 0.3, 0.4)}
    train = {t: r for t, r in train.items() if r["trades"] >= need}
    if not train:
        return current
    best = max(train, key=lambda t: train[t]["return_pct"])
    if best == current:
        return current
    for a, b in ((cut, mid), (mid, n)):
        new = backtest(c, cfg, best, a, b, rules)
        old = backtest(c, cfg, current, a, b, rules)
        if new["trades"] < max(3, need // 5) or new["return_pct"] < old["return_pct"] + 0.5:
            return current
    return best


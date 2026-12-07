"""التشغيل: python app.py"""
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agents
import engine
import notify
import validation
from bybit import DEFINITE, FINAL, NOT_FOUND, Bybit, BybitError, market_extra, round_down
from binance import Binance

HERE = Path(__file__).resolve().parent
DEFAULTS = {
    "mode": "paper", "live_confirm": "", "symbols": ["BTCUSDT"], "interval": "60",
    "budget_usdt": 1000, "trade_fraction": 0.2, "max_trade_fraction": 0.5,
    "stop_loss_pct": 3.0, "take_profit_pct": 6.0,
    "max_daily_loss_pct": 3.0, "max_volatility_pct": 2.5,
    "min_closed_trades": 30, "tune_candles": 5000, "min_paper_days": 30,
    "learn_scale": 0.02, "learn_clip": 3.0, "stop_trigger_direction": 2,
    "min_hold_candles": 12, "cooldown_candles": 24, "max_buys_per_168_candles": 3,
    "max_open_positions": 6, "max_deployment_pct": 0.85, "profit_target_equity": 0, "stop_equity": 0,
    "step_entries": 0, "step_size_usd": 0, "halt_test": False,
    "profit_target_pct": 3.0, "profit_deadline": "",
    "validation_candles": 26000, "config_version": 4, "telegram_token": "", "telegram_chat": "",
    "api_key": "", "api_secret": "", "password_hash": "",
    "host": "127.0.0.1", "port": 8080, "tls_cert": "", "tls_key": "",
    "live_url": "https://api.bybit.com", "testnet_url": "https://api-testnet.bybit.com",
    "feed": "binance", "feed_url": "",
}
LOOPBACK = ("127.0.0.1", "localhost")
GRACE, GIVE_UP = 120, 600
STOP_RETRY, REPEAT, MAX_FAILS = 300, 3600, 3
HEARTBEAT = "heartbeat.json"      # ثوان قبل التحقق من أمر لا يظهر، وقبل اعتباره غير موجود
PRICE_REFRESH = 10                # ثوان بين تحديث أسعار العرض (طلب واحد لكل الأسواق)
SOURCE_VERSION = "claude-v5.0"    # يظهر في تغذية الآراء التي يقرأها غيرنا
CHECK_FILE = "live_check_ok.json"
NOTICES = "notices_paper.json"   # سجل التنبيهات: نوع واحد لكل يوم


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)      # لا أثر له تقريباً على ويندوز
    except OSError:
        pass
    os.replace(tmp, path)


def read_json(path, default):
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        raise SystemExit(f"الملف {path.name} تالف أو لا يمكن قراءته. أصلحه أو استعد نسخة منه "
                         "(لا تحذف ملف state إن كان هناك مركز مفتوح)") from None
    return data


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return f"{salt}${digest.hex()}"


def check_password(password, stored):
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def paper_days(symbol, state_dir):
    return len(read_json(state_dir / f"state_paper_{symbol}.json", {}).get("days", []))


def load_config(path=HERE / "config.json", checking=False):
    """checking=True لسكربت تجربة المنصة، ويتجاوز شروط تفعيل الحقيقي فقط."""
    user = read_json(path, {})
    stored = dict(user)
    if "symbol" in stored:                       # ترقية إعدادات النسخة الأولى
        stored.setdefault("symbols", [stored.pop("symbol")])
    if user and stored.get("config_version", 0) < 3 and stored.get("min_closed_trades") == 20:
        del stored["min_closed_trades"]          # القيمة الافتراضية القديمة
    if user and stored.get("config_version", 0) < 4 and (
            stored.get("learn_scale"), stored.get("learn_clip")) == (0.01, 1.0):
        del stored["learn_scale"], stored["learn_clip"]      # مقياس التعلم القديم
    stored["config_version"] = 4
    cfg = {**DEFAULTS, **stored}
    plain = cfg.pop("password", "")              # كلمة مرور صريحة تتحول إلى بصمة وتحذف
    if plain:
        cfg["password_hash"] = hash_password(plain)
    elif not cfg["password_hash"]:
        new = secrets.token_urlsafe(12)
        cfg["password_hash"] = hash_password(new)
        print("كلمة المرور (تظهر مرة واحدة فقط، احفظها الآن):", new, flush=True)
    if cfg != user:
        save(path, cfg)
    cfg["api_key"] = os.environ.get("BYBIT_API_KEY") or cfg["api_key"]
    cfg["api_secret"] = os.environ.get("BYBIT_API_SECRET") or cfg["api_secret"]
    cfg["telegram_token"] = os.environ.get("TELEGRAM_TOKEN") or cfg["telegram_token"]
    cfg["telegram_chat"] = os.environ.get("TELEGRAM_CHAT") or cfg["telegram_chat"]
    validate(cfg, path.parent, checking)
    return cfg


def validate(cfg, folder, checking=False):
    def need(ok, message):
        if not ok:
            raise SystemExit(message)

    symbols, mode = cfg["symbols"], cfg["mode"]
    need(mode in ("paper", "testnet", "live"), "mode يجب أن يكون paper أو testnet أو live")
    need(isinstance(symbols, list) and symbols and len(set(symbols)) == len(symbols)
         and all(re.fullmatch(r"[A-Z0-9]{2,15}USDT", s) for s in symbols),
         'symbols قائمة بلا تكرار مثل ["BTCUSDT", "ETHUSDT"]')
    need(0 < cfg["trade_fraction"] <= 1 and 0 < cfg["max_trade_fraction"] <= 1
         and cfg["budget_usdt"] > 0 and 0 < cfg["stop_loss_pct"] < 50,
         "راجع قيم الميزانية ونسبة الصفقة ووقف الخسارة")
    for key in ("learn_scale", "learn_clip"):
        need(type(cfg[key]) in (int, float) and 0 < cfg[key] < float("inf"), f"{key} يجب أن يكون رقماً أكبر من صفر")
    need(type(cfg["stop_trigger_direction"]) is int and cfg["stop_trigger_direction"] in (0, 1, 2),
         "stop_trigger_direction يجب أن يكون 0 أو 1 أو 2")
    need(cfg["host"] in LOOPBACK or (cfg["tls_cert"] and cfg["tls_key"]),
         "لا يسمح بفتح اللوحة على الشبكة دون HTTPS. استخدم Tailscale أو أضف tls_cert و tls_key")
    if mode != "paper":
        need(cfg["api_key"] and cfg["api_secret"], "أضف مفاتيح API")
        for f in folder.glob(f"state_{mode}_*.json"):
            symbol = f.stem.split("_")[-1]
            s = read_json(f, {})
            need(symbol in symbols or not (s.get("qty") or s.get("pending") or s.get("stop")),
                 f"يوجد مركز أو أمر مفتوح في {symbol}. أعده إلى symbols قبل التشغيل")
    if mode != "live":
        for f in folder.glob("state_live_*.json"):
            s = read_json(f, {})
            need(not (s.get("qty") or s.get("pending") or s.get("stop")),
                 f"يوجد مركز أو أمر حقيقي مفتوح ({f.name}). أغلقه في وضع live قبل تغيير الوضع")
    if mode == "live" and not checking:
        need(cfg["live_confirm"] == "I_ACCEPT_RISK", 'للتداول الحقيقي اكتب "live_confirm": "I_ACCEPT_RISK"')


def live_gates(cfg, folder, symbols, checking=False):
    """التداول الحقيقي مقفول حتى تنجح الاختبارات على الإعدادات والكود الحاليين."""
    problem = validation.problem(cfg, folder, symbols)
    if problem:
        raise SystemExit("التداول الحقيقي مقفول: " + problem)
    if checking:
        return
    checked = read_json(folder / CHECK_FILE, {})
    for symbol in symbols:
        days = paper_days(symbol, folder)
        if days < cfg["min_paper_days"]:
            raise SystemExit(f"{symbol}: المحاكاة عملت {days} يوماً من {cfg['min_paper_days']} المطلوبة")
        entry = checked.get(symbol)
        if not isinstance(entry, dict) or entry.get("fingerprint") != validation.fingerprint(cfg):
            raise SystemExit(f"{symbol}: شغل python check_exchange.py (أي تعديل يلغي الفحص السابق)")


def allocate(cfg, client, folder):
    """يحسب الحد الأدنى قبل تقسيم الميزانية، ويقلل عدد العملات (بترتيب القائمة) إن لم تكف.
    لا يعيد التوزيع مع وجود مركز أو أمر مفتوح. يعيد {العملة: ميزانيتها}."""
    mode, symbols = cfg["mode"], cfg["symbols"]
    paths = {f.stem.split("_")[-1]: f for f in folder.glob(f"state_{mode}_*.json")}
    states = {k: read_json(f, {}) for k, f in paths.items()}
    record = folder / f"alloc_{mode}.json"
    old = read_json(record, {})
    total = float(cfg["budget_usdt"])
    busy = any(s.get("qty") or s.get("pending") or s.get("stop") for s in states.values())
    if busy:
        active = old.get("active") or [s for s in symbols if s in states]
        if old and old["total"] != total:
            raise SystemExit("لا يمكن تغيير الميزانية مع وجود مركز مفتوح")
        if not set(active) <= set(symbols):
            raise SystemExit("لا يمكن حذف عملة مع وجود مركز مفتوح")
        if mode == "live":
            return {s: states[s]["budget"] for s in active}, False
        return {s: states[s].get("budget", total / len(active)) for s in active}, False
    # رأس المال الفعلي = ما تبقى في الحالات السابقة + أي تغيير في ميزانية الإعدادات
    before = sum(s.get("budget", 0) for s in states.values())
    pool = sum(s.get("cash", 0) for s in states.values()) + total - before if states else total
    if pool <= 0:
        raise SystemExit("لم يتبق رأس مال")
    floors = [engine.min_trade(client.price(s), cfg, client.rules(s)) for s in symbols]
    fraction = max(cfg["max_trade_fraction"], cfg["trade_fraction"])
    count = len(symbols)
    # هامش 10% حتى لا توقف خسارة صغيرة إحدى العملات بعد التقسيم مباشرة
    while count > 1 and pool / count * fraction < max(floors[:count]) * 1.1:
        count -= 1
    active = symbols[:count]
    shares = {s: total / count for s in active}
    if old.get("active") == active and old.get("total") == total:
        return shares, False
    return shares, (record, states, paths, pool, total)


def apply_allocation(cfg, folder, shares, change):
    if not change:
        return
    record, states, paths, pool, total = change
    for symbol in sorted(set(states) | set(shares)):
        path = folder / f"state_{cfg['mode']}_{symbol}.json"
        share = shares.get(symbol, 0.0)
        s = {**engine.new_state({**cfg, "budget_usdt": share}), **states.get(symbol, {})}
        cash = pool / len(shares) if symbol in shares else 0.0
        s.update(budget=share, cash=cash, day="", day_start=cash)
        save(path, s)
    save(record, {"active": list(shares), "total": total})


def make_client(cfg):
    """مصدر بيانات السوق: Binance افتراضاً، أو Bybit إن طُلب في الإعدادات."""
    return Binance(cfg) if cfg.get("feed") == "binance" else Bybit(cfg)


class Bot:
    """عملة واحدة بميزانيتها وحالتها المستقلة."""

    def __init__(self, cfg, client=None, state_dir=HERE, fund=None, mark_entry=None):
        self.cfg, self.client = cfg, client or make_client(cfg)
        self.book = None  # shared book weights, passed in by the portfolio
        self.fund = fund
        self.mark_entry = mark_entry
        self.path = state_dir / f"state_{cfg['mode']}_{cfg['symbol']}.json"
        fresh = engine.new_state(cfg)
        old = read_json(self.path, {})
        self.state = {**fresh, **old}
        if old and "closed" not in old:
            self.state["closed"] = sum(t["side"] == "بيع" for t in old.get("trades", []))
        if old:
            self.rebudget(old.get("budget", cfg["budget_usdt"]))
            if "voted_at" not in old:
                self.state["voted_at"] = old.get("last_candle", 0)
        # قاعدة تنفيذ الخروج: السعر المفحوص، والوقف/الهدف شرط فقط. الصفقات الأقدم توسم "level"
        if self.state.get("exit_fill_rule") != "check_price":
            self.state["exit_fill_rule"] = "check_price"
            self.state["exit_fill_rule_at"] = self.now()
            for t in self.state.get("trades", []):
                if t.get("side") == "بيع" and "fill" not in t:
                    t["fill"] = "level"      # قبل الإصلاح: نفذت عند مستوى الوقف/الهدف
            save(self.path, self.state)
        self.failures = 0
        self.lock = threading.RLock()
        self.price, self.error, self.updated = 0.0, "", ""
        self.bars = None            # عدد الشموع المتاحة: للعرض فقط، لا يدخل في أي قرار
        self._rules = (0.0, None)

    def rebudget(self, before):
        s, now = self.state, float(self.cfg["budget_usdt"])
        if abs(now - before) < 1e-9:
            s["budget"] = now
            return
        if s["qty"] or s["pending"] or s["cash"] + now - before < 0:
            raise SystemExit(f"{self.cfg['symbol']}: لا يمكن تغيير الميزانية الآن. أغلق المركز أولاً")
        s["cash"] += now - before
        s["day_start"] += now - before
        s["budget"] = now

    def rules(self):
        at, value = self._rules
        if value is None or time.time() - at > 3600:
            try:
                value = self.client.rules(self.cfg["symbol"])
                self._rules = (time.time(), value)
            except Exception:
                if value is None:          # وإلا نستمر بآخر قيم معروفة
                    raise
        return value

    def persist(self):
        save(self.path, self.state)

    @staticmethod
    def now():
        return time.strftime("%Y-%m-%d %H:%M")

    # ---------- الأوامر ----------
    def available(self, rules):
        """الكمية الممكن بيعها. إن تعذر قراءة المحفظة نستخدم الكمية المسجلة، والمنصة ترفض الزائد."""
        try:
            return self.client.sellable(self.cfg["symbol"], self.state["qty"])
        except Exception:
            return round_down(self.state["qty"], rules["step"])

    def too_small(self, qty, price, rules):
        if float(qty) > 0 and float(qty) * price >= rules["min_amt"]:
            return False
        self.state["warn"] = "الكمية المتاحة أقل من حد البيع. راجع حسابك على Bybit"
        self.persist()
        return True

    def trade(self, side, price, why):
        s, cfg = self.state, self.cfg
        rules = self.rules()
        if cfg["mode"] == "paper":
            amount = None
            if side == "buy" and self.fund:
                plan = self.fund()
                if plan.get("halted") or s.get("paused"):
                    s["note"] = "الشراء متوقف: وقف الجولة أو إيقاف مؤقت"
                    return self.persist()
                if plan["open"] >= cfg["max_open_positions"]:
                    s["note"] = f"الحد الأقصى للمراكز المفتوحة ({cfg['max_open_positions']})"
                    return self.persist()
                factor = s.get("size_factor", 1.0)
                share = cfg["trade_fraction"] + (cfg["max_trade_fraction"] - cfg["trade_fraction"]) * factor
                want = max(plan["equity"] * share, engine.min_trade(price, cfg, rules))
                step_n = int(cfg.get("step_entries") or 0)
                step_usd = float(cfg.get("step_size_usd") or 0)
                if step_n and step_usd and int(plan.get("entries_done") or 0) < step_n:
                    want = min(want, step_usd)      # أول دخولين صغيران لإثبات الأنابيب
                if want > plan["free_cash"] + 1e-9:
                    s["note"] = f"لا يوجد نقد كافٍ: المطلوب {want:.2f} والمتاح {plan['free_cash']:.2f} USDT"
                    return self.persist()
                room = plan["equity"] * cfg["max_deployment_pct"] - plan.get("deployed", 0.0)
                if want > room + 1e-9:
                    s["note"] = (f"سقف التشغيل {cfg['max_deployment_pct'] * 100:.0f}%: "
                                 f"المطلوب {want:.2f} والمتاح {max(room, 0):.2f} USDT")
                    return self.persist()
                amount = want
            engine.paper_fill(s, side, price, cfg, self.now(), why, rules, amount=amount)
            if side == "buy" and s["qty"] > 0 and self.mark_entry:
                try:
                    self.mark_entry()
                except Exception as e:
                    print("تعذر عدّاد الدخول:", e, flush=True)
            if side == "buy" and s["qty"] > 0:
                s["opened_at"] = time.time()      # بداية نافذة فحص الوقف للمركز الجديد
                s["stop_check_at"] = s["opened_at"]
                print(f"شراء {cfg['symbol']}: تقلب {s.get('entry_vol')}% × {s.get('size_factor')}"
                      f" = {s['cost']:.2f} USDT", flush=True)
            return self.persist()
        if s["pending"] or (s["halted"] and side == "buy"):
            return
        if side == "buy":
            amount = engine.buy_amount(s, price, cfg, rules)
            if amount <= 0:
                return self.persist()
            qty = f"{amount:.2f}"
        else:
            # يفحص قبل إلغاء الوقف حتى لا نزيل الحماية دون قدرة على البيع
            if s["qty"] <= 0 or self.too_small(self.available(rules), price, rules):
                return
            if not self.release_stop() or s["qty"] <= 0:
                return
            qty = self.available(rules)
            if self.too_small(qty, price, rules):
                return self.protect()
        link = "bot-" + uuid.uuid4().hex[:24]
        s["pending"] = {"id": link, "side": side, "why": why, "sent": time.time()}
        self.persist()          # يحفظ قبل الإرسال حتى لا يتكرر الأمر إذا انقطع الاتصال
        try:
            self.client.send_market(cfg["symbol"], "Buy" if side == "buy" else "Sell", qty, link)
        except BybitError as e:
            if e.code in DEFINITE:          # رفض قطعي. غير ذلك يبقى معلقاً حتى يتأكد
                s["pending"] = None
                self.persist()
                if side == "sell":
                    self.protect()          # يعيد الوقف بعد فشل البيع
            raise
        self.reconcile()
        if side == "buy":
            self.protect()

    def fill(self, order, side, why):
        s = self.state
        qty, value = float(order.get("cumExecQty") or 0), float(order.get("cumExecValue") or 0)
        if qty <= 0:
            return
        detail = order.get("cumFeeDetail") or {}
        coin = self.rules()["base"] if side == "buy" else "USDT"
        fee = float((detail.get(coin) if detail else order.get("cumExecFee")) or 0)
        s["fees"] += fee * (value / qty if side == "buy" else 1)
        if side == "buy":
            s["stop_retry_at"] = 0                    # مركز جديد: يوضع وقفه فوراً
            s["notices"] = {}                         # ولا يحجب تنبيهه تنبيه قديم
            engine.apply_buy(s, qty - fee, value, self.now(), why)     # رسوم الشراء تخصم من العملة
        elif s["qty"] > 0:
            engine.apply_sell(s, qty, value - fee, self.now(), why, self.rules())

    def confirmed_missing(self, record, kind):
        """لأمر لا يظهر: يحاول إلغاءه. True فقط إن أكدت المنصة أنه غير موجود بعد مهلة كافية."""
        age = time.time() - record["sent"]
        if age <= GRACE:
            return False
        try:
            self.client.cancel(self.cfg["symbol"], record["id"], kind)
        except BybitError as e:
            return (e.code == NOT_FOUND and age > GIVE_UP
                    and self.client.order(self.cfg["symbol"], record["id"], kind) is None)
        # قُبل الإلغاء. أمر وقف ما زال لا يظهر بعد المهلة الطويلة يعتبر ملغى ويعاد وضعه
        return (kind == "tpslOrder" and age > GIVE_UP
                and self.client.order(self.cfg["symbol"], record["id"], kind) is None)

    def reconcile(self):
        s, p = self.state, self.state["pending"]
        if not p:
            return
        o = self.client.order(self.cfg["symbol"], p["id"])
        if o is None or o["orderStatus"] not in FINAL:
            if time.time() - p["sent"] > GRACE:
                s["halted"] = "أمر غير مؤكد. جار التحقق منه، راجع Bybit"
                self.persist()
            if o is None and self.confirmed_missing(p, "Order"):
                s["pending"], s["halted"] = None, ""
                self.persist()
            return
        self.fill(o, p["side"], p["why"])
        s["pending"], s["halted"] = None, ""
        self.persist()

    # ---------- وقف الخسارة على المنصة ----------
    def protect(self):
        """يتابع أمر الوقف على المنصة، ويضعه إن كان المركز بلا حماية."""
        s, cfg = self.state, self.cfg
        if cfg["mode"] == "paper" or s["pending"]:
            return
        stop = s["stop"]
        if stop:
            o = self.client.order(cfg["symbol"], stop["id"], "tpslOrder")
            if o is None:
                stop["seen"] = False
                s["warn"] = "أمر الوقف غير مؤكد على المنصة"
                if not self.confirmed_missing(stop, "tpslOrder"):
                    return self.persist()
                s["stop"] = None                 # غير موجود قطعاً، فيوضع من جديد
            elif o["orderStatus"] in FINAL:
                self.fill(o, "sell", "وقف الخسارة (على المنصة)")
                s["stop"] = None
            else:
                stop["seen"], s["warn"] = True, ""
                return self.persist()
            self.persist()
        if s["qty"] <= 0 or time.time() < s["stop_retry_at"]:
            return                    # بعد رفض الوقف ننتظر قبل المحاولة التالية
        rules = self.rules()
        trigger = round_down(s["entry"] * (1 - cfg["stop_loss_pct"] / 100), rules["tick"])
        if self.price and self.price <= float(trigger):
            return                    # السعر تحت الوقف: البيع الفوري من البرنامج
        qty = self.available(rules)
        link = "stp-" + uuid.uuid4().hex[:24]
        s["stop"] = {"id": link, "trigger": trigger, "sent": time.time(), "seen": False}
        self.persist()
        try:
            self.client.send_stop(cfg["symbol"], qty, trigger, link)
            s["stop"]["seen"], s["warn"], s["stop_retry_at"] = True, "", 0
        except BybitError as e:
            s["stop_retry_at"] = time.time() + STOP_RETRY
            s["warn"] = f"لا يوجد وقف مؤكد على المنصة: {e}"
            if e.code in DEFINITE:
                s["stop"] = None
        self.persist()

    def release_stop(self):
        """يلغي أمر الوقف قبل البيع. يعيد False إن لم يتأكد الإلغاء."""
        s, stop = self.state, self.state["stop"]
        if not stop:
            return True
        try:
            self.client.cancel(self.cfg["symbol"], stop["id"], "tpslOrder")
        except BybitError:
            pass                      # ربما تنفذ قبل الإلغاء، والاستعلام يحسم
        o = self.client.order(self.cfg["symbol"], stop["id"], "tpslOrder")
        if o is not None and o["orderStatus"] in FINAL:
            self.fill(o, "sell", "وقف الخسارة (على المنصة)")
        elif o is not None or not self.confirmed_missing(stop, "tpslOrder"):
            s["warn"] = "في انتظار تأكيد إلغاء أمر الوقف"
            self.persist()
            return False
        s["stop"], s["warn"] = None, ""
        self.persist()
        return True

    # ---------- التنبيهات ----------
    def watch_capital(self, price, today):
        """ينبه فور توقف البوت لنقص رأس المال، ويكرر التنبيه يومياً."""
        s = self.state
        pool = None
        if self.fund:                       # الحجم يأتي من المحفظة، فالتنبيه يقاس عليها
            try:
                plan = self.fund()
                room = plan["equity"] * self.cfg["max_deployment_pct"] - plan.get("deployed", 0.0)
                pool = (plan["free_cash"], room)
            except Exception:
                pool = None
        message = engine.capital_stop(s, price, self.cfg, self.rules(), pool)
        if message != s["stopped"] and not message:
            s["alerted"] = ""
        s["stopped"] = message
        if message and s["alerted"] != today:
            print("تنبيه:", self.cfg["symbol"], message, flush=True)
            s["alerted"] = today          # يُرسل مرة واحدة يومياً من تنبيه المحفظة المجمّع
        self.persist()

    def alert_problems(self, now=None):
        """تنبيه هاتف لغياب الوقف والأمر غير المؤكد والأخطاء المتكررة. يكرر كل ساعة."""
        now = now or time.time()
        with self.lock:
            s = self.state
            problems = {
                "halted": s["halted"], "warn": s["warn"],
                "errors": (f"أخطاء متكررة ({self.failures}): {self.error}"
                           if self.failures >= MAX_FAILS else ""),
            }
            due = {}
            for kind, text in problems.items():
                at, last = s["notices"].get(kind, (0, ""))
                if text and (now - at >= REPEAT or (kind != "errors" and text != last)):
                    due[kind] = text
        for kind, text in due.items():
            print("تنبيه:", self.cfg["symbol"], text, flush=True)
            with self.lock:               # الإرسال من تنبيه المحفظة المجمّع، مرة لكل نوع يومياً
                s["notices"][kind] = [now, text]
                self.persist()

    # ---------- الدورة ----------
    def step(self):
        self.guard()
        self.scan()

    def minute_low(self, minutes=1):
        """أدنى سعر في الدقائق الأخيرة: يفحص الوقف بين اللقطات لا عند السعر المأخوذ فقط."""
        fn = getattr(self.client, "low_minutes", None)
        if not fn:
            return None
        try:
            return fn(self.cfg["symbol"], minutes)
        except Exception:
            return None

    def guard(self):
        """المرحلة الأولى: سعر وفحص وقف كل مركز مفتوح، قبل مسح السوق بحثاً عن دخول."""
        cfg = self.cfg
        price = self.client.price(cfg["symbol"])
        today = time.strftime("%Y-%m-%d", time.gmtime())
        errors, done = [], False
        with self.lock:
            s = self.state
            self.price = price
            for check in (self.reconcile, self.protect):   # خطأ هنا لا يمنع وقف الخسارة
                try:
                    check()
                except Exception as e:
                    errors.append(str(e))
            if not s["pending"]:
                s["halted"] = ""
                if s["qty"] <= 0:
                    s["force_sell"], s["warn"] = False, ""
            if s["day"] != today:
                s["day"], s["day_start"] = today, engine.equity(s, price)
            reason = "بيع يدوي" if s["force_sell"] and s["qty"] > 0 else engine.exit_reason(s, price, cfg)
            if reason in ("وقف الخسارة", "جني الربح") and s["entry"]:
                # الوقف والهدف شرطان فقط: البيع عند السعر المفحوص، لا عند مستوى الوقف أو الهدف
                self.trade("sell", price, reason)
                reason, done = None, True
            if not reason and s["qty"] > 0 and s["entry"]:
                now = time.time()
                since = max(float(s.get("stop_check_at") or 0), float(s.get("opened_at") or 0))
                mins = int(min(10, max(1, (now - since) // 60 + 2))) if since else 3
                low = self.minute_low(mins)       # كل دقيقة منذ آخر فحص، لا الدقيقة الأخيرة فقط
                s["stop_check_at"] = now
                self.persist()
                if low is not None:
                    stop_px = s["entry"] * (1 - cfg["stop_loss_pct"] / 100)
                    if low <= stop_px:            # الوقف شرط لا سعر: البيع عند السعر المفحوص
                        self.trade("sell", price, "وقف الخسارة (أدنى الفترة)")
                        done = True
            if reason:
                self.trade("sell", price, reason)
            try:
                self.watch_capital(price, today)
            except Exception as e:
                errors.append(str(e))
        self.updated = time.strftime("%H:%M:%S")
        if errors and not done:
            raise RuntimeError(" | ".join(errors))

    def scan(self):
        """المرحلة الثانية: شموع السوق وقرار الدخول."""
        cfg = self.cfg
        today = time.strftime("%Y-%m-%d", time.gmtime())
        price = self.price
        with self.lock:
            s = self.state
        candles = self.client.candles(cfg["symbol"], cfg["interval"])
        self.bars = len(candles["close"])          # للعرض في اللوحة: هل تاريخ السوق كافٍ للتقييم
        new = len(candles["close"]) >= engine.WINDOW and candles["time"][-1] > s["last_candle"]
        if new:
            extra = market_extra(self.client, cfg["symbol"])
            threshold, tuned = s["threshold"], s["last_tune"]
            if tuned != today and s["closed"] >= cfg["min_closed_trades"]:
                history = self.client.candles(cfg["symbol"], cfg["interval"], cfg["tune_candles"])
                threshold, tuned = engine.tune(history, cfg, threshold, self.rules()), today
            with self.lock:
                s["threshold"], s["last_tune"] = threshold, tuned
                s["last_candle"] = candles["time"][-1]
                window = engine.slice_candles(candles, -engine.WINDOW, None)
                action = engine.on_candle(s, window, extra, cfg, getattr(self, "closed_total", None),
                                          getattr(self, "book", None))
                if today not in s["days"] and not s["stopped"]:     # أيام التوقف لا تحسب
                    s["days"] = (s["days"] + [today])[-400:]
                self.persist()
                if action:
                    self.trade(action, price, "تصويت الخبراء")
        self.updated = time.strftime("%H:%M:%S")

    def command(self, name):
        with self.lock:
            s = self.state
            if name == "pause":
                s["paused"] = True
            elif name == "resume":
                s["paused"], s["force_sell"] = False, False
            elif name == "sell":
                s["paused"] = True
                # يشمل شراءً معلقاً لم يتأكد بعد. يعاد المحاولة كل دقيقة حتى يتم
                s["force_sell"] = s["qty"] > 0 or bool(s["pending"])
                self.persist()
                if s["qty"] > 0:
                    self.price = self.client.price(self.cfg["symbol"])
                    self.trade("sell", self.price, "بيع يدوي")
            else:
                raise ValueError("أمر غير معروف")
            self.persist()

    def status(self):
        with self.lock:
            s, cfg = self.state, self.cfg
            price = self.price or s["last_close"]
            eq = engine.equity(s, price)
            weights = engine.effective_weights(s, cfg, getattr(self, "closed_total", None),
                                               getattr(self, "book", None))
            experts = [{"name": n, "vote": s["last_votes"].get(n), "weight": weights[n]}
                       for n in agents.VOTERS]
            return {
                "symbol": cfg["symbol"], "price": price, "equity": eq, "pnl": eq - s["budget"],
                "qty": s["qty"], "entry": s["entry"], "cost": s["cost"], "cash": s["cash"],
                "score": s["last_score"],
                "threshold": s["threshold"], "note": s["note"], "paused": s["paused"],
                "alerts": [x for x in (s["stopped"], s["halted"], s["warn"], self.error) if x],
                "fees": s["fees"], "dust_value": s["dust_value"],
                "stop": s["stop"]["trigger"] if s["stop"] and s["stop"].get("seen") else None,
                "closed": s["closed"], "need": cfg["min_closed_trades"], "days": len(s["days"]),
                "exit_fill_rule": s.get("exit_fill_rule", "level"),
                "exit_fill_rule_at": s.get("exit_fill_rule_at"),
                "bars": self.bars, "window": engine.WINDOW,
                "updated": self.updated, "experts": experts, "risk": agents.RISK_NAME,
                "trades": s["trades"][-20:][::-1],
            }


class Portfolio:
    def __init__(self, cfg, client=None, state_dir=HERE, checking=False):
        client = client or make_client(cfg)
        shares, change = allocate(cfg, client, state_dir)
        if cfg["mode"] == "live":
            live_gates(cfg, state_dir, list(shares), checking)
        apply_allocation(cfg, state_dir, shares, change)
        self.cfg, self.state_dir = cfg, state_dir
        self.dropped = [s for s in cfg["symbols"] if s not in shares]
        self.bots = [Bot({**cfg, "symbol": s, "budget_usdt": share}, client, state_dir,
                         fund=self.fund, mark_entry=self.mark_entry) for s, share in shares.items()]
        self.book_path = state_dir / f"book_learn_{cfg['mode']}.json"
        self.book = self.load_book()
        self.closed_total = 0
        self.equity_path = state_dir / f"equity_{cfg['mode']}.json"
        self.equity_state = self.load_equity()
        if self.dropped:
            text = "الميزانية لا تكفي كل العملات. متوقف تشغيل: " + "، ".join(self.dropped)
            print("تنبيه:", text, flush=True)
            notify.send(cfg, "⚠️ " + text)

    def load_book(self):
        """أوزان الكتاب المشتركة من القرص، أو كتاب جديد محايد."""
        try:
            data = read_json(self.book_path, {})
            book = engine.new_book()
            book.update({k: v for k, v in (data or {}).items() if k in ("weights", "updates")})
            for name in agents.VOTERS:
                book["weights"].setdefault(name, 1.0)
            return book
        except Exception:
            return engine.new_book()

    def save_book(self):
        try:
            save(self.book_path, self.book)
        except Exception as e:
            print("تعذر حفظ أوزان الكتاب:", e, flush=True)

    def fund(self):
        """المحفظة المشتركة: قيمتها، نقدها الحر، وعدد المراكز المفتوحة."""
        equity = free = deployed = 0.0
        opened = 0
        for bot in self.bots:
            s = bot.state
            price = bot.price or s.get("last_close") or 0.0
            equity += engine.equity(s, price)
            free += s["cash"]
            deployed += s["qty"] * price
            opened += 1 if s["qty"] > 0 else 0
        st = getattr(self, "equity_state", {}) or {}
        return {"equity": equity, "free_cash": free, "open": max(opened, self.book_open()),
                "deployed": deployed,
                "halted": bool(st.get("halt")), "entries_done": int(st.get("entries_done") or 0)}

    def book_open(self):
        """عدد المراكز المفتوحة من ملفات الحالة على القرص، لا من ذاكرة هذه النسخة وحدها.

        الحد الأقصى للمراكز يجب أن يكون فاصلاً حقيقياً: لو عملت نسختان على نفس المجلد
        (إعادة تشغيل متداخلة مع نشر جديد مثلاً) فكل نسخة ترى مراكزها في الذاكرة فقط،
        والعدد من القرص هو الحقيقة المشتركة التي يقرأها الطرفان قبل أي شراء.
        """
        count = 0
        for path in self.state_dir.glob(f"state_{self.cfg['mode']}_*.json"):
            s = read_json(path, {})
            if float(s.get("qty") or 0) > 0 or s.get("pending"):
                count += 1
        return count

    def refresh_prices(self):
        """أسعار العرض من نفس مصدر تقييم المحفظة، في طلب واحد لكل الأسواق.

        المسح الكامل يمر على ١٠٠ سوق ويستغرق دقائق، فكان سعر البلاطة يتجمد بين دورات
        المسح بينما تتحرك قيمة المحفظة. هنا يتحدث السعر كل عشر ثوانٍ دون أي طلب لكل عملة.
        """
        client = self.bots[0].client if self.bots else None
        fetch = getattr(client, "prices", None)
        if not fetch:
            return
        table = fetch()
        stamp = time.strftime("%H:%M:%S")
        for bot in self.bots:
            price = table.get(bot.cfg["symbol"])
            if price:
                with bot.lock:
                    bot.price, bot.updated = price, stamp

    def run_prices(self):
        while True:
            try:
                self.refresh_prices()
            except Exception as e:
                print("تعذر تحديث أسعار العرض:", e, flush=True)
            time.sleep(PRICE_REFRESH)

    def mark_entry(self):
        """عدّاد الدخول: أول دخولين بحجم صغير لإثبات الأنابيب ثم الحجم الكامل."""
        st = self.equity_state
        st["entries_done"] = int(st.get("entries_done") or 0) + 1
        save(self.equity_path, st)

    def halt_record(self):
        return self.equity_state.get("halt") or None

    def check_halt(self):
        """الوقف التلقائي: عند بلوغ قيمة المحفظة وقف الجولة يتوقف الشراء فوراً ويُقفل حتى أمر صريح."""
        if self.equity_state.get("halt"):
            return True
        stop = self.equity_state.get("stop_equity")
        if not stop:
            return False
        plan = self.fund()
        if plan["equity"] <= float(stop) + 1e-9:
            self.trip_halt(plan, "بلغت المحفظة وقف الجولة")
            return True
        return False

    def trip_halt(self, plan, why):
        stop = float(self.equity_state.get("stop_equity") or 0)
        test = bool(self.cfg.get("halt_test"))
        halt = {
            "at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            "equity": round(plan["equity"], 2), "open": plan["open"],
            "stop_equity": stop, "why": why, "test": test,
        }
        if test:
            halt["note"] = "test - forced stop %g" % stop
        self.equity_state["halt"] = halt
        self.equity_state.setdefault("pauses", []).append({**halt, "kind": "trip"})
        self.equity_state["pauses"] = self.equity_state["pauses"][-200:]
        save(self.equity_path, self.equity_state)
        for bot in self.bots:                     # إيقاف الشراء فقط، ولا إغلاق لأي مركز
            with bot.lock:
                bot.state["paused"] = True
                bot.state["note"] = "توقف تلقائي: بلغت المحفظة وقف الجولة"
                bot.persist()
        text = (f"🚨 توقف تلقائي: قيمة المحفظة {plan['equity']:.2f} عند أو تحت وقف الجولة {stop:.2f}. "
                f"أُوقف الشراء، والمراكز المفتوحة {plan['open']} تعمل بقواعدها.")
        print(text, flush=True)
        try:
            notify.once(self.cfg, self.state_dir / NOTICES, "halted", text,
                        time.strftime("%Y-%m-%d", time.gmtime()))
        except Exception as e:
            print("تعذر إرسال تنبيه التوقف:", e, flush=True)

    def load_equity(self):
        """حالة الهدف والوقف: رأس مال البداية، الهدف، الوقف، ولقطة يومية لقيمة المحفظة."""
        cfg, now = self.cfg, time.strftime("%Y-%m-%d", time.gmtime())
        st = read_json(self.equity_path, {})
        equity = self.fund()["equity"]
        if not st.get("start_equity"):
            pct = float(cfg.get("profit_target_pct") or 3.0)
            st = {"start_equity": round(equity, 2), "start_date": now,
                  "target_equity": round(equity * (1 + pct / 100), 2),
                  "stop_equity": round(equity * (1 - pct / 100), 2),
                  "deadline": cfg.get("profit_deadline") or "", "snapshots": []}
        for key, name in (("profit_start_equity", "start_equity"), ("profit_target_equity", "target_equity"),
                          ("stop_equity", "stop_equity")):
            if cfg.get(key):
                st[name] = float(cfg[key])
        if cfg.get("profit_deadline"):
            st["deadline"] = cfg["profit_deadline"]
        st.setdefault("snapshots", [])
        st.setdefault("pauses", [])
        st.setdefault("entries_done", 0)
        halt = st.get("halt")
        if halt and "test" not in halt:      # قفل قديم بلا وسم: اختبار إن اختلف وقفه عن الوقف الحالي
            halt["test"] = float(halt.get("stop_equity") or 0) != float(st.get("stop_equity") or 0)
            if halt["test"]:
                halt["note"] = "test - forced stop %g" % float(halt.get("stop_equity") or 0)
            st["pauses"].append({**halt, "kind": "trip"})
        save(self.equity_path, st)
        return st

    def snapshot(self):
        """لقطة واحدة لكل يوم بتوقيت UTC، محدثة خلال اليوم، حتى يقاس الهدف والوقف من التطبيق."""
        today = time.strftime("%Y-%m-%d", time.gmtime())
        self.check_halt()
        plan = self.fund()
        snaps = self.equity_state["snapshots"]
        row = {"date": today, "equity": round(plan["equity"], 2),
               "open": plan["open"], "free_cash": round(plan["free_cash"], 2),
               "halted": bool(self.equity_state.get("halt"))}
        if snaps and snaps[-1]["date"] == today:
            snaps[-1] = row
        else:
            snaps.append(row)
        self.equity_state["snapshots"] = snaps[-400:]
        save(self.equity_path, self.equity_state)

    def cycle(self):
        try:
            self.check_halt()         # قبل الدورة حتى لا يُفتح شراء بعد بلوغ الوقف
        except Exception as e:
            print("تعذر فحص الوقف التلقائي:", e, flush=True)
        for bot in self.bots:         # المرحلة 1: سعر ووقف كل مركز مفتوح قبل أي مسح
            try:
                bot.guard()
            except Exception as e:
                bot.error = str(e)
                bot.failures += 1
                print(bot.cfg["symbol"], "خطأ (فحص الوقف):", e, flush=True)
        self.closed_total = sum(x.state.get("closed", 0) for x in self.bots)
        for bot in self.bots:         # المرحلة 2: مسح السوق للدخول، خطأ في عملة لا يوقف البقية
            try:
                bot.closed_total = self.closed_total; bot.book = self.book; bot.scan()
                bot.error, bot.failures = "", 0
            except Exception as e:
                bot.error = str(e)
                bot.failures += 1
                print(bot.cfg["symbol"], "خطأ:", e, flush=True)
            try:
                bot.alert_problems()
            except Exception as e:
                print(bot.cfg["symbol"], "تعذر التنبيه:", e, flush=True)
        try:
            self.check_halt()
        except Exception as e:
            print("تعذر فحص الوقف التلقائي:", e, flush=True)
        try:
            self.save_book()
        except Exception as e:
            print("تعذر حفظ أوزان الكتاب:", e, flush=True)
        try:
            self.snapshot()
        except Exception as e:
            print("تعذرت كتابة اللقطة اليومية:", e, flush=True)
        try:
            save(self.state_dir / HEARTBEAT, {"time": time.time(), "mode": self.cfg["mode"]})
        except OSError as e:
            print("تعذرت كتابة النبض:", e, flush=True)

    def notify_daily(self):
        """تنبيهات المحفظة: رسالة واحدة لكل نوع في اليوم، ونبضة واحدة بعد السادسة صباحاً UTC."""
        cfg, day = self.cfg, time.strftime("%Y-%m-%d", time.gmtime())
        path = self.state_dir / NOTICES

        def short(xs):
            return "، ".join(x.replace("USDT", "") for x in xs[:5]) + (
                f" و{len(xs) - 5} غيرها" if len(xs) > 5 else "")

        stopped = [b.cfg["symbol"] for b in self.bots if b.state.get("stopped")]
        if stopped:
            notify.once(cfg, path, "capital",
                        f"⚠️ V5: {len(stopped)} سوق متوقف لنقص رأس المال: {short(stopped)}", day)
        broken = [b.cfg["symbol"] for b in self.bots
                  if b.state.get("warn") or b.failures >= MAX_FAILS]
        if broken:
            notify.once(cfg, path, "exit_failure",
                        f"🚨 V5: مشكلة في إغلاق مركز أو خطأ متكرر في {len(broken)} سوق: {short(broken)}", day)
        halt = self.equity_state.get("halt")
        if halt:
            notify.once(cfg, path, "halted",
                        f"🚨 V5: الشراء متوقف تلقائياً منذ {halt['at']} UTC عند قيمة {halt['equity']}", day)
        if time.gmtime().tm_hour >= 6:
            try:
                plan = self.fund()
                closed = sum(b.state.get("closed", 0) for b in self.bots)
                notify.once(cfg, path, "heartbeat",
                            f"V5 {day}: القيمة {plan['equity']:.2f}، مراكز {plan['open']}، مغلقة {closed}", day)
            except Exception as e:
                print("تعذر حساب النبضة:", e, flush=True)

    def run(self):
        while True:
            self.cycle()
            try:
                self.notify_daily()
            except Exception as e:
                print("تعذر تنبيه المحفظة:", e, flush=True)
            time.sleep(60)

    def command(self, name):
        errors = []
        for bot in self.bots:
            try:
                bot.command(name)
            except Exception as e:
                errors.append(f"{bot.cfg['symbol']}: {e}")
        if name == "resume" and self.equity_state.get("halt"):     # أمر صريح فقط يفتح القفل
            was = self.equity_state.get("halt") or {}
            self.equity_state["halt"] = None
            self.equity_state.setdefault("pauses", []).append({
                "kind": "resume", "at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
                "test": bool(was.get("test")), "note": "resume after " + str(was.get("at"))})
            self.equity_state["pauses"] = self.equity_state["pauses"][-200:]
            save(self.equity_path, self.equity_state)
        if errors:
            raise RuntimeError(" | ".join(errors))

    def opinions(self):
        """رأي المحرك في كل سوق، مقروءاً من الحالة التي يحفظها أصلاً بلا أي حساب جديد.

        للأنظمة الأخرى (مثل V17) التي تريد رأي هذا النظام كمستشار خارجي.
        لا أوامر ولا تحكم: قراءة فقط.
        """
        rows = []
        for bot in self.bots:
            with bot.lock:
                s = bot.state
                score, candle = s.get("last_score"), s.get("last_candle")
                if score is None or not candle:
                    continue                      # لم يصوّت بعد على هذا السوق
                limit = float(s.get("threshold") or 0.25)
                signal = "BUY" if score >= limit else "SELL" if score <= -limit else "HOLD"
                why = f"تصويت {score:.2f} مقابل عتبة {limit:.2f}"
                if s["qty"] > 0:
                    why += " · مركز مفتوح"
                rows.append({
                    "symbol": symbol_pair(bot.cfg["symbol"]),
                    "signal": signal,
                    "observed_at": datetime.fromtimestamp(int(candle) / 1000, timezone.utc).isoformat(),
                    "rationale": why,
                    "source_version": SOURCE_VERSION,
                })
        rows.sort(key=lambda r: r["symbol"])
        return {"source_version": SOURCE_VERSION,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "count": len(rows), "opinions": rows}

    def status(self):
        markets = [b.status() for b in self.bots]
        notice = "متوقف لعدم كفاية الميزانية: " + "، ".join(self.dropped) if self.dropped else ""
        plan = self.fund()
        st = self.equity_state
        halt = st.get("halt")
        if halt:
            text = (f"توقف تلقائي منذ {halt['at']} UTC عند قيمة {halt['equity']:.2f} "
                    f"و{halt['open']} مراكز مفتوحة. الشراء متوقف حتى أمر صريح بالاستئناف")
            notice = (notice + " | " + text) if notice else text
        equity = sum(m["equity"] for m in markets)
        return {"mode": self.cfg["mode"], "markets": markets, "notice": notice,
                "halt": halt, "paused_at": halt["at"] if halt else None,
                "phone_alerts": notify.enabled(self.cfg),
                "equity": equity,
                "pnl": round(equity - st["start_equity"], 4) if st.get("start_equity") else round(sum(m["pnl"] for m in markets), 4),
                "start_equity": st.get("start_equity"), "start_date": st.get("start_date"),
                "target_equity": st.get("target_equity"), "stop_equity": st.get("stop_equity"),
                "deadline": st.get("deadline"), "open_positions": plan["open"],
                "max_open_positions": self.cfg["max_open_positions"],
                "free_cash": round(plan["free_cash"], 2),
                "deployed": round(plan["deployed"], 2),
                "max_deployment_pct": self.cfg["max_deployment_pct"],
                "take_profit_pct": self.cfg["take_profit_pct"],
                "stop_loss_pct": self.cfg["stop_loss_pct"],
                "trade_fraction": self.cfg["trade_fraction"],
                "max_trade_fraction": self.cfg["max_trade_fraction"],
                "step_entries": int(self.cfg.get("step_entries") or 0),
                "step_size_usd": float(self.cfg.get("step_size_usd") or 0),
                "entries_done": int(st.get("entries_done") or 0),
                "pauses": st.get("pauses", [])[-10:],
                "progress_pct": round((equity / st["start_equity"] - 1) * 100, 3) if st.get("start_equity") else 0.0,
                "snapshots": st.get("snapshots", [])[-14:]}


def config_identity(portfolio):
    """بصمة القواعد الفعلية ووقت آخر تعديل — تُعرض في /api/status فقط، بلا لمس المحرك."""
    path = HERE / "config.json"
    cfg = portfolio.cfg
    values = {key: cfg.get(key) for key in ("max_trade_fraction", "max_open_positions", "max_deployment_pct",
                                            "take_profit_pct", "stop_loss_pct")}
    rules = sorted({str(b.state.get("exit_fill_rule") or "level") for b in portfolio.bots})
    values["execution_rule"] = "+".join(rules) or "level"
    blob = json.dumps(values, sort_keys=True, ensure_ascii=False).encode()
    try:
        updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    except OSError:
        updated = None
    return {"version": SOURCE_VERSION, "config_fingerprint": hashlib.sha256(blob).hexdigest(),
            "config_updated_at": updated}


def opinions_token(cfg):
    """رمز تغذية الآراء: من متغير البيئة أولاً حتى لا يُكتب في ملف الحالة أو النسخ الاحتياطي."""
    return os.environ.get("OPINIONS_TOKEN") or str(cfg.get("opinions_token") or "")


def symbol_pair(symbol):
    return symbol[:-4] + "/USDT" if symbol.endswith("USDT") else symbol


class Auth:
    """جلسات موقعة بمفتاح ثابت على القرص، تبقى صالحة بعد إعادة التشغيل أو النشر."""
    TRIES, LOCK, LIFE = 5, 15 * 60, 30 * 86400

    def __init__(self, stored, clock=time.time, key_file=None):
        env = os.environ.get("DASH_PASSWORD", "")
        self.stored, self.clock = (hash_password(env) if env else stored), clock
        self.material = env or str(stored)      # مادة ثابتة عبر إعادة التشغيل لتوقيع الجلسات
        self.fails, self.mutex = {}, threading.Lock()
        self.key = self.load_key(Path(key_file) if key_file else HERE / "session_secret")

    @staticmethod
    def load_key(path):
        """مفتاح التوقيع: يُقرأ من الملف إن وُجد، ويُنشأ مرة واحدة عليه."""
        try:
            key = path.read_bytes().strip()
            if len(key) >= 32:
                return key
        except OSError:
            pass
        key = secrets.token_bytes(32)
        try:
            path.write_bytes(key)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return key

    def sign(self, expiry):
        """التوقيع مرتبط ببصمة كلمة المرور: تغييرها يبطل كل الجلسات القديمة."""
        material = hashlib.sha256(self.material.encode()).hexdigest()
        return hmac.new(self.key, f"{expiry}|{material}".encode(), hashlib.sha256).hexdigest()

    def login(self, ip, password):
        """يعيد (رمز الجلسة، None) أو (None، رمز الخطأ)."""
        with self.mutex:
            count, until = self.fails.get(ip, (0, 0))
            if self.clock() < until:
                return None, 429
            if not check_password(password, self.stored):
                count += 1
                locked = count >= self.TRIES
                self.fails[ip] = (0 if locked else count, self.clock() + self.LOCK if locked else 0)
                return None, 429 if locked else 401
            self.fails.pop(ip, None)
            expiry = int(self.clock() + self.LIFE)
            return f"{expiry}.{self.sign(expiry)}", None

    def valid(self, token):
        try:
            expiry, signature = str(token).split(".", 1)
            expiry = int(expiry)
        except (ValueError, AttributeError):
            return False
        if self.clock() >= expiry:
            return False
        return hmac.compare_digest(signature, self.sign(expiry))


def make_handler(portfolio, auth):
    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def send(self, code, body, kind="application/json", cookie=""):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            if cookie:
                self.send_header("Set-Cookie", f"cb_session={cookie}; Max-Age={Auth.LIFE}; Path=/; "
                                               "HttpOnly; Secure; SameSite=Lax")
            self.end_headers()
            self.wfile.write(data)

        def token(self):
            """الرمز من الترويسة أولاً، ثم من الكوكي طويلة العمر."""
            found = self.headers.get("X-Token", "")
            if auth.valid(found):
                return found
            for part in self.headers.get("Cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == "cb_session":
                    return value
            return found

        def allowed(self):
            if auth.valid(self.token()):
                return True
            self.send(401, {"error": "سجل الدخول من جديد"})
            return False

        def send_opinions(self):
            """تغذية الآراء: قراءة فقط، برمز خاص، لا تحكم ولا أوامر."""
            want = opinions_token(portfolio.cfg)
            if not want:
                return self.send(503, {"error": "تغذية الآراء غير مهيأة"})
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            got = self.headers.get("X-Feed-Token") or params.get("token", "")
            if not hmac.compare_digest(str(got), want):
                return self.send(401, {"error": "رمز غير صحيح"})
            self.send(200, portfolio.opinions())

        def do_GET(self):
            if self.path == "/":
                self.send(200, (HERE / "index.html").read_bytes(), "text/html")
            elif self.path == "/api/status":
                if self.allowed():
                    data = portfolio.status()
                    data.update(config_identity(portfolio))
                    self.send(200, data)
            elif self.path.split("?", 1)[0] == "/api/opinions":
                self.send_opinions()
            else:
                self.send(404, {"error": "غير موجود"})

        def do_POST(self):
            if self.path == "/api/login":
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 1024:
                        raise ValueError
                    password = str(json.loads(self.rfile.read(size))["password"])
                except (ValueError, KeyError, TypeError):
                    return self.send(400, {"error": "طلب غير صالح"})
                token, code = auth.login(self.client_address[0], password)
                if token:
                    return self.send(200, {"token": token}, cookie=token)
                message = "محاولات كثيرة. انتظر 15 دقيقة" if code == 429 else "كلمة المرور خاطئة"
                return self.send(code, {"error": message})
            if not self.allowed():
                return
            try:
                portfolio.command(self.path.rsplit("/", 1)[-1])
                self.send(200, portfolio.status())
            except Exception as e:
                self.send(400, {"error": str(e)})

        def log_message(self, *a):
            pass

    return Handler


def make_server(cfg, portfolio):
    server = ThreadingHTTPServer((cfg["host"], cfg["port"]),
                                 make_handler(portfolio, Auth(cfg["password_hash"])))
    if cfg["tls_cert"]:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cfg["tls_cert"], cfg["tls_key"])
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


def main():
    cfg = load_config()
    portfolio = Portfolio(cfg)
    server = make_server(cfg, portfolio)
    threading.Thread(target=portfolio.run, daemon=True).start()
    threading.Thread(target=portfolio.run_prices, daemon=True).start()
    scheme = "https" if cfg["tls_cert"] else "http"
    print(f"Claude يعمل ({cfg['mode']}). افتح: {scheme}://{cfg['host']}:{cfg['port']}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()


"""اختبارات دون إنترنت ودون مفاتيح: python -m unittest discover tests"""
import json
import math
import random
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agents
import app
import check_exchange
import engine
import notify
import validation
import watchdog
from bybit import Bybit, BybitError, round_down

RULES = {"min_amt": 5.0, "min_qty": 0.000001, "step": "0.000001", "tick": "0.01", "base": "BTC"}


def candles(n=700, seed=1):
    rnd, p = random.Random(seed), 60000.0
    c = {k: [] for k in ("time", "open", "high", "low", "close", "volume")}
    for i in range(n):
        o = p
        p *= 1 + rnd.gauss(0, .006) + .002 * math.sin(i / 40)
        for k, v in zip(c, (i * 3_600_000, o, max(o, p) * 1.002, min(o, p) * .998, p, rnd.uniform(10, 100))):
            c[k].append(v)
    return c


class FakeExchange:
    def __init__(self):
        self.px, self.orders, self.sent = 60000.0, {}, []
        self.visible, self.reject_stop = True, False

    def price(self, symbol): return self.px
    def rules(self, symbol): return RULES
    def candles(self, *a): return candles()
    def sellable(self, symbol, qty): return round_down(qty, RULES["step"])

    def send_market(self, symbol, side, qty, link):
        q = float(qty)
        self.sent.append(side)
        if side == "Buy":
            o = {"cumExecQty": q / self.px, "cumExecValue": q, "cumExecFee": q / self.px * .001}
        else:
            o = {"cumExecQty": q, "cumExecValue": q * self.px, "cumExecFee": q * self.px * .001}
        self.orders[link] = {**o, "orderStatus": "Filled"}

    def send_stop(self, symbol, qty, trigger, link):
        if self.reject_stop:
            raise BybitError("rejected", 170131)
        self.orders[link] = {"orderStatus": "Untriggered", "q": float(qty), "trigger": float(trigger)}

    def trigger_stop(self, link):
        o = self.orders[link]
        o.update(orderStatus="Filled", cumExecQty=o["q"], cumExecValue=o["q"] * o["trigger"], cumExecFee=0)

    def cancel(self, symbol, link, kind="Order"):
        if link not in self.orders:
            raise BybitError("not found", 170213)
        if self.orders[link]["orderStatus"] != "Untriggered":
            raise BybitError("too late", 170999)
        self.orders[link]["orderStatus"] = "Cancelled"

    def order(self, symbol, link, kind=None):
        return self.orders.get(link) if self.visible else None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = {**app.DEFAULTS, "symbol": "BTCUSDT"}

    def tearDown(self):
        self.tmp.cleanup()

    def bot(self, **over):
        return app.Bot({**self.cfg, **over}, FakeExchange(), self.dir)


class Sizing(Base):
    def test_small_budget_can_trade(self):
        b = self.bot(budget_usdt=15)
        b.trade("buy", 60000, "t")
        self.assertGreater(b.state["qty"], 0)
        spent = 15 - b.state["cash"]
        self.assertTrue(5 < spent <= 7.5)
        # يظل قابلاً للبيع عند وقف الخسارة
        self.assertGreater(b.state["qty"] * b.state["entry"] * .97, 5)

    def test_too_small_budget_explains(self):
        b = self.bot(budget_usdt=8)
        b.trade("buy", 60000, "t")
        self.assertEqual(b.state["qty"], 0)
        self.assertIn("الميزانية صغيرة", b.state["note"])

    def test_rounding(self):
        self.assertEqual(round_down(0.0001239, "0.000001"), "0.000123")
        self.assertEqual(round_down(58200.129, "0.01"), "58200.12")


class Orders(Base):
    def live(self):
        b = self.bot(mode="testnet")
        b.trade("buy", 60000, "t")
        return b

    def test_stop_placed_then_cancelled_before_sell(self):
        b = self.live()
        stop = b.state["stop"]["id"]
        self.assertEqual(b.client.orders[stop]["orderStatus"], "Untriggered")
        b.trade("sell", 60000, "t")
        self.assertEqual(b.client.orders[stop]["orderStatus"], "Cancelled")
        self.assertEqual((b.state["qty"], b.state["stop"], b.state["closed"]), (0, None, 1))

    def test_exchange_stop_fill_is_not_sold_twice(self):
        b = self.live()
        b.client.trigger_stop(b.state["stop"]["id"])
        b.trade("sell", 58000, "t")
        self.assertEqual(b.state["qty"], 0)
        self.assertEqual(b.client.sent, ["Buy"])

    def test_rejected_stop_is_reported_and_retried(self):
        b = self.bot(mode="testnet")
        b.client.reject_stop = True
        b.trade("buy", 60000, "t")
        self.assertIsNone(b.state["stop"])
        self.assertTrue(b.state["warn"])
        b.client.reject_stop = False
        b.protect()
        self.assertIsNone(b.state["stop"])          # لا إعادة قبل 5 دقائق
        b.state["stop_retry_at"] -= 301
        b.protect()
        self.assertIsNotNone(b.state["stop"])

    def test_unconfirmed_order_not_repeated(self):
        b = self.bot(mode="testnet")
        b.client.visible = False
        b.trade("buy", 60000, "t")
        b.trade("buy", 60000, "t")
        self.assertEqual(b.client.sent, ["Buy"])
        b.state["pending"]["sent"] -= 500
        b.reconcile()
        self.assertTrue(b.state["halted"])
        b.client.visible = True
        b.reconcile()
        self.assertGreater(b.state["qty"], 0)

    def test_exchange_check_script_flow(self):
        client = FakeExchange()
        check_exchange.run({**self.cfg, "mode": "testnet"}, "BTCUSDT", client, self.dir / "chk")
        self.assertEqual(client.sent, ["Buy", "Sell"])

    def test_signature(self):
        seen = {}
        def fake(url, data=None, headers=None):
            seen.update(headers)
            return b'{"retCode":0,"result":{}}'
        with mock.patch("bybit.http", fake), mock.patch("time.time", lambda: 1.0):
            Bybit({**self.cfg, "api_key": "k", "api_secret": "s"}).call("/x", {"a": 1}, signed=True)
        import hashlib, hmac
        self.assertEqual(seen["X-BAPI-SIGN"], hmac.new(b"s", b"1000k5000a=1", hashlib.sha256).hexdigest())


class Failures(Base):
    def live(self):
        b = self.bot(mode="testnet")
        b.price = 60000
        return b

    @staticmethod
    def lost(*a):
        raise OSError("network")

    def test_lost_market_order_recovers(self):
        b = self.live()
        b.trade("buy", 60000, "t")
        send, b.client.send_market = b.client.send_market, self.lost
        with self.assertRaises(OSError):
            b.trade("sell", 60000, "t")
        b.client.send_market = send
        b.reconcile()
        self.assertTrue(b.state["pending"])
        b.state["pending"]["sent"] -= 700
        b.reconcile()
        b.protect()
        self.assertIsNone(b.state["pending"])
        self.assertTrue(b.state["stop"]["seen"])

    def test_lost_stop_is_replaced(self):
        b = self.live()
        send, b.client.send_stop = b.client.send_stop, self.lost
        with self.assertRaises(OSError):
            b.trade("buy", 60000, "t")
        self.assertIsNone(b.status()["stop"])
        b.client.send_stop = send
        b.state["stop"]["sent"] -= 700
        b.protect()
        self.assertTrue(b.state["stop"]["seen"])

    def test_timeout_code_keeps_pending(self):
        b = self.live()
        send = b.client.send_market
        def accepted_then_timeout(*a):
            send(*a)
            raise BybitError("timeout", 170007)
        b.client.send_market = accepted_then_timeout
        with self.assertRaises(BybitError):
            b.trade("buy", 60000, "t")
        b.reconcile()
        self.assertGreater(b.state["qty"], 0)

    def test_rejected_sell_restores_stop(self):
        b = self.live()
        b.trade("buy", 60000, "t")
        def reject(*a):
            raise BybitError("no", 170131)
        b.client.send_market = reject
        b.state["force_sell"] = True
        with self.assertRaises(BybitError):
            b.trade("sell", 60000, "t")
        self.assertTrue(b.state["stop"]["seen"])

    def test_too_small_keeps_stop(self):
        b = self.live()
        b.trade("buy", 60000, "t")
        stop = b.state["stop"]["id"]
        b.client.sellable = lambda *a: "0"
        b.trade("sell", 60000, "t")
        self.assertEqual(b.client.orders[stop]["orderStatus"], "Untriggered")
        self.assertFalse(b.state["halted"])

    def test_candle_failure_does_not_block_stop_loss(self):
        b = self.live()
        b.trade("buy", 60000, "t")
        b.client.px = 50000
        b.client.candles = self.lost
        with self.assertRaises(OSError):
            b.step()
        self.assertEqual(b.state["qty"], 0)

    def test_sell_all_during_pending_buy(self):
        b = self.live()
        b.client.visible = False
        b.trade("buy", 60000, "t")
        b.command("sell")
        b.client.visible = True
        with mock.patch("app.market_extra", lambda *a: {}):
            b.step()
        self.assertEqual(b.state["qty"], 0)

    def test_fee_detail(self):
        b = self.live()
        b.fill({"cumExecQty": "1", "cumExecValue": "100", "cumFeeDetail": {"BTC": "0.001"}}, "buy", "t")
        self.assertAlmostEqual(b.state["qty"], .999)

    def test_cannot_abandon_live_position(self):
        app.save(self.dir / "state_live_BTCUSDT.json", {"qty": 1})
        p = self.dir / "config.json"
        p.write_text('{"password":"x"}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            app.load_config(p)


class Learning(Base):
    def test_weights_frozen_until_enough_trades(self):
        s = engine.new_state(self.cfg)
        s["weights"]["الاختراق"] = 2.0
        self.assertEqual(engine.effective_weights(s, self.cfg)["الاختراق"], 1.0)
        self.assertEqual(engine.effective_weights(s, self.cfg)["الأخبار"], 0.3)
        s["closed"] = 30
        self.assertEqual(engine.effective_weights(s, self.cfg)["الاختراق"], 2.0)

    def test_book_learning_moves_shared_weights(self):
        book = engine.new_book()
        self.assertEqual(set(book["weights"]), set(agents.VOTERS))
        self.assertEqual(book["updates"], 0)
        engine.learn_book(book, {"الاختراق": 1.0, "الأخبار": -1.0}, 0.01, 0.02, 3.0)
        self.assertEqual(book["updates"], 1)
        self.assertGreater(book["weights"]["الاختراق"], 1.0)
        self.assertLess(book["weights"]["الأخبار"], 1.0)

    def test_book_layer_asleep_below_gate(self):
        s = engine.new_state(self.cfg)
        book = engine.new_book()
        book["weights"]["الاختراق"], book["updates"] = 1.5, 5
        cfg = {**self.cfg, "book_min_closed_trades": 60}
        self.assertEqual(engine.effective_weights(s, cfg, 59, book)["الاختراق"], 1.0)
        self.assertEqual(engine.effective_weights(s, cfg, 60, None)["الاختراق"], 1.0)

    def test_book_layer_shrinks_when_it_starts(self):
        s = engine.new_state(self.cfg)
        book = engine.new_book()
        book["weights"]["الاختراق"], book["updates"] = 2.0, 5
        cfg = {**self.cfg, "book_min_closed_trades": 60, "book_shrink_k": 40}
        w = engine.effective_weights(s, cfg, 60, book)["الاختراق"]
        self.assertAlmostEqual(w, 1.6, places=6)          # 1 + (2-1) * 60/(60+40)
        self.assertGreater(engine.effective_weights(s, cfg, 240, book)["الاختراق"], w)

    def test_market_layer_beats_book_layer(self):
        s = engine.new_state(self.cfg)
        s["closed"], s["weights"]["الاختراق"] = 30, 2.0
        book = engine.new_book()
        book["weights"]["الاختراق"], book["updates"] = 0.8, 9
        cfg = {**self.cfg, "book_min_closed_trades": 60}
        self.assertEqual(engine.effective_weights(s, cfg, 100, book)["الاختراق"], 2.0)

    def test_tune_needs_trades(self):
        self.assertEqual(engine.tune(candles(), {**self.cfg, "min_closed_trades": 10_000}, .33), .33)

    def test_news_abstains_on_thin_sample(self):
        self.assertIsNone(agents.news({}, {"headlines": ["Bitcoin rally"]}))
        self.assertGreater(agents.news({}, {"headlines": ["rally surge adoption"]}), 0)


class Security(Base):
    def write(self, data):
        p = self.dir / "config.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_plain_password_removed(self):
        p = self.write({"password": "my secret", "symbol": "ETHUSDT"})
        cfg = app.load_config(p)
        self.assertNotIn("my secret", p.read_text(encoding="utf-8"))
        self.assertTrue(app.check_password("my secret", cfg["password_hash"]))
        self.assertEqual(cfg["symbols"], ["ETHUSDT"])

    def test_network_needs_tls(self):
        with self.assertRaises(SystemExit):
            app.load_config(self.write({"password": "x", "host": "0.0.0.0"}))

    def test_live_locked_until_all_gates(self):
        cfg = {**app.DEFAULTS, "mode": "live"}
        gate = lambda: app.live_gates(cfg, self.dir, ["BTCUSDT"])
        with self.assertRaises(SystemExit):
            gate()
        app.save(self.dir / "state_paper_BTCUSDT.json", {"days": [str(i) for i in range(30)]})
        ok = lambda: app.save(self.dir / app.CHECK_FILE, {"BTCUSDT": {"fingerprint": validation.fingerprint(cfg)}})
        ok()
        with self.assertRaises(SystemExit):       # لا يزال دون اختبار الأسواق
            gate()
        report = {"fingerprint": validation.fingerprint(cfg), "symbols": {"BTCUSDT": {"passed": True}}}
        app.save(self.dir / validation.FILE, report)
        gate()
        app.save(self.dir / app.CHECK_FILE, {"BTCUSDT": {"fingerprint": "old"}})
        with self.assertRaises(SystemExit):
            gate()
        ok()
        cfg["stop_loss_pct"] = 4                  # تغيير الإعدادات يلغي النتيجة
        with self.assertRaises(SystemExit):
            gate()

    def test_check_script_locked_without_validation(self):
        with self.assertRaises(SystemExit):
            app.live_gates({**app.DEFAULTS, "mode": "live"}, self.dir, ["BTCUSDT"], checking=True)

    def test_lockout(self):
        now = [0]
        auth = app.Auth(app.hash_password("good"), lambda: now[0])
        codes = [auth.login("a", "bad")[1] for _ in range(5)]
        self.assertEqual(codes, [401] * 4 + [429])
        self.assertEqual(auth.login("a", "good"), (None, 429))
        now[0] = 901
        self.assertTrue(auth.valid(auth.login("a", "good")[0]))


class Capital(Base):
    def cfg2(self, budget):
        return {**app.DEFAULTS, "symbols": ["BTCUSDT", "ETHUSDT"], "budget_usdt": budget}

    def test_small_budget_runs_one_symbol(self):
        p = app.Portfolio(self.cfg2(15), FakeExchange(), self.dir)
        self.assertEqual([b.cfg["symbol"] for b in p.bots], ["BTCUSDT"])
        self.assertEqual(p.bots[0].state["cash"], 15)
        self.assertEqual(p.dropped, ["ETHUSDT"])

    def test_consolidation_keeps_losses(self):
        for symbol, cash in (("BTCUSDT", 7.4), ("ETHUSDT", 6.0)):
            app.save(self.dir / f"state_paper_{symbol}.json", {"cash": cash, "budget": 7.5, "trades": []})
        p = app.Portfolio(self.cfg2(15), FakeExchange(), self.dir)
        self.assertAlmostEqual(p.bots[0].state["cash"], 13.4)
        again = app.Portfolio(self.cfg2(15), FakeExchange(), self.dir)
        self.assertAlmostEqual(again.bots[0].state["cash"], 13.4)
        self.assertAlmostEqual(again.status()["pnl"], -1.6)

    def test_stop_alert_sent_once_a_day(self):
        b = self.bot(budget_usdt=15)
        b.state["cash"] = 11.34
        with mock.patch("notify.send", return_value=True) as send:
            b.watch_capital(60000, "d1")
            b.watch_capital(60000, "d1")
            b.watch_capital(60000, "d2")
        self.assertEqual(send.call_count, 2)
        self.assertIn("متوقف", b.status()["alerts"][0])

    def test_failed_alert_is_retried(self):
        b = self.bot(budget_usdt=8)
        with mock.patch("notify.send", return_value=False) as send:
            b.watch_capital(60000, "d1")
            b.watch_capital(60000, "d1")
        self.assertEqual(send.call_count, 2)


class Limits(Base):
    def test_hold_cooldown_and_weekly_cap(self):
        window = engine.slice_candles(candles(), 0, engine.WINDOW)
        s = engine.new_state(self.cfg)
        with mock.patch("agents.consensus", return_value=-1):
            engine.paper_fill(s, "buy", 60000, self.cfg, "", "t")
            self.assertIsNone(engine.on_candle(s, window, {}, self.cfg))
            s["bar"] = 50
            self.assertEqual(engine.on_candle(s, window, {}, self.cfg), "sell")
        engine.paper_fill(s, "sell", 60000, self.cfg, "", "t")
        with mock.patch("agents.consensus", return_value=1), mock.patch("agents.risk_veto", return_value=None):
            self.assertIsNone(engine.on_candle(s, window, {}, self.cfg))
            s["bar"] += 30
            self.assertEqual(engine.on_candle(s, window, {}, self.cfg), "buy")
            s["buys"] = [s["bar"]] * 3
            self.assertIsNone(engine.on_candle(s, window, {}, self.cfg))


class Scenarios(Base):
    def test_regime_labels(self):
        self.assertEqual([validation.regime(x) for x in (20, 0, -20)], ["صاعد", "جانبي", "هابط"])

    def test_evaluate_reports_all_regimes(self):
        cfg = {**self.cfg, "budget_usdt": 1000}
        c = validation.synthetic([("صاعد", 1), ("جانبي", 1), ("هابط", 1)], seed=3)
        r = validation.evaluate(c, cfg, engine.RULES)
        self.assertEqual(set(r["regimes"]), {"صاعد", "جانبي", "هابط"})
        self.assertIsInstance(r["passed"], bool)

    def test_missing_regime_fails(self):
        c = validation.synthetic([("هابط", 3)], seed=1)
        r = validation.evaluate(c, {**self.cfg, "budget_usdt": 1000}, engine.RULES)
        self.assertFalse(r["passed"])


class Upgrade(Base):
    def test_old_default_is_upgraded(self):
        p = self.dir / "config.json"
        p.write_text('{"password":"x","min_closed_trades":20}', encoding="utf-8")
        self.assertEqual(app.load_config(p)["min_closed_trades"], 30)

    def test_learning_carries_into_unseen_period(self):
        c = candles(900)
        first = engine.backtest(c, self.cfg, .25, engine.WINDOW, 600)["learned"]
        r = engine.backtest(c, self.cfg, .25, 600, 900, learned=first)
        self.assertEqual(r["learned"][1], first[1] + r["trades"])


class Review(Base):
    def test_stop_params_and_filtered_lookup(self):
        calls = []
        client = Bybit(self.cfg)
        client.call = lambda path, params, **k: calls.append((path, params)) or {"list": []}
        client.send_stop("BTCUSDT", "1", "5", "x")
        self.assertEqual(calls[0][1]["triggerDirection"], 2)
        client.order("BTCUSDT", "x", "tpslOrder")
        self.assertEqual(calls[1][1]["orderFilter"], "tpslOrder")
        self.assertNotIn("orderFilter", calls[-1][1])

    def test_problem_alerts_hourly(self):
        b = self.bot()
        b.state["warn"] = "no stop"
        with mock.patch("notify.send", return_value=True) as send:
            for now in (10000, 10060, 13700):
                b.alert_problems(now)
            self.assertEqual(send.call_count, 2)
            b.state["warn"], b.state["halted"], b.failures = "", "unknown", 3
            b.alert_problems(13760)
            self.assertEqual(send.call_count, 4)

    def test_learning_scale(self):
        a, b = ({n: 1.0 for n in agents.VOTERS} for _ in range(2))
        engine.learn(a, {"الاختراق": 1}, .06, .01, 1)
        engine.learn(b, {"الاختراق": 1}, .06, .02, 3)
        self.assertGreater(b["الاختراق"], a["الاختراق"])

    def test_gap_skips_learning_and_advances_bar(self):
        c = candles()
        s = engine.new_state(self.cfg)
        engine.on_candle(s, engine.slice_candles(c, 0, 300), {}, self.cfg)
        before = dict(s["weights"])
        engine.on_candle(s, engine.slice_candles(c, 100, 400), {}, self.cfg)
        self.assertEqual((s["bar"], s["weights"]), (101, before))

    def test_dust_is_recorded_and_charged(self):
        s = engine.new_state(self.cfg)
        engine.apply_buy(s, 1.0, 100.0, "", "t")
        engine.apply_sell(s, .96, 96.0, "", "t")
        self.assertEqual(s["qty"], 0)
        self.assertAlmostEqual(s["dust"], .04)
        self.assertAlmostEqual(s["trades"][-1]["pnl"], -4.0)
        self.assertAlmostEqual(s["trades"][-1]["pnl"], s["cash"] - s["budget"])

    def test_regime_months_ignore_holdout(self):
        c = validation.synthetic([("هابط", 7), ("صاعد", 3)], seed=2)
        r = validation.evaluate(c, {**self.cfg, "budget_usdt": 1000}, engine.RULES)
        self.assertEqual(r["regimes"]["صاعد"]["months"], 0)

    def test_fingerprint_covers_order_code(self):
        read = []
        original = Path.read_bytes
        with mock.patch.object(Path, "read_bytes", lambda p: read.append(p.name) or original(p)):
            validation.fingerprint(self.cfg)
        self.assertTrue({"app.py", "bybit.py"} <= set(read))

    def test_broken_json_gives_message(self):
        (self.dir / validation.FILE).write_text("{bad", encoding="utf-8")
        self.assertIn("تالف", validation.problem(self.cfg, self.dir, ["BTCUSDT"]))
        with self.assertRaises(SystemExit):
            app.read_json(self.dir / validation.FILE, {})

    def test_watchdog(self):
        app.save(self.dir / app.HEARTBEAT, {"time": 1000})
        with mock.patch("notify.send", return_value=True) as send:
            for now in (1100, 2000, 2300):
                watchdog.check(self.dir, {}, now)
            self.assertEqual(send.call_count, 1)
            app.save(self.dir / app.HEARTBEAT, {"time": 2400})
            watchdog.check(self.dir, {}, 2410)
            self.assertEqual(send.call_count, 2)
            (self.dir / app.HEARTBEAT).write_text("{bad", encoding="utf-8")
            watchdog.check(self.dir, {}, 9000)
            self.assertEqual(send.call_count, 3)


class Version5(Base):
    def test_bad_settings_rejected(self):
        for bad in ({"learn_scale": 0}, {"learn_clip": -1}, {"learn_scale": "x"},
                    {"stop_trigger_direction": 3}):
            with self.assertRaises(SystemExit, msg=str(bad)):
                app.validate({**app.DEFAULTS, **bad}, self.dir)

    def test_old_learning_defaults_upgraded(self):
        p = self.dir / "config.json"
        p.write_text('{"password":"x","config_version":3,"learn_scale":0.01,"learn_clip":1.0}', encoding="utf-8")
        cfg = app.load_config(p)
        self.assertEqual((cfg["learn_scale"], cfg["learn_clip"]), (0.02, 3.0))

    def test_new_position_clears_old_notices(self):
        b = self.bot(mode="testnet")
        b.state["notices"] = {"warn": [9e12, "old"]}
        b.trade("buy", 60000, "t")
        self.assertEqual(b.state["notices"], {})

    def test_invisible_stop_with_accepted_cancel_is_replaced(self):
        b = self.bot(mode="testnet")
        b.trade("buy", 60000, "t")
        old = b.state["stop"]["id"]
        real = b.client.order
        b.client.order = lambda s, link, kind=None: None if link == old else real(s, link, kind)
        b.state["stop"]["sent"] -= 200
        b.protect()
        self.assertEqual(b.state["stop"]["id"], old)       # قبل المهلة الطويلة ننتظر
        b.client.orders[old]["orderStatus"] = "Untriggered"
        b.state["stop"]["sent"] -= 500
        b.protect()
        self.assertNotEqual(b.state["stop"]["id"], old)
        self.assertTrue(b.state["stop"]["seen"])

    def test_check_script_diagnoses_trigger_direction(self):
        client = FakeExchange()
        client.direction = 2
        send = client.send_stop
        def picky(*a):
            if client.direction:
                raise BybitError("param", 10001)
            client.reject_stop = False
            send(*a)
        client.send_stop = picky
        with self.assertRaises(SystemExit) as e:
            check_exchange.run({**self.cfg, "mode": "testnet"}, "BTCUSDT", client, self.dir / "chk")
        self.assertIn('"stop_trigger_direction": 0', str(e.exception))
        self.assertEqual(client.sent, ["Buy", "Sell"])


class Web(Base):
    def test_multi_symbol_and_api(self):
        cfg = {**app.DEFAULTS, "symbols": ["BTCUSDT", "ETHUSDT"], "port": 0,
               "password_hash": app.hash_password("pw")}
        with mock.patch("app.market_extra", lambda *a: {}):
            p = app.Portfolio(cfg, FakeExchange(), self.dir)
            p.cycle()
        self.assertEqual([m["equity"] for m in p.status()["markets"]], [500, 500])
        server = app.make_server(cfg, p)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/api/"
        try:
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(url + "status")
            with urllib.request.urlopen(url + "login", b'{"password":"pw"}') as r:
                token = json.load(r)["token"]
            req = urllib.request.Request(url + "pause", b"", {"X-Token": token})
            with urllib.request.urlopen(req) as r:
                self.assertTrue(all(m["paused"] for m in json.load(r)["markets"]))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

"""Epoch accounting for the 19 Dec 2026 restart: each live book starts at a 50 USD reference.

The balance, the edge gate and the daily realized loss cap count this epoch only. The trade log keeps every
historical trade so the learner still sees all of it, and nothing is archived away.

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import shutil
import tempfile
import time
import unittest
import datetime as dt

import engine as E


def ms_ago(**kw):
    return int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).timestamp() * 1000)


def trade(when_ms, pnl, coin="BTC-USDT", side="SELL", price=100.0, qty=0.01):
    return dict(time=E.iso(when_ms), coin=coin, side=side, price=price, qty=qty, fee=0.0, why="test", pnl=pnl)


def book(log=None, cash=50.0, epoch_started=None):
    st = dict(cash=cash, pos={}, pending={}, last={"BTC-USDT": 100.0}, log=list(log or []), halted=False,
              peak_equity=cash, started=E.iso(ms_ago(days=30)), done_t=ms_ago(hours=1), bench_start={},
              curve=[], start_cash=50.0, capital_events=[])
    if epoch_started:
        st["epoch"] = dict(started_at=epoch_started, reference=50.0, floor=E.EPOCH_FLOOR, daily_loss_cap=E.DAILY_LOSS_CAP)
    return st


class EpochAccounting(unittest.TestCase):
    def test_history_stays_in_the_log_but_only_the_epoch_counts(self):
        old = [trade(ms_ago(days=5), 0.4), trade(ms_ago(days=4), -0.3)]
        start = E.iso(ms_ago(hours=2))
        st = book(old + [trade(ms_ago(minutes=30), 0.2)], epoch_started=start)
        self.assertEqual(len(E.closed_trades(st)), 3)            # the learner sees everything
        self.assertEqual(len(E.epoch_closed_trades(st)), 1)      # the balance and the gate see the epoch only
        self.assertEqual(E.edge_stats(st)["n"], 1)

    def test_a_book_with_310_old_trades_starts_the_gate_at_zero(self):
        old = [trade(ms_ago(days=3 + (i % 5)), -0.01) for i in range(310)]
        st = book(old, epoch_started=E.iso(ms_ago(hours=1)))
        e = E.edge_stats(st)
        self.assertEqual(e["n"], 0)
        self.assertIsNone(e["expectancy"])
        rule = E.book_rule(st)
        self.assertEqual(rule["tier"], "under_25_capped")        # open for business, on the cautious tier
        self.assertAlmostEqual(rule["alloc"], 0.10)

    def test_the_balance_is_the_reference_and_moves_only_with_epoch_trades(self):
        start = E.iso(ms_ago(hours=1))
        st = book([trade(ms_ago(days=2), 5.0)], cash=E.EPOCH_REFERENCE, epoch_started=start)
        self.assertAlmostEqual(E.equity(st, st["last"]), 50.0, places=6)
        st["cash"] += 0.25                                        # one closed trade inside the epoch
        self.assertAlmostEqual(E.equity(st, st["last"]), 50.25, places=6)

    def test_daily_loss_cap_latches_at_3_33_and_unlatches_on_the_next_cairo_day(self):
        start = E.iso(ms_ago(hours=3))
        st = book([trade(ms_ago(minutes=40), -2.00), trade(ms_ago(minutes=20), -1.40)], epoch_started=start)
        self.assertAlmostEqual(E.daily_realized(st), -3.40, places=6)
        cap = E.apply_daily_loss_cap(st)
        self.assertTrue(cap["latched"])
        self.assertEqual(cap["cap"], 3.33)
        self.assertEqual(E.book_rule(st)["tier"], "stopped_daily_loss")
        self.assertEqual(E.book_rule(st)["alloc"], 0.0)
        # the same latch, one Cairo day later, is gone by itself
        later = int(time.time() * 1000) + 24 * 3600 * 1000
        cap = E.apply_daily_loss_cap(st, later)
        self.assertFalse(cap["latched"])
        self.assertEqual(E.book_rule(st, later)["tier"], "under_25_capped")

    def test_a_loss_under_the_cap_does_not_latch(self):
        st = book([trade(ms_ago(minutes=30), -3.00)], epoch_started=E.iso(ms_ago(hours=2)))
        self.assertFalse(E.apply_daily_loss_cap(st)["latched"])
        self.assertEqual(E.book_rule(st)["tier"], "under_25_capped")

    def test_the_floor_latches_at_42_50_and_holds(self):
        st = book(cash=42.40, epoch_started=E.iso(ms_ago(hours=2)))
        floor = E.apply_floor(st)
        self.assertTrue(floor["latched"])
        self.assertEqual(floor["floor"], 42.50)
        self.assertEqual(E.book_rule(st)["tier"], "stopped_floor")
        st["cash"] = 60.0                                          # a bounce back does not resume it
        self.assertTrue(E.apply_floor(st)["latched"])

    def test_epoch_restart_keeps_the_log_and_refuses_an_open_position(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            log = [trade(ms_ago(days=6), 0.5), trade(ms_ago(days=5), -0.4)]
            old = book(log, cash=18600.74)
            old["edge_halt"] = dict(latched=True, n_closed=136, expectancy=-0.000317)
            old["start_cash"] = 10000.0
            old["pos"] = {}
            E.save("state.json", old)
            E.save("state_g.json", dict(old, cash=18549.68, log=list(log)))
            done = E.apply_epoch_50()
            self.assertIn("state.json", done)
            self.assertAlmostEqual(done["state.json"]["cash"], 18600.74, places=2)
            st = E.load("state.json", None)
            self.assertEqual(len(st["log"]), 2)                     # nothing deleted, nothing archived
            self.assertAlmostEqual(st["cash"], E.EPOCH_REFERENCE, places=6)
            self.assertAlmostEqual(E.equity(st, st["last"]), 50.0, places=6)
            self.assertFalse(st["edge_halt"]["latched"])
            self.assertEqual(E.book_rule(st)["tier"], "under_25_capped")
            self.assertEqual(E.apply_epoch_50(), None)              # idempotent
            # and it refuses to run over an open position instead of dropping it
            os.remove(os.path.join(tmp, E.EPOCH_FILE))
            st["epoch"] = {}
            st["pos"] = {"BTC-USDT": dict(qty=0.1, entry=100.0, peak=100.0)}
            E.save("state.json", st)
            with self.assertRaises(SystemExit):
                E.apply_epoch_50()
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)


class GuardReport(unittest.TestCase):
    """The guard report must state the current books' envelope, not the previous epoch's. A file that says
    32,330 in a 100 dollar account is a number a future reader will act on."""

    def test_the_dormant_guard_reports_the_epoch_envelope(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            start = E.iso(ms_ago(hours=3))
            for name in ("state.json", "state_g.json"):
                E.save(name, book(cash=50.0, epoch_started=start))
            for name in ("dip_state.json", "dip_g_state.json"):
                st = book(cash=0.0)
                st["halted"] = True
                E.save(name, st)
            E.portfolio_guard()
            g = json.load(open(os.path.join(tmp, "portfolio_guard.json")))
            self.assertAlmostEqual(g["combined_equity"], 100.0, places=2)
            self.assertAlmostEqual(g["epoch"]["reference_total"], 100.0, places=2)
            self.assertAlmostEqual(g["epoch"]["floor_total"], 85.0, places=2)
            self.assertEqual(len(g["epoch"]["books"]), 2)
            self.assertNotIn("floor", g)                           # the old envelope is not a top-level number any more
            self.assertNotIn("baseline", g)
            self.assertEqual(g["previous_epoch"]["floor"], E.GUARD_FLOOR)
            self.assertEqual(g["previous_epoch"]["baseline"], E.GUARD_BASELINE)
            self.assertIn("previous epoch", g["previous_epoch"]["note"])
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)


class DustFloor(unittest.TestCase):
    """The smallest order a book will book. 0.1% of the book's own epoch reference, not of the 10,000 USD start:
    at 50 USD the old constant was a 10 USD floor against a 5 USD order, so every entry of the new epoch was
    dropped without a single row to show it."""

    def series(self, t):
        bar = dict(t=t, o=100.0, h=101.0, l=99.0, c=100.0, v=1000.0)
        prev = dict(t=t - 3600000, o=100.0, h=100.5, l=99.5, c=100.0, v=1000.0)
        return {"BTC-USDT": [prev, bar]}

    def test_the_floor_scales_with_the_book(self):
        self.assertAlmostEqual(E.dust_floor(book(epoch_started=E.iso(ms_ago(hours=2)))), 0.05, places=9)
        self.assertAlmostEqual(E.dust_floor(book()), E.START_CASH * 0.001, places=9)

    def test_a_five_dollar_entry_books_at_the_50_reference(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            t = ms_ago(minutes=1)
            st = book(epoch_started=E.iso(ms_ago(hours=2)))
            st["pending"] = {"BTC-USDT": t - 3600000}
            E.step(st, self.series(t), t)
            buys = [x for x in st["log"] if x["side"] == "BUY"]
            self.assertEqual(len(buys), 1)                        # it books, instead of vanishing
            self.assertAlmostEqual(buys[0]["qty"] * buys[0]["price"], 5.0, delta=0.05)
            self.assertIn("BTC-USDT", st["pos"])
            self.assertNotIn("BTC-USDT", st["pending"])
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)

    def test_an_entry_under_the_floor_is_logged(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            t = ms_ago(minutes=1)
            st = book(epoch_started=E.iso(ms_ago(hours=2)))
            st["epoch"]["reference"] = 10000.0                    # floor back at 10 USD: a 5 USD order is dropped
            st["pending"] = {"BTC-USDT": t - 3600000}
            E.step(st, self.series(t), t)
            self.assertEqual([x for x in st["log"] if x["side"] == "BUY"], [])
            self.assertNotIn("BTC-USDT", st["pos"])
            rows = [json.loads(l) for l in open(os.path.join(tmp, "learn", "skipped.jsonl"))]
            drop = [r for r in rows if r.get("reason") == "under_size_floor"]
            self.assertEqual(len(drop), 1)
            self.assertEqual(drop[0]["coin"], "BTC-USDT")
            self.assertAlmostEqual(drop[0]["spend"], 4.995, places=3)
            self.assertAlmostEqual(drop[0]["floor"], 10.0, places=6)
            self.assertTrue(drop[0]["bar"])
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

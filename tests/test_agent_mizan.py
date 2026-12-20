"""Isolation and envelope tests for the ميزان agent book (agent_mizan.py).

ميزان keeps running untouched: this book never opens ميزان's database, never touches the measured
books' ledger or guard, and states in its own summary that it runs beside ميزان rather than inside it.
"""
import json
import os
import shutil
import tempfile
import unittest

import agent_mizan as M
import bet
import engine as E


def book(cash=50.0):
    return dict(cash=cash, pos={}, pending={}, last={"BTC-USDT": 100.0}, log=[], halted=False,
                peak_equity=cash, started=E.iso(0), done_t=0, bench_start={}, curve=[], start_cash=cash,
                capital_events=[], epoch=dict(started_at=E.iso(0), reference=50.0))


def bars(price=100.0, vol=1000.0, n=40):
    return [dict(t=i * 3600000, o=price, h=price * 1.01, l=price * 0.99, c=price, v=vol) for i in range(n)]


class Isolation(unittest.TestCase):
    def test_the_book_never_reaches_the_guard_or_the_learner(self):
        tmp = tempfile.mkdtemp(); real = E.D
        try:
            E.D = tmp
            for name in ("state.json", "state_g.json"):
                E.save(name, book(50.0))
            for name in ("dip_state.json", "dip_g_state.json"):
                st = book(0.0); st["halted"] = True; E.save(name, st)
            E.save(M.STATE, dict(cash=150.0, pos={}, last={}, log=[], pending={}, started=E.iso(0),
                                 done_t=0, peak=150.0, curve=[], cycles=1, reference=15.0))
            E.portfolio_guard()
            g = json.load(open(os.path.join(tmp, "portfolio_guard.json")))
            self.assertAlmostEqual(g["combined_equity"], 100.0, places=2)
            self.assertNotIn(M.STATE, E.BOOK_FILES)
            self.assertNotIn(M.STATE, E.EPOCH_BOOKS)
        finally:
            E.D = real; shutil.rmtree(tmp, ignore_errors=True)

    def test_it_never_touches_mizans_database(self):
        src = open(M.__file__, encoding="utf-8").read()
        for forbidden in ("mizan2.db", "MZ2_DB_PATH", "sqlite3", "mizan2/"):
            self.assertNotIn(forbidden, src, forbidden)

    def test_its_files_are_its_own(self):
        for other in ("state.json", "state_g.json", bet.STATE, "agent_gpt1_state.json"):
            self.assertNotEqual(M.STATE, other)
        self.assertTrue(M.STATE.startswith("agent_mizan"))

    def test_the_learner_reads_nothing_from_this_book(self):
        import learn
        src = open(learn.__file__, encoding="utf-8").read()
        self.assertNotIn("agent_mizan", src)


class Universe(unittest.TestCase):
    def test_it_uses_mizans_own_26_symbols(self):
        self.assertEqual(len(M.COINS), 26)
        self.assertEqual(M.COINS[0], "BTC-USDT")
        self.assertIn("ICP-USDT", M.COINS)
        self.assertEqual(M.REFERENCE, 15.0)

    def test_the_target_is_ten_times_mizans_balance(self):
        self.assertEqual(M.REFERENCE * M.TARGET_MULTIPLE, 150.0)
        self.assertEqual(M.DAYS, 30)


class Envelope(unittest.TestCase):
    def test_the_envelope_is_the_one_the_target_needs(self):
        self.assertEqual(M.SLOTS, 2)
        self.assertEqual(M.SLOT_FRACTION, 0.50)
        self.assertEqual(M.HARD_STOP, 0.08)
        self.assertEqual(M.TARGET_PCT, 0.16)
        self.assertEqual(M.MAX_HOURS, 48)
        for name in ("SLOTS", "SLOT_FRACTION", "HARD_STOP", "TARGET_PCT", "MAX_HOURS"):
            self.assertEqual(getattr(M, name), getattr(bet, name), name)

    def test_a_slot_is_half_of_fifteen_dollars(self):
        self.assertAlmostEqual(M.slot_usd(15.0), 15.0 * 0.5 / 1.001, places=6)

    def test_a_failed_answer_means_flat(self):
        for text in (None, "", "buy BTC", "{nope}", '{"action":"yolo"}'):
            d, _ = bet.parse_decision(text)
            self.assertEqual(d["action"], "flat", text)

    def test_the_summary_says_it_runs_beside_mizan(self):
        src = open(M.__file__, encoding="utf-8").read()
        self.assertIn("runs_beside", src)
        self.assertIn("not inside it", src)


if __name__ == "__main__":
    unittest.main()

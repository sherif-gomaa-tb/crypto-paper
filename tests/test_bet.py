"""Isolation and safety tests for the bet book (bet.py).

The bet book is a deliberate gamble. Two things must stay true no matter what it does:
  1. it can never reach a number that describes the measured books (combined_equity, the guard,
     BOOK_FILES, the learner)
  2. the model can never be the only thing between a position and ruin: the stop, the target and
     the max hold are code, and an unparseable or failed model answer means flat, never a trade.

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import shutil
import tempfile
import unittest

import bet
import engine as E


def book(cash=50.0):
    return dict(cash=cash, pos={}, pending={}, last={"BTC-USDT": 100.0}, log=[], halted=False,
                peak_equity=cash, started=E.iso(0), done_t=0, bench_start={}, curve=[], start_cash=cash,
                capital_events=[], epoch=dict(started_at=E.iso(0), reference=50.0))


class Isolation(unittest.TestCase):
    def test_the_bet_book_never_reaches_combined_equity_or_the_guard(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            for name in ("state.json", "state_g.json"):
                E.save(name, book(50.0))
            for name in ("dip_state.json", "dip_g_state.json"):
                st = book(0.0); st["halted"] = True; E.save(name, st)
            # a bet book worth 1,000 must not move a single number the measured books report
            E.save(bet.STATE, dict(cash=1000.0, pos={}, last={}, log=[], pending={}, started=E.iso(0),
                                   done_t=0, peak=1000.0, curve=[], cycles=1))
            E.portfolio_guard()
            g = json.load(open(os.path.join(tmp, "portfolio_guard.json")))
            self.assertAlmostEqual(g["combined_equity"], 100.0, places=2)
            self.assertNotIn(bet.STATE, E.BOOK_FILES)
            self.assertNotIn(bet.STATE, E.EPOCH_BOOKS)
            self.assertNotIn("bet", json.dumps(g.get("books") or []))
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_learner_reads_no_bet_file(self):
        import learn
        src = open(learn.__file__, encoding="utf-8").read()
        self.assertNotIn("bet_state", src)
        self.assertNotIn("bet_log", src)


class DecisionParsing(unittest.TestCase):
    def test_a_failed_or_unreadable_answer_means_flat_never_a_trade(self):
        for text in (None, "", "I would buy ARB-USDT", "{not json}", '{"action": "yolo", "symbols": ["X"]}'):
            d, err = bet.parse_decision(text)
            self.assertEqual(d["action"], "flat", text)

    def test_a_clean_answer_is_read_as_written(self):
        d, err = bet.parse_decision('{"action":"enter","symbols":["arb-usdt","vvv-usdt"],"reason":"breakout with volume"}')
        self.assertIsNone(err)
        self.assertEqual(d["action"], "enter")
        self.assertEqual(d["symbols"], ["ARB-USDT", "VVV-USDT"])
        self.assertIn("breakout", d["reason"])

    def test_json_inside_a_code_fence_still_parses(self):
        d, _ = bet.parse_decision('```json\n{"action":"flat","symbols":[],"reason":"nothing worth taking"}\n```')
        self.assertEqual(d["action"], "flat")
        self.assertEqual(d["reason"], "nothing worth taking")

    def test_the_model_can_never_ask_for_more_than_two_slots(self):
        d, _ = bet.parse_decision('{"action":"enter","symbols":["A-USDT","B-USDT","C-USDT"],"reason":"x"}')
        self.assertEqual(len(d["symbols"]), bet.SLOTS)


class CostAndSize(unittest.TestCase):
    def test_a_filled_slot_is_half_the_equity_after_costs(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            bars = [dict(t=i * 3600000, o=100.0, h=101.0, l=99.0, c=100.0, v=100000.0) for i in range(30)]
            state = dict(cash=100.0, pos={}, last={"BTC-USDT": 100.0}, log=[], pending={},
                         started=E.iso(0), done_t=0, peak=100.0, curve=[])
            spend = bet.enter_position(state, "BTC-USDT", 100.0, bars[-1]["t"], bars, {"BTC-USDT": 100.0})
            self.assertAlmostEqual(spend, 50.0 / (1 + E.FEE), places=6)      # half the book, fee inside
            self.assertAlmostEqual(state["pos"]["BTC-USDT"]["entry"], 100.0 * (1 + E.slip_for(spend, bars, bars[-1]["t"])), places=9)
            pnl = bet.exit_position(state, "BTC-USDT", 100.0 * (1 + bet.TARGET_PCT), "target", bars[-1]["t"], bars)
            self.assertGreater(pnl, 0)
            self.assertEqual(state["pos"], {})
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_protection_numbers_are_the_ones_the_owner_approved(self):
        self.assertEqual(bet.HARD_STOP, 0.08)
        self.assertEqual(bet.TARGET_PCT, 0.16)
        self.assertEqual(bet.MAX_HOURS, 48)
        self.assertEqual(bet.SLOTS, 2)
        self.assertEqual(bet.SLOT_FRACTION, 0.50)


if __name__ == "__main__":
    unittest.main()

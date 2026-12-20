"""Isolation, envelope and comparison tests for the gpt 1 agent book (agent_gpt1.py).

Three things must stay true:
  1. the two rule books are read only, never written, and the agent book never reaches
     combined_equity, BOOK_FILES, the guard or the learner
  2. the envelope is the one the owner's 10x target needs, and the code holds it
  3. a failed or unreadable answer means no new entry
"""
import json
import os
import shutil
import tempfile
import unittest

import agent_gpt1 as A
import bet
import engine as E


def book(cash=50.0):
    return dict(cash=cash, pos={}, pending={}, last={"BTC-USDT": 100.0}, log=[], halted=False,
                peak_equity=cash, started=E.iso(0), done_t=0, bench_start={}, curve=[], start_cash=cash,
                capital_events=[], epoch=dict(started_at=E.iso(0), reference=50.0))


def bars(price=100.0, vol=1000.0, n=40):
    return [dict(t=i * 3600000, o=price, h=price * 1.01, l=price * 0.99, c=price, v=vol) for i in range(n)]


class Isolation(unittest.TestCase):
    def test_the_agent_book_never_reaches_the_guard_or_the_learner(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            for name in ("state.json", "state_g.json"):
                E.save(name, book(50.0))
            for name in ("dip_state.json", "dip_g_state.json"):
                st = book(0.0); st["halted"] = True; E.save(name, st)
            E.save(A.STATE, dict(cash=1000.0, pos={}, last={}, log=[], pending={}, started=E.iso(0),
                                 done_t=0, peak=1000.0, curve=[], cycles=1, reference=100.0))
            E.portfolio_guard()
            g = json.load(open(os.path.join(tmp, "portfolio_guard.json")))
            self.assertAlmostEqual(g["combined_equity"], 100.0, places=2)
            self.assertNotIn(A.STATE, E.BOOK_FILES)
            self.assertNotIn(A.STATE, E.EPOCH_BOOKS)
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_rule_books_are_only_ever_read(self):
        src = open(A.__file__, encoding="utf-8").read()
        # the only mentions of the originals are the read-only comparison
        self.assertIn("ORIGINALS", src)
        self.assertNotIn("E.save(ORIGINALS", src)
        for name in A.ORIGINALS:
            self.assertNotIn('open(os.path.join(D, "%s"), "w")' % name, src)
            self.assertNotIn("write_json(os.path.join(D, %s)" % name, src)

    def test_its_own_files_are_separate(self):
        for mine, theirs in ((A.STATE, "state.json"), (A.STATE, "state_g.json"), (A.STATE, bet.STATE)):
            self.assertNotEqual(mine, theirs)
        self.assertTrue(A.STATE.startswith("agent_gpt1"))

    def test_the_learner_reads_nothing_from_this_book(self):
        import learn
        src = open(learn.__file__, encoding="utf-8").read()
        self.assertNotIn("agent_gpt1", src)


class Envelope(unittest.TestCase):
    def test_the_envelope_is_the_one_the_target_needs(self):
        self.assertEqual(A.SLOTS, 2)
        self.assertEqual(A.SLOT_FRACTION, 0.50)
        self.assertEqual(A.HARD_STOP, 0.08)
        self.assertEqual(A.TARGET_PCT, 0.16)
        self.assertEqual(A.MAX_HOURS, 48)
        self.assertEqual(A.REFERENCE, 100.0)
        self.assertEqual(A.TARGET_MULTIPLE, 10.0)
        self.assertEqual(A.DAYS, 30)

    def test_it_matches_the_first_bet_book_exactly(self):
        for name in ("SLOTS", "SLOT_FRACTION", "HARD_STOP", "TARGET_PCT", "MAX_HOURS", "DAYS"):
            self.assertEqual(getattr(A, name), getattr(bet, name), name)

    def test_a_slot_is_half_the_book_after_the_fee(self):
        self.assertAlmostEqual(A.slot_usd(100.0), 100.0 * 0.5 / 1.001, places=6)

    def test_the_cost_the_model_sees_carries_the_impact(self):
        b = bars(vol=1000.0)
        rows = A.candidates({"BTC-USDT": b}, b[-1]["t"], 100.0)
        r = rows[0]
        expected = (2 * E.FEE + 2 * E.slip_for(r["effective_slot_usd"], b, b[-1]["t"])) * 100
        self.assertAlmostEqual(r["round_trip_cost_pct"], expected, places=2)
        self.assertGreater(r["round_trip_cost_pct"], 2 * E.FEE * 100 + 2 * E.SLIP * 100)

    def test_the_prompt_states_the_target_the_slots_and_the_size(self):
        st = dict(cash=100.0, pos={}, last={}, log=[], started=E.iso(0), reference=100.0)
        b = bars()
        body = json.loads(A.build_prompt(st, A.candidates({"BTC-USDT": b}, b[-1]["t"], 100.0),
                                         b[-1]["t"]).split("Snapshot (JSON):\n")[1])
        self.assertEqual(body["target_usd"], 1000.0)
        self.assertEqual(body["slots"]["count"], 2)
        self.assertIn("round_trip_cost_pct", body["candidates"][0])
        p = A.SYSTEM_PROMPT
        self.assertIn("ten times the money", p)
        self.assertIn("8%", p) and self.assertIn("16%", p) and self.assertIn("48 hours", p)


class Decisions(unittest.TestCase):
    def test_a_failed_or_unreadable_answer_means_flat_never_a_trade(self):
        for text in (None, "", "buy ARB", "{nope}", '{"action":"yolo"}'):
            d, _ = A.parse_decision(text) if hasattr(A, "parse_decision") else bet.parse_decision(text)
            self.assertEqual(d["action"], "flat", text)

    def test_a_clean_answer_is_read_as_written(self):
        d, err = bet.parse_decision('{"action":"enter","symbols":["arb-usdt"],"reason":"breakout"}')
        self.assertIsNone(err)
        self.assertEqual(d["symbols"], ["ARB-USDT"])

    def test_the_comparison_reads_the_two_rule_books_without_touching_them(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        real_a = A.D
        try:
            E.D = tmp
            A.D = tmp
            E.save("state.json", book(52.0))
            E.save("state_g.json", book(49.0))
            before = {n: open(os.path.join(tmp, n)).read() for n in ("state.json", "state_g.json")}
            snap = A.originals_snapshot()
            after = {n: open(os.path.join(tmp, n)).read() for n in ("state.json", "state_g.json")}
            self.assertEqual(before, after)
            self.assertAlmostEqual(snap["state.json"]["equity"], 52.0, places=6)
            self.assertAlmostEqual(snap["state_g.json"]["equity"], 49.0, places=6)
            self.assertAlmostEqual(snap["state.json"]["return_pct"], 4.0, places=3)
        finally:
            E.D = real
            A.D = real_a
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

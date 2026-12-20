"""Isolation, seeding and size tests for the second bet book (bet_sanad.py).

Three things must stay true no matter what this book does:
  1. it can never reach a number that describes the measured books (combined_equity, the guard,
     BOOK_FILES, the learner), and it never touches Sanad's own books
  2. its reference is read, not typed: there is no constant starting balance anywhere
  3. at Sanad's size the market-impact term actually bites, and the model is told the size it is
     being asked to commit and what the round trip costs there

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import shutil
import tempfile
import unittest

import bet
import bet_sanad
import engine as E


def book(cash=50.0):
    return dict(cash=cash, pos={}, pending={}, last={"BTC-USDT": 100.0}, log=[], halted=False,
                peak_equity=cash, started=E.iso(0), done_t=0, bench_start={}, curve=[], start_cash=cash,
                capital_events=[], epoch=dict(started_at=E.iso(0), reference=50.0))


def bars(price=100.0, vol=1000.0, n=40):
    return [dict(t=i * 3600000, o=price, h=price * 1.01, l=price * 0.99, c=price, v=vol) for i in range(n)]


class Isolation(unittest.TestCase):
    def test_the_second_bet_book_never_reaches_combined_equity_or_the_guard(self):
        tmp = tempfile.mkdtemp()
        real = E.D
        try:
            E.D = tmp
            for name in ("state.json", "state_g.json"):
                E.save(name, book(50.0))
            for name in ("dip_state.json", "dip_g_state.json"):
                st = book(0.0); st["halted"] = True; E.save(name, st)
            # a second bet book worth 39,293 must not move a single measured number
            E.save(bet_sanad.STATE, dict(cash=39293.0, pos={}, last={}, log=[], pending={}, started=E.iso(0),
                                         done_t=0, peak=39293.0, curve=[], cycles=1, reference=3929.3))
            E.portfolio_guard()
            g = json.load(open(os.path.join(tmp, "portfolio_guard.json")))
            self.assertAlmostEqual(g["combined_equity"], 100.0, places=2)
            self.assertNotIn(bet_sanad.STATE, E.BOOK_FILES)
            self.assertNotIn(bet_sanad.STATE, E.EPOCH_BOOKS)
            self.assertNotIn("bet", json.dumps(g.get("books") or []))
        finally:
            E.D = real
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_learner_reads_no_bet_file_of_either_book(self):
        import learn
        src = open(learn.__file__, encoding="utf-8").read()
        for token in ("bet_state", "bet_log", "bet_sanad", "bet_summary"):
            self.assertNotIn(token, src)

    def test_the_two_books_keep_separate_files(self):
        for mine, theirs in ((bet_sanad.STATE, bet.STATE), (bet_sanad.SUMMARY, bet.SUMMARY),
                             (bet_sanad.LOG, bet.LOG)):
            self.assertNotEqual(mine, theirs)
        self.assertTrue(bet_sanad.STATE.startswith("bet_sanad"))


class Seeding(unittest.TestCase):
    def test_the_reference_is_read_from_the_live_state_not_typed(self):
        # there is no constant starting balance: a hardcoded one would drift from Sanad's book
        self.assertFalse(hasattr(bet_sanad, "REFERENCE"))
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "live.json")
            json.dump({"markets": {"crypto": {"cash": 1.0, "equity": 3929.63}}}, open(p, "w"))
            eq, err = bet_sanad.seed_equity(url="file://" + p)
            self.assertIsNone(err)
            self.assertAlmostEqual(eq, 3929.63, places=2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_an_unreadable_seed_is_an_error_and_never_a_fallback_number(self):
        eq, err = bet_sanad.seed_equity(url="file:///nonexistent/live.json")
        self.assertIsNone(eq)
        self.assertTrue(err)

    def test_a_zero_or_missing_equity_is_refused(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "live.json")
            json.dump({"markets": {"crypto": {"equity": 0}}}, open(p, "w"))
            eq, err = bet_sanad.seed_equity(url="file://" + p)
            self.assertIsNone(eq)
            self.assertTrue(err)
            json.dump({"markets": {}}, open(p, "w"))
            eq, err = bet_sanad.seed_equity(url="file://" + p)
            self.assertIsNone(eq)
            self.assertTrue(err)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_target_is_ten_times_the_seeded_reference(self):
        self.assertEqual(bet_sanad.MULTIPLE, 10.0)
        self.assertEqual(bet_sanad.DAYS, 30)


class SizeAndCost(unittest.TestCase):
    def test_the_protection_numbers_are_the_ones_the_owner_approved(self):
        self.assertEqual(bet_sanad.HARD_STOP, 0.08)
        self.assertEqual(bet_sanad.TARGET_PCT, 0.16)
        self.assertEqual(bet_sanad.MAX_HOURS, 48)
        self.assertEqual(bet_sanad.SLOTS, 2)
        self.assertEqual(bet_sanad.SLOT_FRACTION, 0.50)
        # identical to the first bet book: same gamble, different money
        for name in ("HARD_STOP", "TARGET_PCT", "MAX_HOURS", "SLOTS", "SLOT_FRACTION"):
            self.assertEqual(getattr(bet_sanad, name), getattr(bet, name), name)

    def test_a_slot_at_sanads_size_is_about_half_the_book(self):
        self.assertAlmostEqual(bet_sanad.slot_usd(3929.63), 3929.63 * 0.5 / 1.001, places=4)

    def test_the_impact_term_bites_at_this_size_and_grows_with_it(self):
        b = bars(vol=1000.0)              # 100k USDT of turnover per hour -> ~2.4m a day
        t = b[-1]["t"]
        small = E.slip_for(50.0, b, t)
        large = E.slip_for(1965.0, b, t)
        self.assertGreater(large, small)
        self.assertGreater(large, E.SLIP)                    # impact is not zero at 2k
        self.assertAlmostEqual(small, E.SLIP + E.IMPACT * 50.0 / E.liq(b, t), places=12)
        # the round trip the model is shown includes it, on both sides
        cost = (2 * E.FEE + 2 * large) * 100
        self.assertGreater(cost, (2 * E.FEE + 2 * E.SLIP) * 100)

    def test_the_realism_cap_is_shown_and_binds_on_a_thin_coin(self):
        thin = bars(vol=50.0)             # ~120k USDT of turnover a day -> cap about 600 USD
        eq = 3929.63
        rows = bet_sanad.candidates({"THIN-USDT": thin}, thin[-1]["t"], eq)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertLess(r["max_position_usd"], bet_sanad.slot_usd(eq))
        self.assertAlmostEqual(r["effective_slot_usd"], r["max_position_usd"], places=0)
        self.assertIn("round_trip_cost_pct_at_slot", r)
        self.assertGreater(r["round_trip_cost_pct_at_slot"], 0.4)

    def test_the_snapshot_tells_the_model_the_size_it_is_committing(self):
        st = dict(cash=3929.63, pos={}, last={}, log=[], pending={}, started=E.iso(0), done_t=0,
                  peak=3929.63, curve=[], reference=3929.63, target=39296.3)
        rows = bet_sanad.candidates({"X-USDT": bars()}, bars()[-1]["t"], 3929.63)
        body = json.loads(bet_sanad.build_prompt(st, rows, bars()[-1]["t"], 30).split("Snapshot (JSON):\n")[1])
        self.assertEqual(body["slots"]["slot_size_usd"], round(bet_sanad.slot_usd(3929.63), 0))
        self.assertEqual(body["reference_usd"], 3929.63)
        self.assertEqual(body["target_usd"], 39296.3)
        self.assertIn("max_position_usd", body["candidates"][0])
        self.assertIn("round_trip_cost_pct_at_slot", body["candidates"][0])

    def test_the_system_prompt_states_the_real_money_and_the_slot_size(self):
        p = bet_sanad.system_prompt(3929.63, 39296.3, 1962.7)
        self.assertIn("3929.63", p)
        self.assertIn("39296.30", p)
        self.assertIn("1963", p.replace(",", ""))
        self.assertIn("max_position_usd", p)
        self.assertIn("round_trip_cost_pct_at_slot", p)

    def test_a_failed_or_unreadable_answer_means_flat_never_a_trade(self):
        for text in (None, "", "buy something", "{not json}", '{"action": "yolo"}'):
            d, _ = bet.parse_decision(text)
            self.assertEqual(d["action"], "flat", text)


if __name__ == "__main__":
    unittest.main()

"""The gpt 1 agent book: the model decides over gpt 1's own universe, code holds the limits.

Owner's instruction, 20 Dec 2026, relayed by main: every trading decision must come from an AI
agent, and every agent-decided book targets 10x in 30 days. gpt 1's two rule books (breakout and
gated) stay exactly as they are, untouched, as the baseline. This is one separate agent book over
the same universe and the same hourly bars, shown against both of them side by side.

Why one book and not two: the two originals differ only by the entry gate. A model book would get
the same snapshot in both, so two books would be two identical files and two model calls producing
one answer. One book, compared against both.

What the model decides: enter one or two symbols, hold, or exit early.
What the code decides, and the model cannot touch:
  * two slots at 50% of equity each, so a full book is the whole equity
  * hard stop 8% below the fill, target 16% above it, maximum hold 48 hours
  * the cost model the measured books use: 0.1% fee each side, 0.1% base slippage, plus market
    impact against the coin's 24h turnover, one order capped at 0.5% of that turnover
  * one model call per closed hourly bar; a second run in the same bar does nothing
  * JSON only; a failed call, an unreadable answer or an unknown action means no new entry

ISOLATION. Own state (data/agent_gpt1_state.json), own summary, own log, own workflow. Not in
engine.BOOK_FILES, not in EPOCH_BOOKS, so it never reaches portfolio_guard.json, combined_equity
or the learner. It reads the two originals' state files for comparison only, and never writes
them. tests/test_agent_gpt1.py asserts all of it.

The reference is 100, the two originals' combined epoch reference, so the agent book's return and
their combined return are directly comparable.

Run: python agent_gpt1.py --once            one cycle (newest closed bar)
     python agent_gpt1.py --once --dry      build the prompt, call the model, write nothing
"""
import json
import os
import sys
import urllib.request
import datetime as dt

import engine as E
import bet as B

D = E.D
STATE = "agent_gpt1_state.json"
SUMMARY = "agent_gpt1_summary.json"
LOG = "agent_gpt1_log.jsonl"
ORIGINALS = ("state.json", "state_g.json")     # read-only, for the side-by-side comparison

REFERENCE = 100.0
TARGET_MULTIPLE = 10.0
DAYS = 30
SLOTS = 2
SLOT_FRACTION = 0.50
HARD_STOP = 0.08
TARGET_PCT = 0.16
MAX_HOURS = 48
CANDIDATES = 10
LOOKBACK = 12

MODEL_BASE = os.environ.get("BET_MODEL_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
MODEL_NAME = os.environ.get("BET_MODEL_NAME", "gemini-3.5-flash-lite")
MODEL_KEY = os.environ.get("BET_MODEL_API_KEY", "")

LABEL = "وكيل gpt 1 — هدفه 10× في 30 يوم"
HONEST_NOTE = "هذا الكتاب gamble مقصود: المتوقع أن يصل للصفر أكتر بكتير من وصوله للهدف."


SYSTEM_PROMPT = """You are the only decision maker for a paper bet over a crypto universe.

This is not advice and no real money is involved. A book of {ref:.0f} dollars is trying to reach
{target:.0f} dollars in {days} days, ten times the money, about +{daily:.2f}% a day compounded. It
is expected to reach zero far more often than it reaches the target. Your job is the best honest
chance at it, not to look careful.

Fixed by code, not by you:
- two slots, each {slot:.0f}% of the book's current equity: about {slot_usd:.0f} dollars per slot today
- hard stop {stop:.0f}% below the entry, target {tp:.0f}% above it, maximum hold {hours} hours; all
  three are checked before you are asked anything
- costs: {fee:.1f}% fee each side, {slip:.1f}% base slippage, plus market impact that grows with the
  order against the coin's 24-hour turnover. One order is capped at 0.5% of that turnover
- one decision per closed hourly bar, spot, long only, one position per symbol

On every candidate, max_position_usd is the realism cap and round_trip_cost_pct is what the round
trip costs at the size you would actually get. Compare that cost with the {tp:.0f}% target before
you take a trade.

You decide only this:
- with a free slot: enter one symbol, enter two, or stay flat
- with an open position: hold it, or exit it early

Decide only from the snapshot. Prefer a real breakout with volume behind it and a round trip small
enough that it does not eat the move. Staying flat is a valid answer and costs nothing.

Answer with JSON only, no prose around it:
{{"action": "flat" | "enter" | "hold" | "exit",
 "symbols": ["SYMBOL-USDT", ...],
 "reason": "one to three plain sentences naming the evidence you used"}}""".format(
    ref=REFERENCE, target=REFERENCE * TARGET_MULTIPLE, days=DAYS,
    daily=((TARGET_MULTIPLE ** (1.0 / DAYS)) - 1) * 100, slot=SLOT_FRACTION * 100,
    slot_usd=REFERENCE * SLOT_FRACTION / (1 + E.FEE), stop=HARD_STOP * 100, tp=TARGET_PCT * 100,
    hours=MAX_HOURS, fee=E.FEE * 100, slip=E.SLIP * 100)


def slot_usd(eq):
    return max(eq, 0.0) * SLOT_FRACTION / (1 + E.FEE)


def candidates(candles_by_coin, now_t, eq):
    want = slot_usd(eq)
    rows = []
    for coin, bars in candles_by_coin.items():
        bars = [b for b in bars if b["t"] <= now_t]
        if len(bars) < 40:
            continue
        b = bars[-1]
        hist = bars[-LOOKBACK - 1:-1]
        if len(hist) < LOOKBACK:
            continue
        hi = max(x["h"] for x in hist)
        avg = sum(x["v"] for x in hist) / LOOKBACK
        vol20 = sum(x["v"] for x in bars[-21:-1]) / 20 if len(bars) > 21 else avg
        ret24 = (b["c"] / bars[-25]["c"] - 1) * 100 if len(bars) > 25 else 0.0
        ret1 = (b["c"] / bars[-2]["c"] - 1) * 100 if len(bars) > 2 else 0.0
        relvol = (b["v"] / vol20) if vol20 else 0.0
        rng = (b["h"] - b["l"]) / b["c"] * 100 if b["c"] else 0.0
        turnover = E.liq(bars, now_t)
        cap = E.MAX_PART * turnover
        effective = min(want, cap)
        slip = E.slip_for(effective, bars, now_t)
        rows.append(dict(symbol=coin, last=round(b["c"], 8), ret_1bar_pct=round(ret1, 2),
                         ret_24bar_pct=round(ret24, 2), rel_volume=round(relvol, 2),
                         bar_range_pct=round(rng, 2), above_12bar_high=bool(b["c"] > hi),
                         distance_to_12bar_high_pct=round((b["c"] / hi - 1) * 100, 2),
                         turnover_usd_24h=round(turnover, 0), max_position_usd=round(cap, 0),
                         effective_slot_usd=round(effective, 0),
                         round_trip_cost_pct=round((2 * E.FEE + 2 * slip) * 100, 3)))
    rows.sort(key=lambda r: (r["above_12bar_high"], r["rel_volume"], r["ret_24bar_pct"]), reverse=True)
    return rows[:CANDIDATES]


def days_left_for(state, now_t):
    try:
        started = dt.datetime.strptime(state["started"], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
        return max(0, DAYS - int((now_t - int(started.timestamp() * 1000)) / 86400000))
    except Exception:  # noqa: BLE001
        return DAYS


def build_prompt(state, rows, now_t):
    eq = equity(state, state.get("last") or {})
    pos = [dict(symbol=c, entry=round(p["entry"], 8), size_usd=round(p["qty"] * p["entry"], 2),
                hours_held=round((now_t - p["t"]) / 3600000.0, 1),
                pnl_pct=round((state["last"].get(c, p["entry"]) / p["entry"] - 1) * 100, 2),
                stop=round(p["entry"] * (1 - HARD_STOP), 8), target=round(p["entry"] * (1 + TARGET_PCT), 8))
           for c, p in state["pos"].items()]
    body = dict(book_equity_usd=round(eq, 2), reference_usd=REFERENCE,
                target_usd=round(REFERENCE * TARGET_MULTIPLE, 2),
                days_left=days_left_for(state, now_t), bar=E.iso(now_t),
                slots=dict(count=SLOTS, fraction_of_equity_each=SLOT_FRACTION,
                           slot_size_usd=round(slot_usd(eq), 0)),
                free_slots=max(0, SLOTS - len(state["pos"])),
                open_positions=pos, candidates=rows,
                note=("bar_range_pct is the bar's high-low range as a percent of its close, used as a spread proxy; "
                      "there is no order book here. max_position_usd is the realism cap, effective_slot_usd is the "
                      "size you would actually get, round_trip_cost_pct is what the round trip costs there."))
    return "Snapshot (JSON):\n" + json.dumps(body, ensure_ascii=False, indent=1)


def equity(state, px):
    return state["cash"] + sum(p["qty"] * px.get(c, p["entry"]) for c, p in state["pos"].items())


def load_state(now_t):
    p = os.path.join(D, STATE)
    if os.path.exists(p):
        return json.load(open(p))
    return dict(cash=REFERENCE, pos={}, last={}, log=[], pending={}, started=E.iso(now_t),
                done_t=None, peak=REFERENCE, curve=[], model_failures=0, cycles=0,
                reference=REFERENCE, target=REFERENCE * TARGET_MULTIPLE)


def exit_position(state, coin, price, why, t, bars):
    p = state["pos"][coin]
    sell = price * (1 - E.slip_for(p["qty"] * price, bars, t))
    gross = p["qty"] * sell
    state["cash"] += gross * (1 - E.FEE)
    pnl = gross * (1 - E.FEE) - p["qty"] * p["entry"] * (1 + E.FEE)
    state["log"].append(dict(time=E.iso(t), coin=coin, side="SELL", price=sell, qty=p["qty"],
                             fee=gross * E.FEE, why=why, pnl=pnl))
    del state["pos"][coin]
    return pnl


def enter_position(state, coin, price, t, bars, px):
    eq = equity(state, px)
    spend = min(state["cash"], SLOT_FRACTION * eq) / (1 + E.FEE)
    spend = min(spend, E.MAX_PART * E.liq(bars, t))
    fill = price * (1 + E.slip_for(spend, bars, t))
    if spend <= 0 or fill <= 0:
        return None
    qty = spend / fill
    state["cash"] -= spend * (1 + E.FEE)
    state["pos"][coin] = dict(qty=qty, entry=fill, t=t, peak=fill)
    state["log"].append(dict(time=E.iso(t), coin=coin, side="BUY", price=fill, qty=qty,
                             fee=spend * E.FEE, why="model"))
    return spend


def originals_snapshot():
    """The two rule books, read only, for the side-by-side line. Never written."""
    out = {}
    for name in ORIGINALS:
        try:
            st = json.load(open(os.path.join(D, name)))
            eq = st["cash"] + sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items())
            ref = float((st.get("epoch") or {}).get("reference") or st.get("start_cash") or 0) or None
            out[name] = dict(equity=round(eq, 4), reference=ref,
                             return_pct=round((eq / ref - 1) * 100, 3) if ref else None,
                             open_positions=len(st["pos"]),
                             closed_trades=sum(1 for x in st["log"] if x["side"] == "SELL"))
        except Exception as ex:  # noqa: BLE001
            out[name] = dict(error=str(ex)[:120])
    return out


def run_once(dry=False):
    if not MODEL_KEY:
        print("BET_MODEL_API_KEY is not set: no cycle, nothing written")
        return 1
    candles_by_coin = E.fetch_all(E.COINS)
    if not candles_by_coin:
        print("no candles")
        return 1
    newest = max(b["t"] for bars in candles_by_coin.values() for b in bars)
    state = load_state(newest)
    if state.get("done_t") == newest and not dry:
        print("bar %s already processed" % E.iso(newest))
        return 0
    days_left = days_left_for(state, newest)
    px = {c: bars[-1]["c"] for c, bars in candles_by_coin.items() if bars}

    forced = []
    for coin in list(state["pos"]):
        bars = candles_by_coin.get(coin)
        if not bars:
            continue
        p = state["pos"][coin]
        last = px[coin]
        p["peak"] = max(p["peak"], last)
        if last <= p["entry"] * (1 - HARD_STOP):
            forced.append((coin, last, "stop"))
        elif last >= p["entry"] * (1 + TARGET_PCT):
            forced.append((coin, last, "target"))
        elif newest - p["t"] >= MAX_HOURS * 3600000:
            forced.append((coin, last, "time"))

    eq_now = equity(state, state["last"] or px)
    rows = candidates(candles_by_coin, newest, eq_now)
    user = build_prompt(state, rows, newest)
    text, err = B.call_model(SYSTEM_PROMPT, user)
    decision, perr = B.parse_decision(text)

    actions = []
    if not dry:
        for coin, price, why in forced:
            pnl = exit_position(state, coin, price, why, newest, candles_by_coin[coin])
            actions.append(dict(kind="forced_exit", coin=coin, why=why, pnl=round(pnl, 4)))
        if err is None and decision["action"] == "exit":
            for coin in list(state["pos"]):
                if coin in candles_by_coin:
                    pnl = exit_position(state, coin, px[coin], "model_exit", newest, candles_by_coin[coin])
                    actions.append(dict(kind="model_exit", coin=coin, pnl=round(pnl, 4)))
        elif err is None and decision["action"] == "enter":
            for coin in decision["symbols"]:
                if coin in state["pos"] or coin not in candles_by_coin:
                    continue
                if len(state["pos"]) >= SLOTS:
                    actions.append(dict(kind="skipped", coin=coin, why="no free slot"))
                    continue
                spend = enter_position(state, coin, px[coin], newest, candles_by_coin[coin], px)
                if spend:
                    actions.append(dict(kind="enter", coin=coin, spend=round(spend, 4)))

        state["last"].update(px)
        eq = equity(state, state["last"])
        state["peak"] = max(state.get("peak") or REFERENCE, eq)
        state["curve"].append(dict(t=newest, eq=round(eq, 4)))
        state["done_t"] = newest
        state["cycles"] = state.get("cycles", 0) + 1
        if err:
            state["model_failures"] = state.get("model_failures", 0) + 1
        os.makedirs(D, exist_ok=True)
        E.write_json(os.path.join(D, STATE), state, indent=1)
        with open(os.path.join(D, LOG), "a") as fh:
            fh.write(json.dumps(dict(ts=E.iso(newest), bar=newest, prompt=user, system=SYSTEM_PROMPT,
                                     model=MODEL_NAME, model_error=err, raw=text, parse_error=perr,
                                     decision=decision, actions=actions, equity=round(eq, 4),
                                     slot_size_usd=round(slot_usd(eq), 0),
                                     open_positions=list(state["pos"])), ensure_ascii=False) + "\n")
        E.write_json(os.path.join(D, SUMMARY), dict(
            equity=round(eq, 4), reference=REFERENCE, return_pct=round((eq / REFERENCE - 1) * 100, 3),
            target_usd=round(REFERENCE * TARGET_MULTIPLE, 2), target_multiple=TARGET_MULTIPLE,
            days=DAYS, days_left=days_left,
            required_daily_pct=round(((TARGET_MULTIPLE ** (1.0 / DAYS)) - 1) * 100, 3),
            envelope="bet", slots=SLOTS, slot_fraction=SLOT_FRACTION,
            stop_pct=HARD_STOP * 100, target_pct=TARGET_PCT * 100, max_hold_hours=MAX_HOURS,
            max_gain_per_winning_trade_pct_of_book=round(SLOT_FRACTION * TARGET_PCT * 100, 2),
            started=state["started"], done_bar=E.iso(newest), cycles=state["cycles"],
            model_failures=state.get("model_failures", 0), open_positions=list(state["pos"]),
            closed_trades=sum(1 for x in state["log"] if x["side"] == "SELL"),
            compared_to=originals_snapshot(),
            comparison_note="the two rule books are read only, never written, and their returns are the baseline",
            label=LABEL, honest_note=HONEST_NOTE,
            decided_by="the model", limits_enforced_by="code",
            isolated="not in combined_equity, BOOK_FILES, the guard or the learner"), indent=1)

    out = dict(dry=dry, bar=E.iso(newest), days_left=days_left, model_error=err, decision=decision,
               forced=forced, actions=actions, equity=round(equity(state, state["last"] or px), 4),
               slot_size_usd=round(slot_usd(eq_now), 0), open_positions=list(state["pos"]), prompt=user)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(run_once(dry="--dry" in sys.argv))

"""The bet book: a deliberately reckless 30-day paper gamble, decided by a language model.

Owner's instruction, 20 Dec 2026, relayed by main: 100 USD reference, 30 days from the first
bar, target 1,000, no floor, no daily loss cap. Two slots of 50% each. One model call per
hourly cycle, and the model decides: enter one symbol, enter two, or stay flat; when a
position is open it decides hold or exit.

What the model cannot touch, because it is enforced here in code:
  * hard stop 8% below the fill, target 16% above it, maximum hold 48 hours
  * two slots, 50% of equity each
  * the cost model: 0.1% fee each side, 0.1% slippage, plus the same market-impact term the
    measured books use (engine.slip_for), so a result here is comparable in kind
  * the book itself: no floor, no daily cap, no learned gate, no panel veto

ISOLATION. This book keeps its own state (data/bet_state.json), its own summary
(data/bet_summary.json) and its own log (data/bet_log.jsonl). It is not in engine.BOOK_FILES,
so it never reaches portfolio_guard.json, combined_equity or the learner. tests/test_bet.py
asserts that. Its return must never be quoted as evidence that anything works: it is a gamble,
and the card says so.

Run: python bet.py --once            one cycle (uses the newest closed bar)
     python bet.py --once --dry      build the snapshot and the prompt, call the model, print
                                     the decision, write nothing and place nothing
"""
import json
import os
import sys
import time
import urllib.request
import datetime as dt

import engine as E

D = E.D
STATE = "bet_state.json"
SUMMARY = "bet_summary.json"
LOG = "bet_log.jsonl"

REFERENCE = 100.0
TARGET = 1000.0
DAYS = 30
SLOTS = 2
SLOT_FRACTION = 0.50          # of equity per slot, so two filled slots deploy the whole book
HARD_STOP = 0.08
TARGET_PCT = 0.16
MAX_HOURS = 48
CANDIDATES = 10               # the model sees the ten strongest candidates, not 74 rows
LOOKBACK = 12
VOL_MULT = 1.5                # stricter than the measured book's 1.2: fewer, bigger bets

MODEL_BASE = os.environ.get("BET_MODEL_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
MODEL_NAME = os.environ.get("BET_MODEL_NAME", "gemini-3.5-flash-lite")
MODEL_KEY = os.environ.get("BET_MODEL_API_KEY", "")
MODEL_TIMEOUT = 45


# --------------------------------------------------------------------- the prompt
SYSTEM_PROMPT = """You are the only decision maker for a paper bet that is meant to be reckless.

This is not advice and no real money is involved. A book of 100 dollars is trying to reach
1000 dollars in 30 days. It is expected to reach zero far more often than it reaches the
target. Your job is to give it the best honest chance, not to look careful.

Rules you cannot change, all enforced in code after you answer:
- two slots, each 50% of the book's current equity
- hard stop 8% below the entry, target 16% above it, maximum hold 48 hours
- costs: 0.1% fee each side, 0.1% slippage, plus market impact
- one position per symbol, spot, long only

You decide only this:
- with no open position: enter one symbol, enter two symbols, or stay flat
- with an open position: hold it, or exit it early

Decide only from the snapshot given. Prefer symbols where a breakout has volume behind it and
the spread is tight enough that the round trip does not eat the move. Say plainly when nothing
is worth taking: staying flat is a valid answer and costs nothing.

Answer with JSON only, no prose around it:
{"action": "flat" | "enter" | "hold" | "exit",
 "symbols": ["SYMBOL-USDT", ...],
 "reason": "one to three plain sentences, naming the evidence you used"}"""


def snapshot(candles_by_coin, now_t):
    """The ten strongest candidates, from closed bars only, as the model will see them."""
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
        # A spread estimate from the bar itself: the high-low range is the only spread proxy
        # available without a book, so it is labelled as a range, never as a spread.
        rng = (b["h"] - b["l"]) / b["c"] * 100 if b["c"] else 0.0
        breakout = b["c"] > hi
        rows.append(dict(symbol=coin, last=round(b["c"], 8), ret_1bar_pct=round(ret1, 2),
                         ret_24bar_pct=round(ret24, 2), rel_volume=round(relvol, 2),
                         bar_range_pct=round(rng, 2), above_12bar_high=bool(breakout),
                         distance_to_12bar_high_pct=round((b["c"] / hi - 1) * 100, 2),
                         turnover_usd_24h=round(sum(x["v"] * x["c"] for x in bars[-24:]), 0)))
    rows.sort(key=lambda r: (r["above_12bar_high"], r["rel_volume"], r["ret_24bar_pct"]), reverse=True)
    return rows[:CANDIDATES]


def build_prompt(state, rows, now_t, days_left):
    eq = equity(state, state.get("last") or {})
    pos = [dict(symbol=c, entry=round(p["entry"], 8), hours_held=round((now_t - p["t"]) / 3600000.0, 1),
                pnl_pct=round((state["last"].get(c, p["entry"]) / p["entry"] - 1) * 100, 2),
                stop=round(p["entry"] * (1 - HARD_STOP), 8), target=round(p["entry"] * (1 + TARGET_PCT), 8))
           for c, p in state["pos"].items()]
    body = {
        "book_equity_usd": round(eq, 2),
        "reference_usd": REFERENCE,
        "target_usd": TARGET,
        "days_left": days_left,
        "slots": {"count": SLOTS, "fraction_of_equity_each": SLOT_FRACTION},
        "open_positions": pos,
        "candidates": rows,
        "note": "bar_range_pct is the bar's high-low range as a percent of its close, used as a spread proxy; there is no order book here.",
    }
    return "Snapshot (JSON):\n" + json.dumps(body, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------- the model
def call_model(system, user):
    """One call. Returns (text, error). No retries: a failed call means no trade this hour."""
    if not MODEL_KEY:
        return None, "BET_MODEL_API_KEY is not set"
    payload = json.dumps({
        "model": MODEL_NAME,
        "temperature": 0.2,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode()
    req = urllib.request.Request(MODEL_BASE.rstrip("/") + "/chat/completions", data=payload,
                                 headers={"Authorization": "Bearer " + MODEL_KEY,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=MODEL_TIMEOUT) as r:
            j = json.loads(r.read().decode())
        return (j["choices"][0]["message"]["content"] or "").strip(), None
    except Exception as ex:  # noqa: BLE001
        return None, str(ex)[:200]


def parse_decision(text):
    """Strict, forgiving of formatting only. Anything unrecognised means flat, never a trade."""
    if not text:
        return dict(action="flat", symbols=[], reason="no model answer"), "empty"
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):]
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < 0:
        return dict(action="flat", symbols=[], reason="unparseable model answer"), "unparseable"
    try:
        j = json.loads(raw[start:end + 1])
    except Exception:  # noqa: BLE001
        return dict(action="flat", symbols=[], reason="unparseable model answer"), "unparseable"
    action = str(j.get("action", "flat")).lower()
    if action not in ("flat", "enter", "hold", "exit"):
        action = "flat"
    syms = j.get("symbols") or []
    if isinstance(syms, str):
        syms = [syms]
    syms = [str(s).upper() for s in syms][:SLOTS]
    return dict(action=action, symbols=syms, reason=str(j.get("reason", ""))[:600]), None


# --------------------------------------------------------------------- the book
def equity(state, px):
    return state["cash"] + sum(p["qty"] * px.get(c, p["entry"]) for c, p in state["pos"].items())


def load_state(now_t):
    p = os.path.join(D, STATE)
    if os.path.exists(p):
        return json.load(open(p))
    return dict(cash=REFERENCE, pos={}, last={}, log=[], pending={}, started=E.iso(now_t),
                done_t=None, peak=REFERENCE, curve=[], model_failures=0, cycles=0)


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


def run_once(dry=False):
    if not MODEL_KEY:
        # No key means no cycle at all, not a flat cycle: the 30-day clock must not start, and
        # an empty answer must never be recorded as the model choosing to stay out.
        print("BET_MODEL_API_KEY is not set: no cycle, nothing written")
        return 1
    candles_by_coin = E.fetch_all(E.COINS)
    if not candles_by_coin:
        print("no candles")
        return 1
    newest = max(b["t"] for bars in candles_by_coin.values() for b in bars)
    state = load_state(newest)
    if state.get("done_t") == newest and not dry:
        # One cycle per closed bar. A manual run, a retry or a second scheduler in the same hour
        # must never trade the same bar twice.
        print("bar %s already processed" % E.iso(newest))
        return 0
    days_left = max(0, DAYS - int((newest - int(dt.datetime.strptime(state["started"], "%Y-%m-%d %H:%M")
                                                        .replace(tzinfo=dt.timezone.utc).timestamp() * 1000)) / 86400000))
    px = {c: bars[-1]["c"] for c, bars in candles_by_coin.items() if bars}

    # 1) code-side protection first, before the model is asked anything: a stop, a target or
    #    a max hold is not the model's decision and never waits for one.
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

    rows = snapshot(candles_by_coin, newest)
    user = build_prompt(state, rows, newest, days_left)
    text, err = call_model(SYSTEM_PROMPT, user)
    decision, perr = parse_decision(text)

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
            fh.write(json.dumps(dict(
                ts=E.iso(newest), bar=newest, prompt=user, system=SYSTEM_PROMPT,
                model=MODEL_NAME, model_error=err, raw=text, parse_error=perr,
                decision=decision, actions=actions, equity=round(eq, 4),
                cash=round(state["cash"], 4), open_positions=list(state["pos"])), ensure_ascii=False) + "\n")
        E.write_json(os.path.join(D, SUMMARY), dict(
            equity=round(eq, 4), reference=REFERENCE, target=TARGET, multiple=round(eq / REFERENCE, 4),
            started=state["started"], done_t=newest, days_left=days_left, cycles=state["cycles"],
            model_failures=state.get("model_failures", 0), open_positions=list(state["pos"]),
            closed_trades=sum(1 for x in state["log"] if x["side"] == "SELL"),
            label="رهان — هدفه 10× في 30 يوم",
            honest_note="هذا الكتاب gamble مقصود: المتوقع أن يصل للصفر أكتر بكتير من وصوله للهدف.",
            isolated="not in combined_equity, BOOK_FILES, the guard or the learner"), indent=1)

    out = dict(dry=dry, bar=E.iso(newest), days_left=days_left, model_error=err,
               decision=decision, forced=forced, actions=actions,
               equity=round(equity(state, state["last"] or px), 4),
               open_positions=list(state["pos"]), prompt=user)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    dry = "--dry" in sys.argv
    sys.exit(run_once(dry=dry))

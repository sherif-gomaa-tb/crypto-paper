"""Paper trading engine. PAPER ONLY: no keys, no orders, public prices only.
Reads closed 1h candles from OKX (public), simulates long-only spot trades,
keeps state in data/*.json. Safe to run any number of times (idempotent)."""
import json, os, sys, time, urllib.request, urllib.parse, datetime as dt

ORIG_COINS = ["DOGE-USDT", "PEPE-USDT", "BONK-USDT"]   # the original 3: kept always, used for the "hold the original 3" benchmark
START_CASH = 10000.0       # paper money (restarted at 10,000 on Dec 3; the old 15 USD books are archived in data/archive_15usd)
MAX_PART = 0.005           # realism guard: one order is at most 0.5% of the coin's 24h turnover
IMPACT = 0.5               # extra slippage = IMPACT x (order size / 24h turnover)
FEE = 0.001                # 0.1% per side (spot taker)
SLIP = 0.001               # 0.1% worse fill on every market fill
# Position sizing is per book now: SIZE_MAIN / SIZE_SMALL below, chosen from that book's own equity and closed-trade count.
DAILY_CAP = 20             # max new entries per UTC day (a ceiling, signals still decide)
LOOKBACK = 12              # breakout window, hours (was 24; loosened Dec 3 at the owner's request)
VOL_MULT = 1.2             # (was 1.5; loosened Dec 3 at the owner's request)
HARD_STOP = 0.03          # best honest cell of the stop-distance study, 06 Dec 03:08 Cairo
TRAIL = 0.03              # set equal to the hard stop: a trail wider than the stop makes the stop unreachable (same value, so both bind)
MAX_HOURS = 48
TRAIL_ARM = 0.0           # 0 = the trail runs from the entry price (live). Set to e.g. 0.015 in a replay to arm the trail only
                          # after the position is that far up; replay-only, never set in the live books without written approval
MAX_DRAWDOWN = 0.20        # engine halts itself at -20% from peak
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def _universe():
    """Coin list written by universe.py (top liquid OKX spot USDT pairs). Falls back to the original 3."""
    try: return json.load(open(os.path.join(D, "universe.json")))["coins"]
    except Exception: return list(ORIG_COINS)
COINS = _universe()

# --- portfolio guard (owner's executive-manager directive, Dec 6 2026) ---
# If combined equity of the four books is at or below FLOOR, stop opening new positions in every book. It is latched:
# a bounce back above FLOOR does not resume. Resume only by deleting data/entry_halt.json on explicit instruction.
# Open positions are never force-closed and keep their own exit rules. Checked at the start of the engine run and after
# the gated books (so a trigger can lag by up to one hourly run).
GUARD_BASELINE = 38036.26
GUARD_FLOOR = 32330.82      # -15% from baseline
GUARD_TARGET = 45643.51     # +20% by Dec 31
HALT_FILE = "entry_halt.json"
BOOK_FILES = ("state.json", "dip_state.json", "state_g.json", "dip_g_state.json")
def entries_blocked():
    return os.path.exists(os.path.join(D, HALT_FILE))
def epoch_envelope():
    """The epoch books' own envelope, summed from their state files: the reference and the floor those books
    actually run on. This exists so the guard report can state the current numbers instead of the previous
    epoch's; the combined guard itself never applies to a book that carries its own epoch."""
    ref = fl = 0.0
    books = []
    for f in EPOCH_BOOKS:
        try:
            st = json.load(open(os.path.join(D, f)))
        except Exception:  # noqa: BLE001
            continue
        e = st.get("epoch") or {}
        if not e.get("started_at"): continue
        r = float(e.get("reference") or 0); f2 = float(e.get("floor") or 0)
        ref += r; fl += f2
        books.append(dict(book=f, reference=r, floor=f2))
    return dict(reference_total=round(ref, 2), floor_total=round(fl, 2), books=books,
                note="The epoch books' own envelope, summed from their state files: 50 USD reference and a 42.50 floor "
                     "per book, 100 and 85 across the two. The combined guard does not apply to these books; each one "
                     "stops itself at its own floor.")

def portfolio_guard():
    try:
        tot = 0.0
        alltot = 0.0
        counted = []
        for f in BOOK_FILES:
            st = json.load(open(os.path.join(D, f)))
            eq = st["cash"] + sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items())
            alltot += eq
            # A book on its own epoch (19 Dec 2026) carries its own floor (EPOCH_FLOOR) instead of the combined guard.
            if (st.get("epoch") or {}).get("started_at"): continue
            counted.append(f)
            tot += eq
        now = iso(int(time.time() * 1000))
        if not counted or tot <= 0:
            # No money left in a book that still uses the combined guard: it has nothing to protect and must not latch
            # a system-wide halt over the epoch books. combined_equity stays the truth across every book; guard_equity is
            # the part this guard actually covers.
            write_json(os.path.join(D, "portfolio_guard.json"),
                       dict(updated=now, combined_equity=round(alltot, 2), guard_equity=round(tot, 2),
                            epoch=epoch_envelope(),
                            previous_epoch=dict(baseline=GUARD_BASELINE, floor=GUARD_FLOOR, target=GUARD_TARGET,
                                                note="The four-book guard envelope from before the 19 Dec 2026 epoch: baseline 38,036.26, "
                                                     "floor 32,330.82 (-15%), target 45,643.51 (+20%). Kept for the record only. It describes "
                                                     "the previous epoch and must not be read as progress on the current books."),
                            paused=entries_blocked(), entry_halt=(json.load(open(os.path.join(D, HALT_FILE))) if entries_blocked() else None),
                            books=counted,
                            note="The combined guard covers only books without their own epoch. No money is held in those, so it is dormant; "
                                 "the epoch books use their own per-book floor, stated under epoch. combined_equity is every book; guard_equity "
                                 "is the part this guard covers."), indent=1)
            return tot
        if tot <= GUARD_FLOOR and not entries_blocked():
            write_json(os.path.join(D, HALT_FILE),
                       dict(latched=True, triggered=now, equity_at_trigger=round(tot, 2), floor=GUARD_FLOOR, baseline=GUARD_BASELINE,
                            note="New entries stopped in all books. Open positions keep their own rules. Resume only on explicit instruction (delete this file)."),
                       indent=1)
            print("PORTFOLIO GUARD TRIGGERED: combined equity", round(tot, 2), "<=", GUARD_FLOOR)
        halt = json.load(open(os.path.join(D, HALT_FILE))) if entries_blocked() else None
        write_json(os.path.join(D, "portfolio_guard.json"),
                   dict(updated=now, combined_equity=round(alltot, 2), guard_equity=round(tot, 2),
                        baseline=GUARD_BASELINE, floor=GUARD_FLOOR, target=GUARD_TARGET,
                        gap_to_target=round(GUARD_TARGET - tot, 2), room_above_floor=round(tot - GUARD_FLOOR, 2),
                        paused=halt is not None, entry_halt=halt, books=counted), indent=1)
        return tot
    except Exception as ex:
        print("portfolio_guard skipped:", ex)
        return None
# ---- sizing tiers and the 11 Dec edge gate -------------------------------------------------------------------
# Executive manager's rulings, relayed by main 06 Dec 02:48 and 03:00 Cairo. Both live books (breakout, gated breakout),
# each on its own book equity: 14% per position, max 6 concurrent, 84% deployment cap. A book with fewer than 25 closed
# trades is not stopped, it is capped at 10% per position, max 8 names, at or below 80% deployed (per-name risk 0.3% of
# book at a 3% stop, eight together 2.4%). On 11 Dec 23:59 Cairo: n >= 25 and expectancy <= 0 stops that book (latched,
# no new entries, open positions run to their own exits); n >= 25 and expectancy > 0 goes to 14% / max 6.
# The gate uses the RECORDED pnl as-is. That pnl already has the fee and the slippage taken out, so no second 0.2% is
# subtracted; the manager's words: subtracting it again would stop a break-even book, which is the opposite of a gate.
SIZE_MAIN = dict(alloc=0.14, max_pos=6, deploy=0.84)
SIZE_SMALL = dict(alloc=0.10, max_pos=8, deploy=0.80)   # reshaped 06 Dec 03:00 Cairo: max 8 names, 80% deployed, still the cautious tier
GATE_MIN_TRADES = 25
GATE_COST = 0.002
GATE_AT_MS = int(dt.datetime(2026, 12, 11, 21, 59, tzinfo=dt.timezone.utc).timestamp() * 1000)   # 23:59 Cairo (UTC+2)
CAPITAL_FILE = "capital_transfer.json"
# ---- epoch (19 Dec 2026, the owner's instruction relayed by main) --------------------------------------------
# Both live books start a new epoch at a 50 USD reference, so the page shows 100 across the two of them. The envelope
# keeps V16's exact ratios: max order 14% of the reference, floor 85%, daily realized loss cap 6.67%. The balance counts
# this epoch only; the full trade log stays in the book for the learner and is never deleted or archived away.
EPOCH_REFERENCE = 50.0
EPOCH_FLOOR = 42.50                 # 85% of the reference
DAILY_LOSS_CAP = 3.33               # 6.67% of the reference, Cairo day, realized after fees and slippage
EPOCH_FILE = "epoch_50.json"
EPOCH_BOOKS = ("state.json", "state_g.json")
CAIRO = dt.timezone(dt.timedelta(hours=2))

def closed_trades(st):
    return [x for x in st["log"] if x["side"] == "SELL"]

def epoch_of(st):
    return st.get("epoch") or {}

def epoch_start(st):
    """The epoch's timeline marker, in the same "YYYY-MM-DD HH:MM" UTC form the trade log uses. None = no epoch."""
    return epoch_of(st).get("started_at")

def epoch_reference(st):
    return float(epoch_of(st).get("reference") or st.get("start_cash") or START_CASH)

DUST_FRACTION = 0.001   # the dust floor was written as 0.1% of the book it was protecting

def dust_floor(st):
    """Smallest order this book will book: 0.1% of its own epoch reference, so it can never again be a
    constant from a previous scale. It was 0.1% of the 10,000 USD start (= 10 USD) and that floor silently
    swallowed every entry of a 50 USD book, where 10% sizing is a 5 USD order. At the 50 USD epoch reference
    the floor is 0.05 USD. A book with no epoch keeps the old 0.1% of START_CASH."""
    try:
        ref = epoch_of(st).get("reference")
    except Exception:  # noqa: BLE001
        ref = None
    base = float(ref) if ref else START_CASH
    return base * DUST_FRACTION

def epoch_closed_trades(st):
    """Closed trades booked at or after the epoch marker. Without an epoch this is the whole log, as before.
    Only the balance and the gate are filtered by this; the learner reads closed_trades() and sees everything."""
    rows = closed_trades(st)
    start = epoch_start(st)
    if not start: return rows
    return [x for x in rows if (x.get("time") or "") >= start]

def cairo_day(ms=None):
    ms = int(time.time() * 1000) if ms is None else ms
    return dt.datetime.fromtimestamp(ms / 1000, CAIRO).strftime("%Y-%m-%d")

def trade_ms(x):
    try:
        return int(dt.datetime.strptime(x.get("time") or "", "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    except Exception:
        return None

def daily_realized(st, now_ms=None):
    """Realized pnl of this epoch's trades that closed today (Cairo day). pnl is already net of fees and slippage."""
    day = cairo_day(now_ms)
    tot = 0.0
    for x in epoch_closed_trades(st):
        ms = trade_ms(x)
        if ms is None or cairo_day(ms) != day: continue
        tot += float(x.get("pnl") or 0)
    return round(tot, 6)

def edge_stats(st):
    """Expectancy per closed trade = mean(realized pnl / entry notional).
    The recorded pnl already has the 0.1% fee each side and the 0.1% slippage each side taken out, so the round trip is
    inside this number and the gate uses it unchanged. extra_0p2_not_used exists only so nobody re-adds the 0.2% later:
    it is the number you would get by subtracting it a second time, and it is NOT the gate."""
    vals = []
    for x in epoch_closed_trades(st):
        gross = x.get("qty", 0) * x.get("price", 0)          # exit notional actually booked
        if x.get("pnl") is None or gross <= 0: continue
        notional = (gross * (1 - FEE) - x["pnl"]) / (1 + FEE)   # exact entry notional, rebuilt from the booked pnl
        if notional > 0: vals.append(x["pnl"] / notional)
    n = len(epoch_closed_trades(st))
    m = (sum(vals) / len(vals)) if vals else None
    return dict(n=n, expectancy=(round(m, 6) if m is not None else None),
                formula="mean(realized pnl / entry notional); pnl already net of fees and slippage; no extra 0.2% subtracted",
                extra_0p2_not_used=(round(m - GATE_COST, 6) if m is not None else None))

def book_rule(st, now_ms=None):
    """Sizing in force for this book right now, from the book's own equity and its own closed trades. Pure: no writes."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    e = edge_stats(st)
    edge = st.get("edge_halt") or {}
    override = edge.get("override") or None   # owner's explicit override, 28 Dec 2026 (relayed by main): the edge gate keeps
                                              # being evaluated and recorded, but it does not stop entries while this is present
    if (st.get("floor_halt") or {}).get("latched"):
        return dict(tier="stopped_floor", alloc=0.0, max_pos=0, deploy=0.0, **e)
    daily = st.get("daily_loss_halt") or {}
    if daily.get("latched") and daily.get("date") == cairo_day(now_ms):
        return dict(tier="stopped_daily_loss", alloc=0.0, max_pos=0, deploy=0.0, **e)
    if edge.get("latched") and not override:
        return dict(tier="stopped_edge_gate", alloc=0.0, max_pos=0, deploy=0.0, **e)
    if e["n"] < GATE_MIN_TRADES:
        return dict(tier="under_25_capped", **SIZE_SMALL, **e)
    if override:
        return dict(tier="main_14_6", override=True, **SIZE_MAIN, **e)
    if (e["expectancy"] or 0) > 0:
        return dict(tier="main_14_6", **SIZE_MAIN, **e)
    if now_ms >= GATE_AT_MS:
        return dict(tier="stopped_edge_gate", alloc=0.0, max_pos=0, deploy=0.0, **e)
    return dict(tier="under_25_capped", **SIZE_SMALL, **e)

def apply_edge_gate(st, now_ms=None):
    """Evaluate the 11 Dec gate and latch a stop in this book's own state. Writes only once the gate date has passed."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if now_ms < GATE_AT_MS: return st.get("edge_halt")
    e = edge_stats(st)
    if e["n"] < GATE_MIN_TRADES: return st.get("edge_halt")
    cur = st.get("edge_halt") or {}
    if cur.get("override"): return cur        # owner's override in force: never re-latch
    if cur.get("latched"): return cur
    eq = equity(st, st["last"]) if st["last"] else START_CASH
    if (e["expectancy"] or 0) <= 0:
        st["edge_halt"] = dict(latched=True, evaluated=iso(now_ms), equity=round(eq, 2), n_closed=e["n"],
                               expectancy=e["expectancy"], formula=e["formula"], extra_0p2_not_used=e["extra_0p2_not_used"],
                               note="Edge gate 11 Dec: expectancy at or below zero in this book. No new entries. Open positions run to their own exits. Resume only on explicit instruction.")
        print("EDGE GATE STOP:", st["edge_halt"])
    else:
        st["edge_halt"] = dict(latched=False, evaluated=iso(now_ms), equity=round(eq, 2), n_closed=e["n"],
                               expectancy=e["expectancy"], formula=e["formula"], extra_0p2_not_used=e["extra_0p2_not_used"],
                               note="Edge gate 11 Dec passed: 14% per position, max 6 concurrent.")
    return st["edge_halt"]

def apply_daily_loss_cap(st, now_ms=None):
    """Daily realized loss cap, per book. Latches for the rest of the Cairo day when the epoch's realized pnl for today
    reaches -DAILY_LOSS_CAP; unlatches by itself when the Cairo date turns over. Open positions keep their own exits."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    day = cairo_day(now_ms)
    cur = st.get("daily_loss_halt") or {}
    if cur.get("latched") and cur.get("date") == day:
        cur["realized"] = daily_realized(st, now_ms)
        return cur
    realized = daily_realized(st, now_ms)
    if realized <= -DAILY_LOSS_CAP:
        st["daily_loss_halt"] = dict(latched=True, date=day, realized=realized, cap=DAILY_LOSS_CAP,
                                     latched_at=iso(now_ms),
                                     note="Daily realized loss cap reached in this book: no new entries for the rest of the Cairo day. It unlatches by itself when the Cairo date turns over. Open positions keep their own exits.")
        print("DAILY LOSS CAP:", st["daily_loss_halt"])
        return st["daily_loss_halt"]
    st["daily_loss_halt"] = dict(latched=False, date=day, realized=realized, cap=DAILY_LOSS_CAP,
                                 note="Under the daily realized loss cap for this Cairo day.")
    return st["daily_loss_halt"]

def apply_floor(st, now_ms=None):
    """Per-book floor, replacing the old system-wide guard for a book that has an epoch marker. Latched: a bounce back
    above the floor does not resume; resume only on explicit instruction."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if not epoch_of(st): return st.get("floor_halt")
    eq = equity(st, st["last"]) if st.get("last") else epoch_reference(st)
    cur = st.get("floor_halt") or {}
    if cur.get("latched"): return cur
    if eq <= EPOCH_FLOOR:
        st["floor_halt"] = dict(latched=True, evaluated=iso(now_ms), equity=round(eq, 4), floor=EPOCH_FLOOR,
                                reference=epoch_reference(st),
                                note="Floor reached in this book: no new entries. Open positions run to their own exits. Resume only on explicit instruction.")
        print("FLOOR:", st["floor_halt"])
        return st["floor_halt"]
    st["floor_halt"] = dict(latched=False, evaluated=iso(now_ms), equity=round(eq, 4), floor=EPOCH_FLOOR,
                            reference=epoch_reference(st), note="Above the floor.")
    return st["floor_halt"]

def normalize_epoch_metadata(st, now_ms=None):
    """Bookkeeping honesty after the epoch restart: the start marker a reader sees is the epoch start, and the old
    start stays on the record as history (started_first, and epoch.previous_started). Runs every write cycle and is
    idempotent: once started == epoch.started_at it does nothing. No trading value is touched."""
    e = st.get("epoch") or {}
    start = e.get("started_at")
    if not start: return st
    if st.get("started") != start:
        if not st.get("started_first"): st["started_first"] = st.get("started")
        if not e.get("previous_started"): e["previous_started"] = st.get("started")
        st["epoch"] = e
        st["started"] = start
    return st

def annotate_capital_transfer():
    """The 6 Dec capital move stays on the record with all of its numbers, but it is marked as describing the epoch
    before 19 Dec so no reader mistakes its 38,036.26 baseline for the current one. One-time and idempotent."""
    path = os.path.join(D, CAPITAL_FILE)
    if not os.path.exists(path): return None
    rec = load(CAPITAL_FILE, None) or {}
    if rec.get("epoch_status"): return rec
    rec["epoch_status"] = "historical"
    rec["epoch_note"] = ("This file describes the capital move of %s, which belongs to the previous epoch. "
                         "Since 19 Dec 2026 both live books run a new epoch at a 50 USD reference each "
                         "(see data/epoch_50.json and each book's epoch block); the baseline and target below are "
                         "kept only as history and are not current state." % rec.get("date"))
    rec["current_reference"] = dict(per_book=EPOCH_REFERENCE, total=EPOCH_REFERENCE * len(EPOCH_BOOKS), epoch_file=EPOCH_FILE)
    save(CAPITAL_FILE, rec)
    print("capital_transfer.json marked as previous epoch")
    return rec

def apply_epoch_50():
    """One-time and idempotent (marker: data/epoch_50.json). Starts both live books on a fresh 50 USD epoch: the balance
    becomes the reference, the gate and the daily cap start from zero, and the whole trade log is kept untouched so the
    learner still sees every historical trade. Refuses to run if a book holds an open position."""
    path = os.path.join(D, EPOCH_FILE)
    if os.path.exists(path): return None
    started = iso(int(time.time() * 1000))
    done = {}
    for name in EPOCH_BOOKS:
        st = load(name, None)
        if st is None or st.get("epoch"): continue
        if st.get("pos"):
            raise SystemExit("epoch restart refused: %s holds open positions %s" % (name, list(st["pos"])))
        before = dict(cash=round(float(st.get("cash") or 0), 4),
                      equity=round(equity(st, st["last"]), 4) if st.get("last") else round(float(st.get("cash") or 0), 4),
                      start_cash=st.get("start_cash"), closed_trades=len(closed_trades(st)),
                      edge_halt_latched=bool((st.get("edge_halt") or {}).get("latched")))
        st["epoch"] = dict(started_at=started, reference=EPOCH_REFERENCE, floor=EPOCH_FLOOR, daily_loss_cap=DAILY_LOSS_CAP,
                           note="Epoch 19 Dec 2026 (owner's instruction via main): a fresh book at a 50 USD reference. The balance counts this epoch only. The full log stays for the learner.")
        st["cash"] = EPOCH_REFERENCE
        st["start_cash"] = EPOCH_REFERENCE
        st["pace_start_cash"] = EPOCH_REFERENCE
        st["peak_equity"] = EPOCH_REFERENCE
        st["curve"] = []
        st["pending"] = {}
        st["halted"] = False
        st["started_first"] = st.get("started_first") or st.get("started")
        st["started"] = started
        st["bench_start"] = dict(st.get("last") or {})
        st["bench_all"] = dict(st.get("last") or {})
        st["edge_halt"] = dict(latched=False, evaluated=started, equity=EPOCH_REFERENCE, n_closed=0, expectancy=None,
                               formula="mean(realized pnl / entry notional); pnl already net of fees and slippage; no extra 0.2% subtracted",
                               note="Epoch reset 19 Dec 2026: the gate measures this epoch only (0 closed trades so far).")
        st["daily_loss_halt"] = dict(latched=False, date=cairo_day(), realized=0.0, cap=DAILY_LOSS_CAP,
                                      note="Under the daily realized loss cap for this Cairo day.")
        st["floor_halt"] = dict(latched=False, evaluated=started, equity=EPOCH_REFERENCE, floor=EPOCH_FLOOR,
                                reference=EPOCH_REFERENCE, note="Above the floor.")
        st.setdefault("capital_events", []).append(dict(date=started, action="epoch_start", amount=EPOCH_REFERENCE,
                                                       cash_before=before["cash"], equity_before=before["equity"],
                                                       note="New epoch at a 50 USD reference. The old balance and its realized pnl stay in the log for the learner and are not counted in this book's balance."))
        save(name, st)
        done[name] = before
    write_json(path, dict(started=started, reference=EPOCH_REFERENCE, floor=EPOCH_FLOOR, daily_loss_cap=DAILY_LOSS_CAP,
                          books=done,
                          note="One-time epoch marker for the two live books (19 Dec 2026). Balance and gate count this epoch only; the log keeps everything for the learner."),
               indent=1)
    print("EPOCH START:", done)
    return done

def apply_capital_transfer():
    """One-time, idempotent. Moves the idle cash of the two stopped dip books into the two live books, split in
    proportion to the live books' equity at the moment of the transfer, and records it in every state file and in
    data/capital_transfer.json so it is visible and reversible. The system baseline (38,036.26) and the target
    (45,643.51) stay on the total; each receiving book gets a new pacing baseline (pace_start_cash).
    A book that receives nothing keeps its own history untouched."""
    try:
        if os.path.exists(os.path.join(D, CAPITAL_FILE)): return None
        names = ("state.json", "state_g.json", "dip_state.json", "dip_g_state.json")
        if not all(os.path.exists(os.path.join(D, n)) for n in names): return None
        books = {n: json.load(open(os.path.join(D, n))) for n in names}
        live, idle = ["state.json", "state_g.json"], ["dip_state.json", "dip_g_state.json"]
        def eq(st): return st["cash"] + sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items())
        if any(books[n]["pos"] for n in idle):
            print("capital transfer skipped: a dip book still has an open position"); return None
        pot = sum(books[n]["cash"] for n in idle)
        before = {n: eq(books[n]) for n in names}
        tot_live = sum(before[n] for n in live)
        now = iso(int(time.time() * 1000))
        moves = {n: round(pot * (before[n] / tot_live), 4) if tot_live > 0 else round(pot / len(live), 4) for n in live}
        for n in idle:
            cash_out = books[n]["cash"]; books[n]["cash"] = 0.0
            books[n].setdefault("capital_events", []).append(dict(date=now, action="transfer_out", amount=round(cash_out, 4),
                to_books=live, equity_after=0.0,
                note="Idle cash moved to the live books. Entries in this book stay stopped and its loss history is intact."))
            save(n, books[n])
        for n in live:
            books[n]["cash"] = round(books[n]["cash"] + moves[n], 4)
            books[n]["pace_start_cash"] = round(eq(books[n]), 4)
            books[n].setdefault("capital_events", []).append(dict(date=now, action="transfer_in", amount=moves[n],
                from_books=idle, cash_before=round(before[n] - sum(p["qty"] * books[n]["last"].get(c, p["entry"]) for c, p in books[n]["pos"].items()), 4),
                equity_before=round(before[n], 4), pace_start_cash=books[n]["pace_start_cash"],
                note="Pacing baseline reset to post-transfer equity. The system baseline stays on the total."))
            save(n, books[n])
        rec = dict(date=now, pot=round(pot, 4), split=moves, equity_before={n: round(before[n], 4) for n in names},
                   equity_after={n: round(eq(books[n]), 4) for n in names},
                   total_before=round(sum(before.values()), 4), total_after=round(sum(eq(books[n]) for n in names), 4),
                   baseline=GUARD_BASELINE, target=GUARD_TARGET,
                   reverse="To undo: move the two amounts back to the dip books, set halted to false in BOTH dip state files (the zero-equity halt is latched and nothing in the code ever clears it, so restoring the cash alone leaves both books halted for good), then delete this file. Each state file keeps its capital_events row.")
        save(CAPITAL_FILE, rec)
        print("CAPITAL TRANSFER:", json.dumps(rec))
        return rec
    except Exception as ex:
        print("capital transfer skipped:", ex); return None


def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paper-engine"}), timeout=20) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2)
    raise err

CACHE = "/tmp/okx_cache"
def cached_get(url, ttl=240, pause=0.12):
    """Public OKX GET with a short disk cache (shared by the steps of one workflow run) and a pause between
    live requests (OKX allows 20 requests / 2 s per IP; we stay near 8 / s)."""
    import hashlib
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest())
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < ttl:
        return json.load(open(p))
    time.sleep(pause)
    j = get(url)
    write_json(p, j)
    return j

def fetch_all(coins):
    """Hourly candles for each coin, in the given order. A coin that fails is skipped this run, never fatal."""
    out = {}
    for c in coins:
        try:
            bars = candles(c)
            if bars: out[c] = bars
        except Exception as ex:
            print("skip", c, ex)
    return out

def candles(inst, limit=100):
    j = cached_get("https://www.okx.com/api/v5/market/candles?" + urllib.parse.urlencode({"instId": inst, "bar": "1H", "limit": limit}))
    rows = [r for r in j["data"] if r[8] == "1"]  # confirmed (closed) only
    rows.sort(key=lambda r: int(r[0]))
    return [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]), v=float(r[5])) for r in rows]

LOG_SKIPS = True          # review.py turns this off for its what-if replays (they were writing 78k log lines per run)
GATED = False              # True only for the gated books (gated.py): skip an entry when the advisor panel says SELL
_PANEL = None
def panel_for(c):
    """Advisor panel action (BUY/SELL/HOLD) for a coin from the last finished UTC day (data/panel_now.json), or NA."""
    global _PANEL
    if _PANEL is None: _PANEL = load("panel_now.json", {}).get("panel", {})
    return _PANEL.get(c[:-5], {}).get("action", "NA")

_AVOID = None
def avoid(rule, c):
    """Do-not-repeat check. Uses ONLY patterns the user approved (data/learn/avoid.json, empty by default). Any error means no skip."""
    global _AVOID
    try:
        if _AVOID is None: _AVOID = load("learn/avoid.json", [])
        p = panel_for(c)
        for a in _AVOID:
            if a.get("panel") is None and a.get("coin") is None: continue
            if a.get("rule") in (None, rule) and a.get("panel") in (None, p) and a.get("coin") in (None, c):
                if LOG_SKIPS:
                    os.makedirs(os.path.join(D, "learn"), exist_ok=True)
                    open(os.path.join(D, "learn", "skipped.jsonl"), "a").write(json.dumps(dict(logged=iso(int(time.time() * 1000)), rule=rule, coin=c, pattern=a.get("id"), book=("gated" if GATED else "main"))) + "\n")
                return True
    except Exception:
        return False
    return False

def log_size_skip(coin, bar_t, spend, floor):
    """Record an entry dropped for being under the book's dust floor, next to the other skip reasons.
    A rejection that leaves no row is indistinguishable from no signal at all, which is exactly how a 10 USD
    floor swallowed every entry of a 50 USD book without a trace."""
    try:
        os.makedirs(os.path.join(D, "learn"), exist_ok=True)
        open(os.path.join(D, "learn", "skipped.jsonl"), "a").write(json.dumps(dict(
            logged=iso(int(time.time() * 1000)), rule="breakout", coin=coin, reason="under_size_floor",
            bar=iso(bar_t), spend=round(spend, 6), floor=round(floor, 6),
            book=("gated" if GATED else "main"))) + "\n")
    except Exception as ex:  # noqa: BLE001
        print("size skip log skipped:", ex)

def load(name, default):
    p = os.path.join(D, name)
    return json.load(open(p)) if os.path.exists(p) else default

def write_json(path, obj, indent=None):
    """Write atomically: a reader either sees the old file or the new one, never a half-written mix."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, ".%s.tmp%d" % (os.path.basename(path), os.getpid()))
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=indent)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def save(name, obj):
    os.makedirs(D, exist_ok=True)
    write_json(os.path.join(D, name), obj, indent=1)

def iso(ms): return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")

def liq(bars, t):
    """24h turnover in USDT from the last 24 hourly bars up to and including t (price x base volume)."""
    h = [x for x in bars if x["t"] <= t][-24:]
    return max(sum(x["v"] * x["c"] for x in h), 1.0)

def slip_for(notional, bars, t):
    return SLIP + IMPACT * notional / liq(bars, t)

def maybe_restart(state_names, summary_names, start):
    """One-time archive: if the saved book was started with a different paper amount, move it to data/archive_15usd
    so old and new results are never mixed. Safe to run any number of times."""
    import shutil
    st = load(state_names[0], None)
    if st is None or st.get("epoch") or st.get("start_cash") == start: return False
    arch = os.path.join(D, "archive_15usd"); os.makedirs(arch, exist_ok=True)
    for n in list(state_names) + list(summary_names):
        p = os.path.join(D, n)
        if os.path.exists(p): shutil.move(p, os.path.join(arch, n))
    open(os.path.join(arch, "README.txt"), "w").write("Old paper books that started with 15 USD (Dec 2-3, 2026). Archived when the paper money was raised to 10,000 USD. Not comparable with the new books.\n")
    print("archived old books:", state_names); return True

def entries_today(st, t):
    d = iso(t)[:10]
    start = epoch_start(st)
    rows = [x for x in st["log"] if x["side"] == "BUY" and x["time"][:10] == d and (not start or x["time"] >= start)]
    return sum(1 for x in rows) + len(st["pending"])

def equity(st, px):
    return st["cash"] + sum(p["qty"] * px[c] for c, p in st["pos"].items())

def guard_missing(st, px, t, cool=None):
    """Safety net (a bug fix, not a trading rule): an open position whose coin has had no price for 3 hours is closed at the
    last known price (normal fee, base slippage) with why="no_price_3h", so a position can never sit unmanaged."""
    seen = st.setdefault("seen", {})
    for c in px: seen[c] = t
    for c in list(st["pos"]):
        if c not in seen: seen[c] = t          # first time this code sees the position: the 3 hours start now
    for c, p in list(st["pos"].items()):
        if c in px or t - seen.get(c, t) < 3 * 3600000: continue
        lp = st["last"].get(c, p["entry"])
        sell = lp * (1 - SLIP); gross = p["qty"] * sell
        st["cash"] += gross * (1 - FEE)
        st["log"].append(dict(time=iso(t), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why="no_price_3h",
                              pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
        if cool is not None: cool[c] = t
        del st["pos"][c]

def step(st, series, t, allow_new=True):
    """Process the bar that closed at index time t for every coin. Decisions use bars <= t,
    entries fill at the NEXT bar open (handled when that bar is processed via pending).

    ORDERING GUARANTEE (main, 06 Dec 03:49 Cairo): a catch-up run must be indistinguishable from an on-time one.
    Every bar in `series` must be at or before t, and a later bar raises instead of being silently usable. run()
    passes a series truncated at t, so no price, high, low or volume from a later bar can reach a decision.
    allow_new is False for a bar older than the newest closed bar: it is still evaluated and its exits managed,
    but no new entry opens, because the advisor panel and the learn files are read at run time and are newer
    than that bar."""
    for _c, _bars in series.items():
        if _bars and _bars[-1]["t"] > t:
            raise SystemExit("bar-order violation: step(%s) given %s bar at %s" % (iso(t), _c, iso(_bars[-1]["t"])))
    rule = book_rule(st)
    px = {}
    for c, bars in series.items():
        b = next((x for x in bars if x["t"] == t), None)
        if not b: continue
        px[c] = b["c"]
        # 1) fill pending entry at this bar's open
        if c in st["pending"]:
            eq = equity(st, st["last"])
            if len(st["pos"]) >= rule["max_pos"] or entries_blocked(): del st["pending"][c]; continue
            held = sum(p["qty"] * st["last"].get(k, p["entry"]) for k, p in st["pos"].items())
            room = max(0.0, rule["deploy"] * eq - held)          # deployment cap for this book
            spend = min(st["cash"], rule["alloc"] * eq, room) / (1 + FEE)
            spend = min(spend, MAX_PART * liq(bars, b["t"]))      # realism guard for thin coins
            fill = b["o"] * (1 + slip_for(spend, bars, b["t"]))
            floor = dust_floor(st)
            if spend > floor:
                qty = spend / fill
                st["cash"] -= spend * (1 + FEE)
                st["pos"][c] = dict(qty=qty, entry=fill, t=b["t"], peak=fill)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="BUY", price=fill, qty=qty, fee=spend * FEE, why="breakout", panel=panel_for(c)))
            else:
                log_size_skip(c, b["t"], spend, floor)
            del st["pending"][c]
        # 2) manage open position on this bar
        p = st["pos"].get(c)
        if p and b["t"] > p["t"] - 1:
            exit_px = why = None
            if TRAIL_ARM and p["peak"] >= p["entry"] * (1 + TRAIL_ARM): p["armed"] = True
            stop = p["entry"] * (1 - HARD_STOP)
            if (not TRAIL_ARM) or p.get("armed"):
                stop = max(stop, p["peak"] * (1 - TRAIL))
            # the entry bar counts too: the entry filled at that bar's open, so a low after the open is a real trigger
            # and the fill belongs at the stop, not at the low and not at the next bar's open (main's approval, 06 Dec 03:02 Cairo)
            if b["t"] >= p["t"] and b["l"] <= stop:
                exit_px, why = (min(stop, b["o"]) if b["t"] > p["t"] else stop), "stop"
            elif b["t"] - p["t"] >= MAX_HOURS * 3600000:
                exit_px, why = b["c"], "time"
            p["peak"] = max(p["peak"], b["h"])
            if exit_px:
                sell = exit_px * (1 - slip_for(p["qty"] * exit_px, bars, b["t"]))
                gross = p["qty"] * sell
                st["cash"] += gross * (1 - FEE)
                st["log"].append(dict(time=iso(b["t"]), coin=c, side="SELL", price=sell, qty=p["qty"], fee=gross * FEE, why=why,
                                      pnl=gross * (1 - FEE) - p["qty"] * p["entry"] * (1 + FEE)))
                del st["pos"][c]
        # 3) look for a new signal on this closed bar
        if allow_new and c not in st["pos"] and c not in st["pending"] and not st["halted"] and not entries_blocked() and len(st["pos"]) + len(st["pending"]) < rule["max_pos"] and entries_today(st, t) < DAILY_CAP:
            hist = [x for x in bars if x["t"] < t][-LOOKBACK:]
            if len(hist) == LOOKBACK:
                hi = max(x["h"] for x in hist); av = sum(x["v"] for x in hist) / LOOKBACK
                if b["c"] > hi and b["v"] > VOL_MULT * av and not (GATED and panel_for(c) == "SELL") and not avoid("breakout", c):
                    st["pending"][c] = b["t"]
    guard_missing(st, px, t)
    st["last"].update(px)
    eq = equity(st, st["last"])
    st["peak_equity"] = max(st["peak_equity"], eq)
    if eq < st["peak_equity"] * (1 - MAX_DRAWDOWN):
        st["halted"] = True
    return eq

def contributed_capital(st):
    """Money actually put into this book: the starting paper cash plus every transfer in, minus every transfer out.
    A transfer moves capital between books, it is not profit, so it must not show up as return."""
    total = float(st.get("start_cash", START_CASH) or START_CASH)
    start = epoch_start(st)
    for e in st.get("capital_events", []) or []:
        if start and (e.get("date") or "") < start: continue     # pre-epoch transfers belong to the old book
        amount = float(e.get("amount") or 0)
        if e.get("action") == "transfer_in":
            total += amount
        elif e.get("action") == "transfer_out":
            total -= amount
    return total or START_CASH


def run(series=None, state_name="state.json", write=True, summary_name="summary.json"):
    series = series or fetch_all(COINS)
    if write:
        apply_epoch_50()
        annotate_capital_transfer()
        maybe_restart([state_name], [summary_name], START_CASH)
    st = load(state_name, None)
    first = st is None
    ts = sorted({b["t"] for bars in series.values() for b in bars})
    if first:
        st = dict(cash=START_CASH, pos={}, pending={}, last={}, log=[], halted=False, peak_equity=START_CASH,
                  started=iso(ts[-1]), done_t=ts[-1], bench_start=None, curve=[], start_cash=START_CASH)
        # start from the latest closed bar: no hindsight
        st["bench_start"] = {c: [b for b in bars if b["t"] == ts[-1]][0]["c"] for c, bars in series.items()}
        new = []
    else:
        new = [t for t in ts if t > st["done_t"]]
    latest = ts[-1]
    prev = st["done_t"]
    base_cash = epoch_reference(st)      # a book on an epoch benchmarks from its own reference, not the 10,000 default
    if len(new) > 1:
        print("BACKFILL", len(new), "bars", iso(new[0]), "to", iso(new[-1]), "- new entries only on the newest closed bar", iso(latest))
    for t in new:
        if t <= prev:
            raise SystemExit("bar-order violation: %s after %s" % (iso(t), iso(prev)))
        if t - prev > 3600000:
            print("WARN gap of", (t - prev) // 3600000, "hours before", iso(t))
        prev = t
        eq = step(st, {c: [x for x in bars if x["t"] <= t] for c, bars in series.items()}, t, allow_new=(t == latest))
        bench = base_cash * sum(st["last"][c] / st["bench_start"][c] for c in st["bench_start"] if c in st["last"]) / len(st["bench_start"])
        if "bench_all" not in st: st["bench_all"] = dict(st["last"])   # all coins at the moment the universe was widened
        ba = base_cash * sum(st["last"][c] / st["bench_all"][c] for c in st["bench_all"] if c in st["last"]) / len(st["bench_all"])
        st["curve"].append(dict(time=iso(t), equity=round(eq, 4), hold=round(bench, 4), hold_all=round(ba, 4)))
        st["done_t"] = t
    if first or not st["curve"]:
        pass
    if write:
        apply_edge_gate(st)
        apply_daily_loss_cap(st)
        apply_floor(st)
        normalize_epoch_metadata(st)
        st["curve"] = st["curve"][-2000:]
        save(state_name, st)
        eq = equity(st, st["last"]) if st["last"] else START_CASH
        base = st.get("pace_start_cash", START_CASH)
        held = sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items())
        rule = book_rule(st)
        save(summary_name, dict(updated=iso(int(time.time() * 1000)), mode="PAPER ONLY", started=st["started"],
             started_first=st.get("started_first") or st["started"], epoch=st.get("epoch"),
             equity=round(eq, 4), start_cash=base_cash, pace_start_cash=base,
             pnl_pct=round((eq / base - 1) * 100, 2), pnl_pct_since_start=round((eq / contributed_capital(st) - 1) * 100, 2),
             deployed_pct=round(held / eq * 100, 1) if eq else 0.0,
             sizing=dict(tier=rule["tier"], alloc=rule["alloc"], max_pos=rule["max_pos"], deploy_cap=rule["deploy"],
                         n_closed=rule["n"], expectancy=rule["expectancy"], formula=rule["formula"]),
             edge_halt=st.get("edge_halt"), capital_events=st.get("capital_events", []),
             halted=st["halted"], entry_halt=(load(HALT_FILE, None)), open_positions=st["pos"], trades=st["log"][-100:], curve=st["curve"], coins=len(COINS),
             # real counters over the whole log; "trades" above is only a display window (last 100 log lines)
             closed_trades_total=len(closed_trades(st)),
             closed_wins_total=sum(1 for x in closed_trades(st) if (x.get("pnl") or 0) > 0),
             # the epoch is what the measurement judges; the totals above are the full record
             closed_trades_epoch=len(epoch_closed_trades(st)),
             closed_wins_epoch=sum(1 for x in epoch_closed_trades(st) if (x.get("pnl") or 0) > 0),
             epoch_start=epoch_start(st),
             bars_processed=len(new)))
    return st

if __name__ == "__main__":
    if os.path.exists(os.path.join(D, "HALT")):
        print("HALT file present: not trading"); sys.exit(0)
    apply_capital_transfer()
    portfolio_guard()
    s = run()
    r = book_rule(s)
    held = sum(p["qty"] * s["last"].get(c, p["entry"]) for c, p in s["pos"].items())
    print("equity", round(equity(s, s["last"]), 4), "deployed", round(held / equity(s, s["last"]) * 100, 1), "pct",
          "open", list(s["pos"]), "trades", len(s["log"]), "halted", s["halted"],
          "sizing", r["tier"], r["alloc"], "max", r["max_pos"], "n_closed", r["n"], "expectancy", r["expectancy"])

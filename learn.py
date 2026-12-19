"""Learning layer (LOG AND PROPOSE ONLY). Reads the trade logs of all books, builds the list of closed trades, keeps a mistake log,
finds losing patterns and writes PROPOSALS. It never changes a rule, threshold, size, cap, stop or the loss halt, and it never
edits engine.py or dip.py. A pattern only blocks entries after the user approves it (data/learn/avoid.json, empty by default).
Minimums: 50 closed trades per rule before any threshold proposal; 5 repeats (and 5 other trades) before a pattern proposal."""
import os, json, datetime as dt
import engine as E

L = os.path.join(E.D, "learn")
BOOKS = [("state.json", "breakout", False), ("dip_state.json", "dip", False), ("state_g.json", "breakout", True), ("dip_g_state.json", "dip", True)]
MIN_RULE_TRADES = 50
MIN_PATTERN = 5
KEEP_DECISION = ("decided_at", "decided_at_cairo", "decided_by", "decision_reason",
                 "numbers_at_decision", "numbers_stale_at_decision")
LOSS_LOG_PCT = -2.0
NOTE_PICKS = ["small-samples", "variance-streaks", "backtest-pitfalls", "risk-management"]

def lj(name, default):
    p = os.path.join(L, name)
    return json.load(open(p)) if os.path.exists(p) else default

def sj(name, obj):
    os.makedirs(L, exist_ok=True)
    json.dump(obj, open(os.path.join(L, name), "w"), indent=1, ensure_ascii=False)

def ms(s):
    return int(dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)

def btc24(candles, t):
    b = candles.get("BTC-USDT", {})
    a, z = b.get(str(t)), b.get(str(t - 24 * 3600000))
    return round((a[0] / z[0] - 1) * 100, 2) if a and z and z[0] else None

def closed_trades(candles):
    out = []
    for fn, rule, gated in BOOKS:
        st = E.load(fn, None)
        if not st: continue
        opens = {}
        for x in st["log"]:
            if x["side"] == "BUY": opens[x["coin"]] = x
            elif x["coin"] in opens:
                b = opens.pop(x["coin"]); cost = b["qty"] * b["price"]
                out.append(dict(book=fn.replace(".json", ""), rule=rule, gated=gated, coin=x["coin"], entry=b["time"], exit=x["time"],
                                panel=b.get("panel", "NA"), why_exit=x.get("why"), pnl=round(x.get("pnl", 0), 4),
                                pnl_pct=round(x.get("pnl", 0) / cost * 100, 3) if cost else 0, btc24=btc24(candles, ms(b["time"]))))
    return out

def stats(rows):
    n = len(rows)
    return dict(n=n, avg=round(sum(r["pnl_pct"] for r in rows) / n, 3) if n else None, win=round(sum(r["pnl_pct"] > 0 for r in rows) / n, 3) if n else None)

def main():
    candles = E.load("candles.json", {})
    notes = {}
    try: notes = {n["id"]: n["title"] for n in json.load(open(os.path.join(E.D, "notes.json")))["notes"]}
    except Exception: pass
    trades = closed_trades(candles)
    sj("closed_trades.json", trades)
    # mistake log: every closed loss of 2% or worse, once
    seen = set()
    mp = os.path.join(L, "mistakes.jsonl")
    if os.path.exists(mp): seen = {(json.loads(l)["book"], json.loads(l)["coin"], json.loads(l)["entry"]) for l in open(mp) if l.strip()}
    os.makedirs(L, exist_ok=True)
    new = 0
    with open(mp, "a") as f:
        for t in trades:
            if t["pnl_pct"] <= LOSS_LOG_PCT and (t["book"], t["coin"], t["entry"]) not in seen:
                f.write(json.dumps(dict(t, logged=E.iso(int(__import__("time").time() * 1000))), ensure_ascii=False) + "\n"); new += 1
    # patterns: original books only (the gated books are subsets of the same signals)
    props = {p["id"]: p for p in lj("proposals.json", [])}
    cands = []
    for rule in ("breakout", "dip"):
        rr = [t for t in trades if t["rule"] == rule and not t["gated"]]
        dims = [("panel", lambda t: t["panel"]), ("coin", lambda t: t["coin"]), ("btc_down_5pct", lambda t: None if t["btc24"] is None else t["btc24"] <= -5)]
        for dn, fn in dims:
            for v in sorted({fn(t) for t in rr if fn(t) is not None}, key=str):
                g = [t for t in rr if fn(t) == v]; rest = [t for t in rr if fn(t) != v]
                if len(g) >= MIN_PATTERN and len(rest) >= MIN_PATTERN:
                    sg, sr = stats(g), stats(rest)
                    if sg["avg"] - sr["avg"] <= -0.5 and sg["win"] < sr["win"]:
                        pid = "%s|%s|%s" % (rule, dn, v)
                        cands.append(pid)
                        old = props.get(pid, {})
                        st = old.get("status", "pending")
                        if st == "stale": st = "pending"   # qualifies again: a live proposal again, with fresh numbers
                        rec = dict(id=pid, rule=rule, dimension=dn, value=v, group=sg, rest=sr, status=st,
                                   first_seen=old.get("first_seen", E.iso(int(__import__("time").time() * 1000))),
                                   proposed_action="skip entries matching this pattern (needs the user's yes, then add to data/learn/avoid.json)",
                                   evidence_notes=[dict(id=i, title=notes[i]) for i in NOTE_PICKS if i in notes],
                                   caution="small samples can be luck; the pattern is only a suggestion until approved",
                                   qualifies_now=True)
                        for k in KEEP_DECISION:      # keep what was already decided about this pattern
                            if k in old: rec[k] = old[k]
                        props[pid] = rec
    # a proposal that stopped qualifying keeps its numbers, but is no longer shown as waiting for approval
    for pid, p in props.items():
        if pid in cands: continue
        p["qualifies_now"] = False
        if p.get("status") == "pending":
            p["status"] = "stale"
            p["stale_since"] = E.iso(int(__import__("time").time() * 1000))
    sj("proposals.json", list(props.values()))
    # Counters, all read off the same closed-trades list so every total agrees.
    by_rule_all = {r: len([t for t in trades if t["rule"] == r]) for r in ("breakout", "dip")}
    by_rule_ungated = {r: len([t for t in trades if t["rule"] == r and not t["gated"]]) for r in ("breakout", "dip")}
    by_rule_gated = {r: by_rule_all[r] - by_rule_ungated[r] for r in by_rule_all}
    by_book = {b: stats([t for t in trades if t["book"] == b]) for b in sorted({t["book"] for t in trades})}
    per = by_rule_ungated          # what the 50-trade gate reads: the original books only
    gate = {r: dict(n=per[r], passed=per[r] >= MIN_RULE_TRADES, remaining=max(0, MIN_RULE_TRADES - per[r])) for r in per}
    gate_all = all(g["passed"] for g in gate.values())
    short = ", ".join("%s %d" % (r, per[r]) for r in ("breakout", "dip"))
    sj("status.json", dict(updated=E.iso(int(__import__("time").time() * 1000)),
                           closed_by_rule=by_rule_all,
                           closed_by_rule_ungated=by_rule_ungated,
                           closed_by_rule_gated=by_rule_gated,
                           closed_by_rule_note="closed_by_rule counts every book and sums to closed_trades_total. The gated books repeat the same signals with the advisor filter, so the 50-trade gate reads closed_by_rule_ungated instead of double-counting them.",
                           threshold_gate=dict(min_trades=MIN_RULE_TRADES, basis="original books only", by_rule=gate, passed_all=gate_all),
                           min_trades_for_threshold_change=MIN_RULE_TRADES,
                           threshold_proposals=("not yet: need %d closed trades per rule on the original books (have %s)" % (MIN_RULE_TRADES, short)) if not gate_all else "enough trades to start proposing (needs review and the user's approval)",
                           pattern_min_repeats=MIN_PATTERN, closed_trades_total=len(trades), by_book_trades_total=sum(v["n"] for v in by_book.values()),
                           mistakes_logged=sum(1 for _ in open(mp)) if os.path.exists(mp) else 0,
                           pending_proposals=sum(1 for p in props.values() if p["status"] == "pending"), avoid_rules_active=len(lj("avoid.json", [])),
                           by_book=by_book))
    for name, default in (("avoid.json", []), ("changelog.json", []), ("web_evidence.json", [])):
        if not os.path.exists(os.path.join(L, name)): sj(name, default)
    try:
        daily_review(trades, per)
    except Exception as ex:
        print("daily_review skipped:", ex)
    print("learn: closed", len(trades), "new mistakes", new, "proposals", len(props))

def daily_review(trades, per):
    """Once per Cairo day (and refreshed each run): re-states the 30-day window and re-reads everything written for the engine.
    Pure Python, no model call. Writes data/learn/daily.json. It only reads: it never changes a rule or limit."""
    import hashlib, time as _t
    try:
        import dip as DP
    except Exception:
        DP = None
    rules = dict(breakout=dict(lookback=E.LOOKBACK, vol_mult=E.VOL_MULT, stop=E.HARD_STOP, trail=E.TRAIL, max_hours=E.MAX_HOURS),
                 shared=dict(alloc_main=E.SIZE_MAIN["alloc"], max_pos_main=E.SIZE_MAIN["max_pos"], deploy_main=E.SIZE_MAIN["deploy"],
                             alloc_under_25=E.SIZE_SMALL["alloc"], max_pos_under_25=E.SIZE_SMALL["max_pos"], deploy_under_25=E.SIZE_SMALL["deploy"],
                             gate_min_trades=E.GATE_MIN_TRADES, daily_cap=E.DAILY_CAP, halt=E.MAX_DRAWDOWN, fee=E.FEE, slip=E.SLIP))
    if DP:
        rules["dip"] = dict(drop=DP.DROP, rsi_max=DP.RSI_MAX, max_hours=DP.MAX_HOURS, cooldown=DP.COOLDOWN_H)
    rules["avoid"] = [dict(rule=a.get("rule"), panel=a.get("panel"), coin=a.get("coin"))
                      for a in sorted(lj("avoid.json", []), key=lambda x: (str(x.get("rule")), str(x.get("panel")), str(x.get("coin"))))]
    fp = hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()[:12]
    old = lj("daily.json", {})
    try:
        _sum = json.load(open(os.path.join(E.D, "summary.json")))
        # the epoch restart (19 Dec 2026) moved "started" to the epoch marker; the 30-day window keeps counting from
        # the book's first start so the learning window is not silently restarted
        t0 = ms(_sum.get("started_first") or _sum["started"])
    except Exception:
        t0 = old.get("start_ms")
    if not t0:
        return
    now = int(_t.time() * 1000)
    cairo = dt.datetime.fromtimestamp(now / 1000, dt.timezone(dt.timedelta(hours=2)))
    today = cairo.strftime("%Y-%m-%d")
    day = min(30, int((now - t0) // 86400000) + 1)
    left = max(0, -(-(t0 + 30 * 86400000 - now) // 86400000))
    def cnt(p, key=None):
        try:
            x = json.load(open(os.path.join(E.D, p)))
            return len(x[key] if key else x)
        except Exception:
            return 0
    mp = os.path.join(L, "mistakes.jsonl")
    reviewed = dict(rules=sum(len(v) for v in rules.values()), lessons=cnt("review.json", "lessons"), reference_notes=cnt("notes.json", "notes"),
                    mistakes=sum(1 for _ in open(mp)) if os.path.exists(mp) else 0, closed_trades=len(trades), proposals=len(lj("proposals.json", [])))
    base = old.get("rules_fingerprint_at_start", fp)
    entry = dict(date=today, day=day, days_left=left, closed_by_rule=per, rules_fingerprint=fp, rules_changed_since_start=(fp != base), reviewed=reviewed)
    hist = [h for h in old.get("history", []) if h.get("date") != today] + [entry]
    sj("daily.json", dict(updated=E.iso(now), start_ms=t0, end_ms=t0 + 30 * 86400000, day=day, days_left=left,
                          goal="enough closed trades to judge each rule honestly (50 per rule), no rule or risk change because of the deadline, no profit promise",
                          rules=rules, rules_fingerprint=fp, rules_fingerprint_at_start=base, rules_changed_since_start=(fp != base),
                          reviewed=reviewed, history=hist[-40:]))

if __name__ == "__main__":
    main()

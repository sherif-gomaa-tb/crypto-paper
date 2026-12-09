"""Periodic review (at most once per 24h). Writes plain lessons and PROPOSED parameter changes.
It NEVER changes any setting by itself. A proposal only counts after the owner approves it.
Honest limits: with few trades there is little to learn, and tuning on small data overfits, so
a change is marked 'reliable' only with >= 20 trades in the test and an improvement in BOTH halves."""
import datetime as dt, os, sys, json, time, copy
import engine as E, dip as D
E.LOG_SKIPS = False   # what-if replays must not write to the live skipped log

MIN_TRADES = 20

ARCHIVE = os.path.join(E.D, "learn", "review_archive.jsonl")
def archive_lessons(lessons, generated):
    """Append this run's lessons to the permanent archive so that rewriting review.json never loses one.
    review.json stays exactly as it is (the display copy); this file is append-only and deduped by exact text.
    Never raises: a review run must not fail because the archive did."""
    try:
        seen = set()
        if os.path.exists(ARCHIVE):
            for line in open(ARCHIVE, encoding="utf-8"):
                line = line.strip()
                if not line: continue
                try: seen.add(json.loads(line)["text"])
                except Exception: pass
        try:
            import subprocess
            commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip() or None
        except Exception:
            commit = None
        os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
        added = 0
        with open(ARCHIVE, "a", encoding="utf-8") as fh:
            for t in lessons:
                if not isinstance(t, str) or not t.strip() or t in seen: continue
                fh.write(json.dumps(dict(text=t, first_seen=generated, commit=commit, source="review.py run"), ensure_ascii=False) + "\n")
                seen.add(t); added += 1
        print("archive:", added, "new lessons,", len(seen), "in total")
    except Exception as e:
        print("archive skipped:", e)
def series_from_store():
    store = E.load("candles.json", {})
    return {c: [dict(t=int(t), o=v[0], h=v[1], l=v[2], c=v[3], v=v[4]) for t, v in sorted(store.get(c, {}).items(), key=lambda kv: int(kv[0]))[-400:]] for c in store}

def replay(mod, params, series, t_from=None, t_to=None):
    old = {k: getattr(mod, k) for k in params}
    for k, v in params.items(): setattr(mod, k, v)
    try:
        st = dict(cash=E.START_CASH, pos={}, pending={}, last={}, log=[], halted=False, peak_equity=E.START_CASH)
        if mod is D: st["cool"] = {}
        ts = sorted({b["t"] for bars in series.values() for b in bars})[40:]
        if t_from: ts = [t for t in ts if t >= t_from]
        if t_to: ts = [t for t in ts if t < t_to]
        for t in ts: mod.step(st, {c: [x for x in b if x["t"] <= t] for c, b in series.items()}, t)   # truncated: no bar later than t can reach a decision
        eq = mod.equity(st, st["last"]) if st["last"] else E.START_CASH
        sells = [x for x in st["log"] if x["side"] == "SELL"]
        return dict(equity=round(eq, 3), trades=len(sells), wins=sum(1 for x in sells if x["pnl"] > 0))
    finally:
        for k, v in old.items(): setattr(mod, k, v)

GRID = {
  "breakout": (E, [("LOOKBACK", [12, 24, 48]), ("VOL_MULT", [1.0, 1.5, 2.0]), ("HARD_STOP", [0.02, 0.03, 0.05]), ("TRAIL", [0.03, 0.04, 0.06])]),
  "dip": (D, [("DROP", [0.04, 0.06, 0.08]), ("RSI_MAX", [25, 30, 35]), ("TP", [0.02, 0.03, 0.04]), ("STOP", [0.03, 0.04, 0.06])]),
}

def stats(name, st, sname):
    sells = [x for x in st["log"] if x["side"] == "SELL"]
    eq = st["cash"] + sum(p["qty"] * st["last"].get(c, p["entry"]) for c, p in st["pos"].items())
    cap = (st.get("pace_start_cash") or E.START_CASH) / E.START_CASH   # capital added by a transfer scales the benchmark
    curve = st.get("curve", []); hold = (curve[-1]["hold"] * cap) if curve else E.START_CASH * cap
    peak = curve[0]["equity"] if curve else E.START_CASH * cap; dd = 0.0   # an upward capital jump is not a drawdown
    for r in curve: peak = max(peak, r["equity"]); dd = max(dd, 1 - r["equity"] / peak)
    return dict(name=name, equity=round(eq, 3), hold=hold, closed=len(sells), open=len(st["pos"]), wins=sum(1 for x in sells if x["pnl"] > 0),
                total_pnl=round(sum(x["pnl"] for x in sells), 3), max_drawdown_pct=round(dd * 100, 1))

NT = {}
try:
    NT = {n["id"]: n["title"] for n in json.load(open(os.path.join(E.D, "notes.json")))["notes"]}
except Exception:
    pass
CITED = set()
def cite(*ids):
    ids = [i for i in ids if i in NT]
    CITED.update(ids)
    return ""

def main(force=False):
    path = os.path.join(E.D, "review.json")
    if not force and os.path.exists(path):
        try:
            import datetime as _dt
            age = time.time() - _dt.datetime.strptime(json.load(open(path))["generated"], "%Y-%m-%d %H:%M").replace(tzinfo=_dt.timezone.utc).timestamp()
        except Exception:
            age = 1e9
        if age < 5 * 3600:
            print("review fresh, skipping"); return
    series = series_from_store(); bars_n = min((len(v) for v in series.values()), default=0)
    bs, ds = E.load("state.json", None), E.load("dip_state.json", None)
    rows = []
    jp = os.path.join(E.D, "journal.jsonl")
    if os.path.exists(jp): rows = [json.loads(l) for l in open(jp) if l.strip()]
    out = dict(generated=E.iso(int(time.time() * 1000)), journal_bars=len({r["t"] for r in rows}), candle_hours=bars_n,
               strategies=[], lessons=[], proposals=[], note="أي تغيير في القواعد بياخد موافقتك الأول.")
    for name, st, k in (("اختراق (breakout)", bs, "bk_block"), ("شراء النزول (dip)", ds, "dip_block")):
        if not st: continue
        s = stats(name, st, k)
        n = len(rows)
        if n:
            s["bars_checked"] = n
            cnt = {}
            for r in rows:
                for b in r[k]: cnt[b] = cnt.get(b, 0) + 1
            s["blocked_by_pct"] = {b: round(v / n * 100) for b, v in sorted(cnt.items(), key=lambda kv: -kv[1])}
            s["one_condition_away"] = sum(1 for r in rows if len(r[k]) == 1)
            s["all_conditions_met"] = sum(1 for r in rows if len(r[k]) == 0)
        out["strategies"].append(s)
    L = out["lessons"]
    for s in out["strategies"]:
        if s["closed"] < MIN_TRADES:
            L.append("%s: عدد الصفقات المغلقة: %d. ده قليل جدا، فمينفعش نستنتج منه حاجة ولا نعدل القواعد عليه." % (s["name"], s["closed"]) + cite("small-samples", "variance-streaks"))
        if s.get("blocked_by_pct"):
            top = list(s["blocked_by_pct"].items())[0]
            L.append("%s: أكتر شرط بيمنع الدخول هو %s (%d%% من الساعات). ساعات كان ناقصها شرط واحد بس: %d، وإشارات كاملة: %d." % (s["name"], top[0], top[1], s["one_condition_away"], s["all_conditions_met"]) + cite("volume" if "breakout" in s["name"] else "rsi", "volatility-atr"))
    if len(out["strategies"]) == 2:
        a, b = out["strategies"]
        tr = E.load("capital_transfer.json", None)
        if b["equity"] > 0:
            L.append("المقارنة: %s رصيد %.2f$ و %s رصيد %.2f$، ولو اشتريت العملات واحتفظت بيها: %.2f$. الفترة قصيرة، فالفرق ممكن يكون صدفة." % (a["name"], a["equity"], b["name"], b["equity"], a["hold"]) + cite("expected-value", "position-sizing", "risk-management"))
        else:
            L.append("المقارنة: %s رصيد %.2f$، ولو اشتريت العملات واحتفظت بيها: %.2f$. %s رصيده صفر لأن رأس ماله الخامل اتحول للحسابين الشغالين%s، فمش داخل المقارنة." % (a["name"], a["equity"], a["hold"], b["name"], (" بتاريخ " + tr["date"] + " UTC") if tr else "") + cite("expected-value", "position-sizing", "risk-management"))
    if rows:
        ch = [r["chg24"] for r in rows]; down = sum(1 for c in ch if c <= -5) / len(ch) * 100
        L.append("حالة السوق في الفترة المسجلة: %d%% من الساعات كانت العملة نازلة 5%% أو أكتر خلال 24 ساعة." % down)
    # what-if replays on the stored candles (a backtest, NOT live results)
    if bars_n >= 80:
        ts = sorted({b["t"] for bars in series.values() for b in bars})[40:]
        mid = ts[len(ts) // 2]
        t_start = time.time()
        for sname, (mod, grid) in GRID.items():
            if time.time() - t_start > 150:
                L.append("وقت التجربة على الماضي خلص قبل ما نكمل كل البدائل، فاقتراحات %s ناقصة النهارده." % sname); continue
            base_p = {k: getattr(mod, k) for k, _ in grid}
            base = replay(mod, {}, series); b1 = replay(mod, {}, series, t_to=mid); b2 = replay(mod, {}, series, t_from=mid)
            cands = []
            for k, vals in grid:
                for v in vals:
                    if v == base_p[k]: continue
                    r = replay(mod, {k: v}, series); r1 = replay(mod, {k: v}, series, t_to=mid); r2 = replay(mod, {k: v}, series, t_from=mid)
                    cands.append(dict(strategy=sname, param=k, current=base_p[k], proposed=v, test_equity=r["equity"], base_equity=base["equity"],
                                      test_trades=r["trades"], both_halves_better=(r1["equity"] > b1["equity"] and r2["equity"] > b2["equity"]),
                                      reliable=(r["trades"] >= MIN_TRADES and r["equity"] > base["equity"] and r1["equity"] > b1["equity"] and r2["equity"] > b2["equity"]),
                                      status="PROPOSED_NEEDS_OWNER_APPROVAL", notes=[i for i in ("backtest-pitfalls", "small-samples", "rsi" if sname != "breakout" else "volume") if i in NT]))
            cands = [c for c in cands if c["test_equity"] > c["base_equity"] and c["test_trades"] >= 1]
            cands.sort(key=lambda c: -(c["test_equity"] - c["base_equity"]))
            out["proposals"] += cands[:2]
        if not any(p["reliable"] for p in out["proposals"]):
            L.append("الاقتراحات دي من إعادة تجربة على بيانات قديمة، وعدد الصفقات قليل، فمش مضمونة. مش هنغير حاجة من غير موافقتك." + cite("backtest-pitfalls", "small-samples"))
    else:
        L.append("لسه مفيش تاريخ كفاية (محتاجين على الأقل ٨٠ ساعة مسجلة) عشان نجرب بدائل. مفيش اقتراحات دلوقتي.")
    # advisor panel (rule-based, ported) vs the engines. Logging only, nothing here trades or changes rules.
    try:
        bt = E.load("advisor_backtest.json", None); st_a = E.load("advisor_state.json", None)
        alog = [json.loads(l) for l in open(os.path.join(E.D, "advisor_log.jsonl")) if l.strip()] if os.path.exists(os.path.join(E.D, "advisor_log.jsonl")) else []
        if bt or alog:
            adv = dict(backtest=bt, live={k: dict(n=v[0], hits=v[1], rate=round(v[1] / v[0], 3) if v[0] else None) for k, v in (st_a or {}).get("live", {}).items()},
                       days_logged=len({r["date"] for r in alog}), engine_trades=[])
            panel = {(r["date"], r["coin"]): r["panel"] for r in alog}
            for nm, st in (("breakout", bs), ("dip", ds)):
                for x in (st or {}).get("log", []):
                    if x["side"] != "BUY": continue
                    d = x["time"][:10]; prev = (dt.datetime.strptime(d, "%Y-%m-%d") - dt.timedelta(days=1)).strftime("%Y-%m-%d")
                    p = panel.get((prev, x["coin"].split("-")[0]))
                    adv["engine_trades"].append(dict(strategy=nm, coin=x["coin"], time=x["time"], panel_said=p["action"] if p else "no data", panel_net=p["net"] if p else None))
            out["advisors"] = adv
            if bt:
                L.append("المستشارين (قواعد ثابتة): في تجربة على آخر %d يوم من بيانات قديمة، نسبة توقعهم الصح لاتجاه اليوم التالي كانت %s، والسوق نفسه كان طالع %.0f%% من الأيام. الفرق صغير ومش دليل على مهارة." % (bt["days"], "، ".join("%s %.0f%%" % (k, v["rate"] * 100) for k, v in bt["advisors"].items()), bt["base_up_rate"] * 100) + cite("backtest-pitfalls", "small-samples", "rsi", "moving-averages"))
            L.append("سجل المستشارين: %d يوم مسجل. لسه بدري على المقارنة. كل صفقة بتتسجل مع رأي المستشارين وقت الدخول، وفيه حسابين بيدخلوا بس لما المستشارين مش بيقولوا بيع." % adv["days_logged"] + cite("small-samples", "variance-streaks"))
    except Exception as e:
        print("advisor section skipped:", e)
    out["notes_cited"] = sorted(CITED)
    archive_lessons(L, out["generated"])
    E.save("review.json", out)
    open(os.path.join(E.D, "review.md"), "w").write("\n".join(["Review " + out["generated"] + " UTC"] + L + [json.dumps(p, ensure_ascii=False) for p in out["proposals"]]))
    print("review written:", len(L), "lessons,", len(out["proposals"]), "proposals")

if __name__ == "__main__":
    main(force=bool(os.environ.get("FORCE_REVIEW")))

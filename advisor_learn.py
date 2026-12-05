"""Advisor weight learning (PAPER ONLY, no orders, no keys, no AI). Weights move by a fixed rule from each advisor's own
resolved-call record (advisor_state.json live counters, fed by advisors_log.py). Rule, in full:
  gate:   an advisor's weight may move only if it has >= MIN_N resolved calls (start 20).
  shrink: rate = (hits + PRIOR) / (n + 2*PRIOR)  (pulls small samples toward 50%).
  target: clamp(1 + 4*(rate - 0.5), W_MIN, W_MAX).
  step:   weight moves toward target by at most STEP per scored day. One adjustment per newly scored UTC day.
  panel threshold: extra added to min_net_score, 0..T_MAX. Needs >= MIN_N resolved panel calls. Rises by T_STEP when the
                   panel's shrunk rate < 0.45. Falls by T_STEP (never below 0) when it is > 0.60.
Every change is a line in data/advisor_changelog.jsonl (before, after, evidence, rules fingerprint).
Undo: `python3 advisor_learn.py --revert` restores the 'before' values of the last adjustment batch. Freeze: set "frozen": true
in data/advisor_weights.json. Starting weights are all 1.0, which equals the old unweighted vote."""
import os, sys, json, time, hashlib
import engine as E

MIN_N, PRIOR, W_MIN, W_MAX, STEP, T_MAX, T_STEP = 20, 10, 0.5, 1.5, 0.1, 0.10, 0.02
RULES = dict(MIN_N=MIN_N, PRIOR=PRIOR, W_MIN=W_MIN, W_MAX=W_MAX, STEP=STEP, T_MAX=T_MAX, T_STEP=T_STEP, target="1+4*(rate-0.5)", panel_lo=0.45, panel_hi=0.60)
FP = hashlib.sha256(json.dumps(RULES, sort_keys=True).encode()).hexdigest()[:12]
VOTERS = ["crypto_majors", "altcoins", "technical", "macro"]
CL = os.path.join(E.D, "advisor_changelog.jsonl")

def now(): return E.iso(int(time.time() * 1000))
def load(): return E.load("advisor_weights.json", None) or dict(weights={a: 1.0 for a in VOTERS}, threshold_offset=0.0, learned_date=None, frozen=False, last_adjustment=None)
def clog(e):
    with open(CL, "a") as f: f.write(json.dumps(e, ensure_ascii=False) + "\n")
def shrunk(n, h): return (h + PRIOR) / (n + 2 * PRIOR)
def clamp(x, a, b): return max(a, min(b, x))

def counts(st):
    live = st.get("live", {}); c = {a: tuple(live.get(a, [0, 0])) for a in VOTERS}
    ps = [live.get("PANEL_BUY", [0, 0]), live.get("PANEL_SELL", [0, 0])]
    c["PANEL"] = (ps[0][0] + ps[1][0], ps[0][1] + ps[1][1]); return c

def learn(force=False):
    st = E.load("advisor_state.json", None)
    if not st: return print("learn: no advisor state yet")
    w = load(); date = st.get("last_date")
    if w.get("frozen"): w["status"] = "frozen"
    elif w["learned_date"] == date and not force: w["status"] = "no new scored day"
    else:
        c = counts(st); ts = now(); changes = []
        for a in VOTERS:
            n, h = c[a]; b = w["weights"].get(a, 1.0)
            if n < MIN_N: continue
            r = shrunk(n, h); tgt = clamp(1 + 4 * (r - 0.5), W_MIN, W_MAX)
            new = round(b + clamp(tgt - b, -STEP, STEP), 3)
            if new != b: changes.append(dict(kind="weight", advisor=a, before=b, after=new, n=n, hits=h, rate=round(r, 3), target=round(tgt, 3)))
        n, h = c["PANEL"]
        if n >= MIN_N:
            r = shrunk(n, h); b = w["threshold_offset"]
            new = round(clamp(b + (T_STEP if r < 0.45 else -T_STEP if r > 0.60 else 0), 0, T_MAX), 3)
            if new != b: changes.append(dict(kind="threshold", advisor="PANEL", before=b, after=new, n=n, hits=h, rate=round(r, 3)))
        batch = ts
        for ch in changes:
            if ch["kind"] == "weight": w["weights"][ch["advisor"]] = ch["after"]
            else: w["threshold_offset"] = ch["after"]
            clog(dict(ts=ts, batch=batch, scored_date=date, fingerprint=FP, rule="see advisor_learn.py header", **ch))
        if changes: w["last_adjustment"] = dict(ts=ts, batch=batch, scored_date=date, changes=len(changes), fingerprint=FP)
        w["learned_date"] = date; w["status"] = "adjusted" if changes else "gate or no change"
    c = counts(st)
    w.update(gate=MIN_N, fingerprint=FP, rules=RULES, updated=now(), base_min_net_score=None,
             resolved={a: dict(n=c[a][0], hits=c[a][1], past_gate=c[a][0] >= MIN_N) for a in c})
    E.save("advisor_weights.json", w)
    print("advisor learn:", w["status"], w["weights"], "thr+", w["threshold_offset"])

def revert():
    rows = [json.loads(l) for l in open(CL)] if os.path.exists(CL) else []
    rows = [r for r in rows if r.get("kind") in ("weight", "threshold")]
    if not rows: return print("nothing to revert")
    w = load(); batch = rows[-1]["batch"]; ts = now()
    for r in [x for x in rows if x["batch"] == batch]:
        if r["kind"] == "weight": w["weights"][r["advisor"]] = r["before"]
        else: w["threshold_offset"] = r["before"]
        clog(dict(ts=ts, batch="revert:" + batch, kind="revert-" + r["kind"], advisor=r["advisor"], before=r["after"], after=r["before"], fingerprint=FP))
    w["frozen"] = True; w["status"] = "reverted batch " + batch + " and frozen"; w["updated"] = ts
    E.save("advisor_weights.json", w); print(w["status"])

if __name__ == "__main__":
    revert() if "--revert" in sys.argv else learn(force="--force" in sys.argv)

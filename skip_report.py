"""Daily summary of the entries the avoid rules blocked: data/learn/skipped.jsonl -> data/learn/skipped_daily.jsonl.

engine.avoid() appends one line per blocked entry to data/learn/skipped.jsonl. That raw file stays gitignored on
purpose: it can grow without bound (a single what-if burst on 2026-12-05 wrote 77,958 lines / 46.8 MB) and a file
committed to git cannot be shrunk later. The raw file is archived off the repo instead (one GitHub Actions artifact
per run that produced skips), and this script keeps the permanent, small record in the repo: one line per UTC day
with the total number of skips and, for every (rule, coin, book, pattern), the count, the first skip, the last skip
and the reason.

A missing or empty raw file writes nothing and exits 0, so a quiet run never fails on this step.
"""
import json, os, sys, time
import engine as E   # only for E.D (the data directory); importing engine neither trades nor writes

RAW = os.path.join(E.D, "learn", "skipped.jsonl")
OUT = os.path.join(E.D, "learn", "skipped_daily.jsonl")
MAX_DAYS = 400       # one line per day; keep the file bounded at a bit more than a year


def pattern_id(p):
    """The avoid rule that fired: a string id in the current log, a whole rule object in the old 2026-12-05 lines."""
    return p.get("id") if isinstance(p, dict) else p


def main():
    rows = []
    if os.path.exists(RAW):
        for line in open(RAW, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue          # a half-written line must not stop the summary
    if not rows:
        print("skip_report: no raw skips to summarise")
        return 0
    seen, uniq = set(), []
    for r in rows:               # the same raw file counted twice in one run must not double the numbers
        k = (r.get("logged"), r.get("rule"), r.get("coin"), pattern_id(r.get("pattern")), r.get("book"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    days = {}
    if os.path.exists(OUT):
        for line in open(OUT, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                if d.get("date"):
                    days[d["date"]] = d
            except Exception:
                continue
    new_rows = []
    for r in uniq:               # a bar's rows all carry the same minute, and a day remembers the minutes it already
        ts = r.get("logged") or ""   # counted, so re-running this on the same raw file (a retry, a second dispatch on the
        day = ts[:10]                # same bar) never doubles a day's numbers
        if len(day) != 10:
            continue
        if ts in set((days.get(day) or {}).get("minutes") or []):
            continue
        new_rows.append(r)
    if not new_rows:
        print("skip_report: nothing new in the raw log")
        return 0
    touched = set()
    for r in new_rows:
        ts = r.get("logged") or ""
        day = ts[:10]
        rec = days.setdefault(day, dict(date=day, total=0, groups=[], minutes=[]))
        touched.add(day)
        key = (r.get("rule"), r.get("coin"), r.get("book"), pattern_id(r.get("pattern")))
        g = next((x for x in rec["groups"] if (x["rule"], x["coin"], x["book"], x["pattern"]) == key), None)
        if g is None:
            g = dict(rule=r.get("rule"), coin=r.get("coin"), book=r.get("book"), pattern=pattern_id(r.get("pattern")),
                     count=0, first=ts, last=ts)
            rec["groups"].append(g)
        g["count"] += 1
        if ts < g["first"]:
            g["first"] = ts
        if ts > g["last"]:
            g["last"] = ts
        rec["total"] += 1
        if ts not in rec["minutes"]:
            rec["minutes"].append(ts)
    now = E.iso(int(time.time() * 1000))
    for d in touched:
        days[d]["updated"] = now
        days[d]["minutes"] = sorted(days[d].get("minutes") or [])
        days[d]["groups"].sort(key=lambda g: (-g["count"], str(g["rule"]), str(g["coin"]), str(g["book"])))
    out = [days[k] for k in sorted(days)][-MAX_DAYS:]
    with open(OUT, "w", encoding="utf-8") as fh:
        for d in out:
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    print("skip_report:", len(new_rows), "new skips into", len(touched), "day(s);", len(out), "day(s) in the file")
    return 0


if __name__ == "__main__":
    sys.exit(main())

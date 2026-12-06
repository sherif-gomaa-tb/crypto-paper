"""tb_advice.py — analysis-only advisor feed for the external panel.

Runs the rule-based advisors from tb085 (the tb-cloud-advisors 0.8.5 modules,
copied verbatim) on daily closes from OKX public candles and writes
data/tb_advice.json: one opinion per coin, for anything that wants to poll it.

What this is not: no model calls, no keys, no orders, no positions, no wallet,
no book state. It reads prices, writes one JSON file, and stops. It never
imports the paper engine (engine.py) or any other book code, and the assert
below makes the run fail if one of those modules ever ends up loaded.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

# Modules that carry execution, book state or trading logic. Loading any of them
# would make this feed more than an opinion, so the run refuses to continue.
FORBIDDEN = {
    "engine", "broker", "watch", "gated", "dip", "journal",
    "panel_now", "advisors_log", "learn", "advisor_learn", "review", "universe",
}

import tb085.config as C  # noqa: E402
from tb085 import advisors as A  # noqa: E402


def assert_analysis_only():
    leaked = sorted(FORBIDDEN & set(sys.modules))
    if leaked:
        raise SystemExit("refusing to run: execution or book modules loaded: %s" % leaked)


assert_analysis_only()

OKX = "https://www.okx.com/api/v5/market/candles?"
ADVISORS = [
    ("crypto_majors", A.advisor_crypto_majors),
    ("altcoins", A.advisor_altcoins),
    ("technical", A.advisor_technical),
    ("macro", A.advisor_macro),
]
MAX_RATIONALE = 420


def http_json(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "tb-advice/1.0", "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_daily(base, limit=300):
    """Daily UTC closes for <base>-USDT from OKX, confirmed bars only, oldest first."""
    query = urllib.parse.urlencode({"instId": base + "-USDT", "bar": "1Dutc", "limit": limit})
    payload = http_json(OKX + query)
    rows = sorted(
        (row for row in payload.get("data", []) if row[8] == "1"), key=lambda row: int(row[0])
    )
    return [{"ts": int(row[0]), "close": float(row[4])} for row in rows]


def safe_fetch(base, attempts=4):
    """Fetch with backoff: the public candle endpoint throttles bursts, and one
    throttled pair must never stop the run or shrink the feed silently."""
    delay = 1.0
    for attempt in range(1, attempts + 1):
        try:
            return fetch_daily(base)
        except Exception as error:
            if attempt == attempts:
                print("skip %s: %s" % (base, error))
                return []
            print("retry %s (%d): %s" % (base, attempt, error))
            time.sleep(delay)
            delay *= 2
    return []


def universe():
    """The coins the paper repo already tracks, plus the three the panel always names."""
    bases = []
    try:
        with open(os.path.join(ROOT, "data", "universe.json"), encoding="utf-8") as handle:
            for coin in json.load(handle).get("coins", []):
                bases.append(coin[:-5] if coin.endswith("-USDT") else coin)
    except (OSError, ValueError):
        pass
    for base in ("BTC", "ETH", "SOL"):
        if base not in bases:
            bases.insert(0, base)
    seen, ordered = set(), []
    for base in bases:
        if base and base not in seen:
            seen.add(base)
            ordered.append(base)
    return ordered


def iso(ms):
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decide(symbol, opinions):
    votes = [
        opinion
        for items in opinions.values()
        for opinion in items
        if opinion.symbol == symbol and opinion.active
    ]
    net = sum(opinion.stance * opinion.confidence for opinion in votes)
    mass = sum(abs(opinion.confidence) for opinion in votes)
    raw = net / mass if mass else 0.0
    adjusted, agreement, note = A.reviewer_adjust(raw, votes)
    action = "HOLD"
    if (
        len(votes) >= C.DECISION["min_votes"]
        and agreement >= C.DECISION["min_agreement"]
        and abs(adjusted) >= C.DECISION["min_net_score"]
    ):
        action = "BUY" if adjusted > 0 else "SELL"
    if votes:
        rationale = "؛ ".join("%s: %s" % (vote.advisor, vote.reason) for vote in votes)
    else:
        rationale = note
    if len(rationale) > MAX_RATIONALE:
        rationale = rationale[: MAX_RATIONALE - 1] + "…"
    return {
        "action": action,
        "net": round(adjusted, 3),
        "agreement": round(agreement, 2),
        "votes": len(votes),
        "rationale": rationale,
    }


def main():
    bases = universe()
    with ThreadPoolExecutor(max_workers=3) as pool:
        history = dict(zip(bases, pool.map(safe_fetch, bases)))

    usable = [base for base in bases if len(history.get(base) or []) >= 55]
    snapshot = {
        "symbols": {
            base + "USDT": {"history": [{"close": point["close"]} for point in history[base]]}
            for base in usable
        }
    }
    C.MARKETS = {
        "crypto": {
            "name_ar": C.MARKETS["crypto"]["name_ar"],
            "currency": "USD",
            "capital": C.MARKETS["crypto"]["capital"],
            "symbols": [base + "USDT" for base in usable],
        }
    }
    opinions = {name: function(snapshot, {}) for name, function in ADVISORS}

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, counts = {}, {"BUY": 0, "SELL": 0, "HOLD": 0}
    newest_bar = 0
    for base in usable:
        symbol = base + "USDT"
        result = decide(symbol, opinions)
        bar = history[base][-1]["ts"] + 86_400_000  # the bar's close time is when the price was observed
        newest_bar = max(newest_bar, bar)
        counts[result["action"]] += 1
        rows[symbol] = dict(symbol=symbol, observed_at=iso(bar), **result)

    payload = {
        "schema": 1,
        "mode": "analysis_only",
        "state": "price_only",
        "version": C.VERSION,
        "source": "tb-advisors %s (rule-based, deterministic)" % C.VERSION,
        "generated_at": now,
        "observed_at": iso(newest_bar) if newest_bar else None,
        "note": (
            "آراء على بيانات سعرية يومية فقط: بلا مراكز ولا محفظة ولا أوامر، تحليل فقط. "
            "Price-data opinions only: no position state, no book, no orders, analysis only."
        ),
        "advisors": [name for name, _ in ADVISORS],
        "counts": counts,
        "symbols": rows,
    }

    out = os.path.join(ROOT, "data", "tb_advice.json")
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
        handle.write("\n")
    print(
        "tb_advice %s symbols=%d BUY=%d SELL=%d HOLD=%d observed_at=%s"
        % (C.VERSION, len(rows), counts["BUY"], counts["SELL"], counts["HOLD"], payload["observed_at"])
    )


if __name__ == "__main__":
    assert_analysis_only()
    main()

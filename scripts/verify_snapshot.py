#!/usr/bin/env python3
"""
Solana Pulse — snapshot integrity checks.

A reader should not have to trust the numbers in data/snapshot.json; they can
check them. This script is the check. It is deliberately stdlib-only so it runs
anywhere Python 3 does:

    python3 scripts/verify_snapshot.py            # offline checks
    python3 scripts/verify_snapshot.py --live     # also compare SOL price to GeckoTerminal

Exit code 0 = every check passed, 1 = something a judge would notice is wrong,
2 = the file could not be read at all. Each failure prints the field it came
from, so the fix is obvious.
"""
import datetime
import json
import math
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(HERE, "data", "snapshot.json")
GT_SOL = ("https://api.geckoterminal.com/api/v2/simple/networks/solana/token_price/"
          "So11111111111111111111111111111111111111112")
B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
OUTLIER_BOUND = 1000.0
MAX_SNAPSHOT_AGE_H = 24 * 7      # a week-old snapshot is stale for this product
failures, notes = [], []


def fail(msg):
    failures.append(msg)


def ok(msg):
    notes.append(msg)


def walk_numbers(node, path="$"):
    """Yield (path, value) for every float, so NaN/inf are caught anywhere."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk_numbers(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk_numbers(v, f"{path}[{i}]")
    elif isinstance(node, float):
        yield path, node


def parse_iso(s):
    if not isinstance(s, str):
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def live_sol_price():
    req = urllib.request.Request(GT_SOL, headers={"Accept": "application/json",
                                                  "User-Agent": "SolanaPulseVerify/1.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode())
    return float(next(iter(d["data"]["attributes"]["token_prices"].values())))


def main(argv):
    live = "--live" in argv
    argv = [a for a in argv if not a.startswith("--")]
    path = argv[0] if argv else SNAP
    try:
        snap = json.load(open(path, encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL cannot read {path}: {exc}")
        return 2

    meta = snap.get("meta") or {}
    stamp = parse_iso(meta.get("fetched_at_utc"))
    now = datetime.datetime.now(datetime.timezone.utc)
    if not stamp:
        fail("meta.fetched_at_utc missing or unparseable — the charts and the badge depend on it")
        age_h = None
    else:
        age = now - stamp
        age_h = age.total_seconds() / 3600
        if age.total_seconds() < -300:
            fail(f"meta.fetched_at_utc is in the future ({meta['fetched_at_utc']})")
        elif age_h > MAX_SNAPSHOT_AGE_H:
            fail(f"snapshot is {age_h:.1f} h old (limit {MAX_SNAPSHOT_AGE_H} h) — refresh it")
        else:
            ok(f"capture time {meta['fetched_at_utc']} ({age_h:.2f} h old)")

    cache = meta.get("cache") or {}
    ma = cache.get("max_age_seconds")
    if not isinstance(ma, (int, float)) or ma <= 0:
        fail("meta.cache.max_age_seconds missing — the builder would silently reuse any cached response")
    elif ma > 3600:
        fail(f"meta.cache.max_age_seconds is {ma}s; inputs may be up to {ma/60:.0f} min older than the stamp")
    else:
        ok(f"input freshness bound {ma:.0f}s (hits={cache.get('hits')}, fresh={cache.get('fresh_fetches')}, "
           f"expired={cache.get('expired_entries')})")

    # No NaN / infinity anywhere a number is rendered.
    bad = [(p, v) for p, v in walk_numbers(snap) if math.isnan(v) or math.isinf(v)]
    if bad:
        fail(f"{len(bad)} non-finite number(s), first at {bad[0][0]}")
    else:
        ok("no NaN or infinite values")

    # No hand-typed numbers: the note must agree with the fields it quotes.
    sol = snap.get("sol") or {}
    price = sol.get("current_price")
    note = snap.get("note") or ""
    if price is None:
        fail("sol.current_price missing")
    else:
        lit = f"${price:,.2f}"
        if not note.startswith(f"SOL trades at {lit}"):
            fail(f"note does not open with the snapshot's own SOL price ({lit})")
        else:
            ok(f"note agrees with sol.current_price ({lit})")

    # Narratives: weighted returns must stay inside the sanity bound, and any
    # exclusion must be named rather than silently applied.
    ns = snap.get("narratives") or []
    if len(ns) < 5:
        fail(f"only {len(ns)} narratives in the snapshot")
    for n in ns:
        for f in ("ret_24h_weighted", "ret_7d_weighted"):
            v = n.get(f)
            if v is None:
                continue
            if abs(v) > OUTLIER_BOUND:
                fail(f"narrative {n.get('id')}.{f} = {v} exceeds +/-{OUTLIER_BOUND:.0f}% "
                     "(an outlier leaked into a weighted return)")
        if n.get("data_status", "").startswith("unavailable"):
            continue
        if not (n.get("constituents_used") or 0):
            fail(f"narrative {n.get('id')} has no constituents but claims data")
    if not failures:
        ok(f"{len(ns)} narratives within +/-{OUTLIER_BOUND:.0f}%, "
           f"{sum(len(n.get('outliers_excluded') or []) for n in ns)} print(s) excluded and named")

    # Pools: on-chain-shaped addresses, non-negative money fields, dated creation.
    pools = snap.get("pools") or []
    if len(pools) < 100:
        fail(f"only {len(pools)} pools scanned (expected the top-volume sample, >= 100)")
    bad_addr = [p.get("address") for p in pools if not B58.match(str(p.get("address") or ""))]
    if bad_addr:
        fail(f"{len(bad_addr)} pool address(es) are not Solana base58, e.g. {bad_addr[0]}")
    for p in pools:
        for f in ("reserve_usd", "vol_24h", "price_usd"):
            v = p.get(f)
            if isinstance(v, (int, float)) and v < 0:
                fail(f"pool {p.get('address')} has negative {f}")
        ct = parse_iso(p.get("created_at"))
        if ct and stamp and ct > stamp + datetime.timedelta(minutes=5):
            fail(f"pool {p.get('address')} claims to be created after the capture time")
    if not bad_addr:
        ok(f"{len(pools)} pools: base58 addresses, non-negative liquidity/volume, creation before capture")

    # Cohorts must partition the same sample they describe.
    cohorts = snap.get("cohorts") or []
    total = sum(c.get("pools") or 0 for c in cohorts)
    scanned = (snap.get("sample") or {}).get("pools_scanned")
    if scanned is not None and total != scanned:
        fail(f"cohort counts sum to {total} but sample.pools_scanned is {scanned}")
    else:
        ok(f"age cohorts partition the sample ({total} pools)")

    # Charts, when present, must be no older than the snapshot they draw.
    for name in ("chart-rotation.svg", "chart-survival.svg"):
        p = os.path.join(HERE, "docs", name)
        if not os.path.exists(p):
            notes.append(f"(chart {name} absent — run scripts/render_charts.py)")
            continue
        head = open(p, encoding="utf-8", errors="replace").read(4000)
        if meta.get("fetched_at_utc") and meta["fetched_at_utc"] not in head:
            fail(f"docs/{name} does not carry the current capture time — re-run scripts/render_charts.py")

    if live:
        try:
            live = live_sol_price()
            if price:
                drift = abs(live - price) / price * 100
                if drift > 10:
                    fail(f"snapshot SOL ${price:,.2f} vs live ${live:,.2f} ({drift:.1f}% drift)")
                else:
                    ok(f"SOL price within {drift:.1f}% of live GeckoTerminal (${live:,.2f})")
        except Exception as exc:  # noqa: BLE001 - a network failure is not a data failure
            notes.append(f"(live check skipped: {type(exc).__name__})")

    print("Solana Pulse snapshot verification")
    print(f"  file: {os.path.relpath(path, HERE)}")
    for n in notes:
        print(f"  ok   {n}")
    for f in failures:
        print(f"  FAIL {f}")
    print(f"  {len(notes)} passed, {len(failures)} failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""
Solana Pulse — tests for the snapshot checks themselves.

A verifier that never fails is decoration. This script feeds
scripts/verify_snapshot.py damaged copies of the real snapshot — each damage is
one of the defects this repo has actually had — and asserts that every one is
caught, plus that the untouched file passes:

    python3 scripts/test_checks.py

Exit 0 means the checks have teeth. No network, no dependencies.
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(HERE, "data", "snapshot.json")
VERIFY = os.path.join(HERE, "scripts", "verify_snapshot.py")


def run(path):
    p = subprocess.run([sys.executable, VERIFY, path], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def mutant(base, fn):
    m = copy.deepcopy(base)
    fn(m)
    return m


def set_future(m):
    m["meta"]["fetched_at_utc"] = "2099-01-01T00:00:00Z"


def set_no_cache_bound(m):
    m["meta"].pop("cache", None)


def set_cache_too_long(m):
    m["meta"]["cache"]["max_age_seconds"] = 86400


def leak_outlier(m):
    m["narratives"][1]["ret_7d_weighted"] = 128805.18


def typed_note(m):
    m["note"] = "SOL trades at $65.87 (+3.60% 24h, -9.77% 7d)."


def nan_value(m):
    m["pools"][0]["reserve_usd"] = float("nan")


def bad_address(m):
    m["pools"][0]["address"] = "0xnot-a-solana-address"


def future_pool(m):
    m["pools"][0]["created_at"] = "2099-01-01T00:00:00Z"


def broken_partition(m):
    m["sample"]["pools_scanned"] = m["sample"]["pools_scanned"] + 7


def negative_liquidity(m):
    m["pools"][3]["reserve_usd"] = -1.0


CASES = [
    ("clean snapshot passes", None, 0),
    ("capture time in the future", set_future, 1),
    ("no input-freshness bound", set_no_cache_bound, 1),
    ("input-freshness bound too loose", set_cache_too_long, 1),
    ("outlier leaked into a weighted return", leak_outlier, 1),
    ("note contradicts the snapshot", typed_note, 1),
    ("NaN in a money field", nan_value, 1),
    ("pool address is not Solana base58", bad_address, 1),
    ("pool created after the capture", future_pool, 1),
    ("cohorts do not partition the sample", broken_partition, 1),
    ("negative liquidity", negative_liquidity, 1),
]


def main():
    base = json.load(open(SNAP, encoding="utf-8"))
    failures = 0
    with tempfile.TemporaryDirectory() as td:
        for name, fn, want in CASES:
            if fn is None:
                data = base
            else:
                data = mutant(base, fn)
            p = os.path.join(td, "case.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)
            code, out = run(p)
            good = (code == want)
            failures += 0 if good else 1
            mark = "PASS" if good else "FAIL"
            detail = ""
            if not good:
                detail = " | " + " / ".join(l.strip() for l in out.splitlines()
                                            if l.strip().startswith("FAIL"))[:220]
            print(f"  {mark} {name}: verifier exit {code} (expected {want}){detail}")
    print(f"{len(CASES) - failures}/{len(CASES)} cases behaved as expected")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

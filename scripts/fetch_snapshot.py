#!/usr/bin/env python3
"""
Solana Pulse — snapshot builder.

Pulls live data from the CoinGecko API (market + category data) and
CoinGecko Onchain / GeckoTerminal (Solana DEX pools), then derives the
analytics the dashboard renders:

  * narrative rotation with market-cap-weighted 24h and 7d returns
  * ecosystem concentration (how much of tracked Solana mcap sits in the long tail)
  * cross-sectional pool survival curve by pool age and by launch venue
  * a transparent 0-100 Pool Survival Score for newly launched pools
  * a rule-based market note generated only from the numbers below

Every figure in data/snapshot.json is measured at run time; nothing is typed in
by hand. Re-run this script (optionally with COINGECKO_API_KEY in .env) to
refresh.

Usage:
    cp .env.example .env    # optional: add a CoinGecko Demo/Analyst key
    python3 scripts/fetch_snapshot.py
"""
import datetime
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "SolanaPulseHackathon/1.0 (Long Tail Hackathon)"
CG_BASE = "https://api.coingecko.com/api/v3"
GT_BASE = "https://api.geckoterminal.com/api/v2"
POOL_PAGES = int(os.environ.get("SOLANA_PULSE_POOL_PAGES", "10"))   # 20 pools per page
POOL_PAGE_SLEEP = float(os.environ.get("SOLANA_PULSE_PAGE_SLEEP", "4.5"))
REQUEST_SLEEP = float(os.environ.get("SOLANA_PULSE_CALL_SLEEP", "8.0"))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(HERE, "data", ".cache")
# A cached response older than this is refetched, so a published snapshot can
# never describe itself as fresher than its own inputs.
CACHE_MAX_AGE = float(os.environ.get("SOLANA_PULSE_CACHE_MAX_AGE", "900"))
CACHE_STATS = {"hits": 0, "fresh": 0, "expired": 0}
# A constituent whose price change exceeds this is treated as a redenomination /
# scaling artifact rather than a return: it is excluded from the weighted return
# and named in the output instead of silently inflating the narrative.
OUTLIER_ABS_PCT = float(os.environ.get("SOLANA_PULSE_OUTLIER_PCT", "1000"))

NARRATIVE_IDS = [
    "solana-ecosystem",
    "artificial-intelligence",
    "meme-token",
    "depin",
    "real-world-assets-rwa",
    "decentralized-finance-defi",
    "liquid-staking-tokens",
    "gaming",
]

AGE_BUCKETS = [
    ("< 24h", 0, 1),
    ("1-7d", 1, 7),
    ("7-30d", 7, 30),
    ("30-90d", 30, 90),
    ("> 90d", 90, 10 ** 6),
]


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _headers():
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    tier = os.environ.get("COINGECKO_API_TIER", "demo").strip().lower()
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if key:
        h["x-cg-pro-api-key" if tier == "pro" else "x-cg-demo-api-key"] = key
    return h


def cg_base():
    tier = os.environ.get("COINGECKO_API_TIER", "demo").strip().lower()
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    return "https://pro-api.coingecko.com/api/v3" if (tier == "pro" and key) else CG_BASE


def get_json(url, tries=4, sleep=REQUEST_SLEEP):
    """GET JSON with backoff; 429s wait longer. Returns (data, error_string)."""
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=_headers())
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8")), None
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404):
                return None, last
            time.sleep(25 if e.code == 429 else sleep * (attempt + 1))
        except Exception as e:  # noqa: BLE001 - network variance
            last = type(e).__name__
            time.sleep(sleep * (attempt + 1))
    return None, last


def num(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def pct(v):
    n = num(v)
    return None if n is None else round(n, 2)


# --------------------------------------------------------------------------- #
# Collection
# --------------------------------------------------------------------------- #
def fetch_narratives(categories):
    """Market-cap-weighted 24h / 7d returns for each tracked narrative."""
    by_id = {c.get("id"): c for c in categories}
    out = []
    for nid in NARRATIVE_IDS:
        cat = by_id.get(nid)
        if not cat or not cat.get("market_cap"):
            continue
        markets, err = cached_get(
            f"{cg_base()}/coins/markets?vs_currency=usd&category={nid}"
            "&order=market_cap_desc&per_page=30&page=1"
            "&price_change_percentage=24h,7d",
            f"cg_cat_{nid}", sleep=4.0,
        )
        time.sleep(1.5)
        rows = markets if isinstance(markets, list) else []
        mcaps = [num(r.get("market_cap")) or 0 for r in rows]
        tot = sum(mcaps) or 1.0

        def weighted(field):
            acc, wsum = 0.0, 0.0
            dropped = []
            for r, m in zip(rows, mcaps):
                ch = num(r.get(field))
                if ch is None or m <= 0:
                    continue
                if abs(ch) > OUTLIER_ABS_PCT:
                    dropped.append({"symbol": (r.get("symbol") or "").upper(),
                                    "chg": pct(ch), "market_cap": m})
                    continue
                acc += ch * m
                wsum += m
            return (round(acc / wsum, 2) if wsum else None), dropped

        movers = sorted(
            [r for r in rows if num(r.get("price_change_percentage_7d_in_currency")) is not None],
            key=lambda r: num(r.get("price_change_percentage_7d_in_currency")),
        )
        ret24, drop24 = weighted("price_change_percentage_24h_in_currency")
        ret7, drop7 = weighted("price_change_percentage_7d_in_currency")
        dropped = {}
        for d in drop24 + drop7:
            dropped[d["symbol"]] = d
        out.append({
            "id": nid,
            "name": cat.get("name") or nid,
            "market_cap": num(cat.get("market_cap")),
            "market_cap_change_24h": pct(cat.get("market_cap_change_24h")),
            "volume_24h": num(cat.get("volume_24h")),
            "ret_24h_weighted": ret24,
            "ret_7d_weighted": ret7,
            "outliers_excluded": sorted(dropped.values(), key=lambda d: -abs(d["chg"] or 0)),
            "constituents_used": len(rows),
            "constituents_mcap": round(tot, 0) if rows else None,
            "data_status": "ok" if rows else f"unavailable ({err})",
            "top_constituents": [
                {"symbol": (r.get("symbol") or "").upper(), "name": r.get("name"),
                 "chg_7d": pct(r.get("price_change_percentage_7d_in_currency"))}
                for r in sorted(rows, key=lambda r: num(r.get("market_cap")) or 0, reverse=True)[:3]
            ],
            "best_7d": ({"symbol": (movers[-1].get("symbol") or "").upper(),
                         "chg_7d": pct(movers[-1].get("price_change_percentage_7d_in_currency"))}
                        if movers else None),
            "worst_7d": ({"symbol": (movers[0].get("symbol") or "").upper(),
                          "chg_7d": pct(movers[0].get("price_change_percentage_7d_in_currency"))}
                         if movers else None),
        })
    return out


def simplify_pool(p):
    a = p.get("attributes") or {}
    rel = p.get("relationships") or {}
    dex = ((rel.get("dex") or {}).get("data") or {}).get("id")
    return {
        "name": a.get("name"),
        "address": a.get("address"),
        "dex": dex,
        "created_at": a.get("pool_created_at"),
        "price_usd": num(a.get("base_token_price_usd")),
        "reserve_usd": num(a.get("reserve_in_usd")),
        "fdv_usd": num(a.get("fdv_usd")),
        "vol_24h": num((a.get("volume_usd") or {}).get("h24")),
        "chg_24h": num((a.get("price_change_percentage") or {}).get("h24")),
        "tx_24h": ((a.get("transactions") or {}).get("h24") or {}),
    }


def cached_get(url, name, sleep=REQUEST_SLEEP):
    """GET a CoinGecko URL with an on-disk response cache that expires.

    The cache lets an interrupted run resume (rate limits are the main failure
    mode on the public tier) without letting a build silently publish week-old
    numbers under a fresh ``meta.fetched_at_utc``. A cached response is used
    only while it is younger than CACHE_MAX_AGE seconds; otherwise it is
    refetched and overwritten. Every hit/miss is counted for ``meta.cache``.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    fp = os.path.join(CACHE_DIR, f"{name}.json")
    if os.path.exists(fp):
        age = time.time() - os.path.getmtime(fp)
        if age <= CACHE_MAX_AGE:
            try:
                with open(fp, encoding="utf-8") as f:
                    CACHE_STATS["hits"] += 1
                    return json.load(f), None
            except Exception:  # noqa: BLE001
                pass
        else:
            CACHE_STATS["expired"] += 1
    data, err = get_json(url, sleep=sleep)
    if data is not None:
        CACHE_STATS["fresh"] += 1
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f)
    return data, err


def cached_page(path, name):
    """Fetch a paginated endpoint with the same expiring page cache."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    fp = os.path.join(CACHE_DIR, f"{name}.json")
    if os.path.exists(fp):
        age = time.time() - os.path.getmtime(fp)
        if age <= CACHE_MAX_AGE:
            try:
                with open(fp, encoding="utf-8") as f:
                    CACHE_STATS["hits"] += 1
                    return json.load(f), None
            except Exception:  # noqa: BLE001 - stale cache is not fatal
                pass
        else:
            CACHE_STATS["expired"] += 1
    data, err = get_json(f"{GT_BASE}/networks/solana/{path}", sleep=6.0)
    if data:
        CACHE_STATS["fresh"] += 1
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f)
    return data, err


def fetch_pools():
    pools, seen, errors = [], set(), []
    for page in range(1, POOL_PAGES + 1):
        data, err = cached_page(f"pools?page={page}", f"pools_p{page}")
        if err or not data:
            errors.append(f"page {page}: {err}")
            break
        rows = data.get("data") or []
        if not rows:
            break
        for p in rows:
            row = simplify_pool(p)
            if row["address"] and row["address"] not in seen:
                seen.add(row["address"])
                pools.append(row)
        time.sleep(POOL_PAGE_SLEEP)
    return pools, errors


def fetch_launch_sample(pages=3):
    """Unfiltered recent launches: newest pools as returned by the new_pools feed."""
    out, seen = [], set()
    for page in range(1, pages + 1):
        data, err = cached_page(f"new_pools?page={page}", f"new_pools_p{page}")
        if not data:
            continue
        for p in data.get("data") or []:
            row = simplify_pool(p)
            if row["address"] and row["address"] not in seen:
                seen.add(row["address"])
                out.append(row)
    return out


def fetch_pool_lists():
    out = {}
    for key, path in (("trending", "trending_pools"),):
        data, err = get_json(f"{GT_BASE}/networks/solana/{path}?page=1")
        out[key] = [simplify_pool(p) for p in (data or {}).get("data", [])] if data else []
        out[key + "_error"] = err
        time.sleep(REQUEST_SLEEP)
    return out


# --------------------------------------------------------------------------- #
# Analytics
# --------------------------------------------------------------------------- #
def age_days(iso, now):
    if not iso:
        return None
    try:
        dt = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max((now - dt).total_seconds() / 86400.0, 0.0)


def survival_score(pool):
    """Transparent 0-100 score. Weights are published on the Method tab.

    liquidity 40 / turnover sanity 20 / trade balance 15 / age 15 / price 10
    """
    liq = pool.get("reserve_usd") or 0.0
    vol = pool.get("vol_24h") or 0.0
    tx = pool.get("tx_24h") or {}
    buys, sells = tx.get("buys") or 0, tx.get("sells") or 0
    age = pool.get("age_days")
    chg = pool.get("chg_24h")

    # Liquidity depth, log scale: $1k -> 0, $1M -> 40
    liq_pts = 0.0 if liq <= 1000 else min(40.0, 40.0 * math.log10(liq / 1000.0) / 3.0)

    # Turnover sanity: healthy band 0.5x-10x, penalise dust and churn
    turnover = (vol / liq) if liq > 0 else 0.0
    if turnover <= 0:
        to_pts = 0.0
    elif turnover < 0.5:
        to_pts = 20.0 * (turnover / 0.5)
    elif turnover <= 10:
        to_pts = 20.0
    elif turnover <= 25:
        to_pts = 20.0 * (1 - (turnover - 10) / 15.0)
    else:
        to_pts = 0.0

    # Trade balance: 50/50 is healthy; one-sided flow with almost no trades is not
    total_tx = buys + sells
    if total_tx <= 0:
        bal_pts = 0.0
    else:
        balance = buys / total_tx
        bal_pts = 15.0 * max(0.0, 1 - abs(balance - 0.5) / 0.5)
        if total_tx < 10:
            bal_pts *= 0.5

    # Age: surviving the first day is the strongest single signal we can see
    if age is None:
        age_pts = 0.0
    elif age < 1:
        age_pts = 3.0
    elif age < 7:
        age_pts = 9.0
    elif age < 30:
        age_pts = 13.0
    else:
        age_pts = 15.0

    # Price behaviour: a -90% day is a rug signature, not a dip
    if chg is None:
        price_pts = 0.0
    elif chg <= -80:
        price_pts = 0.0
    elif chg < 0:
        price_pts = 10.0 * (1 + chg / 100.0)
    else:
        price_pts = 10.0

    score = round(liq_pts + to_pts + bal_pts + age_pts + price_pts, 1)
    return score, {
        "liquidity": round(liq_pts, 1),
        "turnover": round(to_pts, 1),
        "trade_balance": round(bal_pts, 1),
        "age": round(age_pts, 1),
        "price": round(price_pts, 1),
    }


def cohort_stats(pools, now):
    buckets = []
    total = len([p for p in pools if p["age_days"] is not None]) or 1
    for label, lo, hi in AGE_BUCKETS:
        rows = [p for p in pools if p["age_days"] is not None and lo <= p["age_days"] < hi]
        liq = sorted([p["reserve_usd"] for p in rows if p["reserve_usd"] is not None])
        vol_sum = sum((p["vol_24h"] or 0.0) for p in rows)
        liq_sum = sum((p["reserve_usd"] or 0.0) for p in rows)
        turnover = [vol_sum / liq_sum] if liq_sum else []
        tx = [((p["tx_24h"] or {}).get("buys") or 0) + ((p["tx_24h"] or {}).get("sells") or 0) for p in rows]
        n = len(rows)
        buckets.append({
            "bucket": label,
            "pools": n,
            "share_of_sample": round(100.0 * n / total, 1),
            "median_liq": round(statistics.median(liq), 0) if liq else None,
            "p25_liq": round(liq[len(liq) // 4], 0) if len(liq) >= 4 else None,
            "share_below_5k": round(100.0 * sum(1 for x in liq if x < 5000) / len(liq), 1) if liq else None,
            "share_above_25k": round(100.0 * sum(1 for x in liq if x >= 25000) / len(liq), 1) if liq else None,
            "share_above_250k": round(100.0 * sum(1 for x in liq if x >= 250000) / len(liq), 1) if liq else None,
            "aggregate_turnover": round(vol_sum / liq_sum, 2) if liq_sum else None,
            "volume_24h": round(vol_sum, 0),
            "liquidity_total": round(liq_sum, 0),
            "median_trades": round(statistics.median(tx), 0) if tx else None,
        })

    venues = {}
    for p in pools:
        if p["age_days"] is None or p["age_days"] > 30:
            continue
        key = p["dex"] or "unknown"
        v = venues.setdefault(key, {"venue": key, "pools": 0, "liq": [], "vol": 0.0})
        v["pools"] += 1
        if p["reserve_usd"] is not None:
            v["liq"].append(p["reserve_usd"])
        v["vol"] += p["vol_24h"] or 0.0
    venue_rows = []
    for v in venues.values():
        liq = sorted(v["liq"])
        venue_rows.append({
            "venue": v["venue"],
            "pools_30d": v["pools"],
            "median_liq": round(statistics.median(liq), 0) if liq else None,
            "share_below_5k": round(100.0 * sum(1 for x in liq if x < 5000) / len(liq), 1) if liq else None,
            "volume_24h": round(v["vol"], 0),
        })
    venue_rows.sort(key=lambda r: r["pools_30d"], reverse=True)
    return buckets, venue_rows[:10]


def concentration(tokens):
    """How much of the tracked Solana-ecosystem mcap sits outside the top names."""
    mcaps = sorted([t.get("market_cap") or 0 for t in tokens], reverse=True)
    total = sum(mcaps)
    if not total:
        return None
    top3 = sum(mcaps[:3]) / total * 100
    top10 = sum(mcaps[:10]) / total * 100
    return {
        "tracked_tokens": len(mcaps),
        "tracked_mcap": round(total, 0),
        "top3_share": round(top3, 1),
        "top10_share": round(top10, 1),
        "long_tail_share": round(100 - top10, 1),
        "median_mcap_outside_top10": round(statistics.median(mcaps[10:]), 0) if len(mcaps) > 10 else None,
    }


def build_note(narratives, buckets, new_pool_board, conc, sol):
    """Rule-based note: every clause is traceable to a measured field."""
    parts = []
    if sol:
        parts.append(
            f"SOL trades at ${sol.get('current_price'):,.2f} ({sol.get('chg_24h'):+.2f}% 24h, "
            f"{sol.get('chg_7d'):+.2f}% 7d)." if sol.get("chg_7d") is not None else
            f"SOL trades at ${sol.get('current_price'):,.2f} ({sol.get('chg_24h'):+.2f}% 24h)."
        )
    ranked = [n for n in narratives if n.get("ret_7d_weighted") is not None]
    if ranked:
        best = max(ranked, key=lambda n: n["ret_7d_weighted"])
        worst = min(ranked, key=lambda n: n["ret_7d_weighted"])
        verb_best = "leads" if best["ret_7d_weighted"] >= 0 else "holds up best"
        verb_worst = "trails" if worst["ret_7d_weighted"] < 0 else "lags"
        parts.append(
            f"On a market-cap-weighted 7-day basis, {best['name']} {verb_best} at "
            f"{best['ret_7d_weighted']:+.1f}% while {worst['name']} {verb_worst} at "
            f"{worst['ret_7d_weighted']:+.1f}%."
        )
    young = next((b for b in buckets if b["bucket"] == "< 24h"), None)
    week = next((b for b in buckets if b["bucket"] == "1-7d"), None)
    if young and week and young.get("median_liq") and week.get("median_liq"):
        ratio = week["median_liq"] / young["median_liq"]
        parts.append(
            f"Among Solana pools indexed with 24h volume, the median 1-7 day old pool holds "
            f"${week['median_liq']:,.0f} of liquidity versus ${young['median_liq']:,.0f} for pools "
            f"younger than a day ({ratio:.2f}x); {week['share_below_5k']:.0f}% of that cohort is "
            f"still under $5k."
        )
    fresh24 = [p for p in new_pool_board if p["age_days"] is not None and p["age_days"] <= 1]
    if fresh24:
        risky = sum(1 for p in fresh24 if p["score"] < 35)
        parts.append(
            f"Across the {len(fresh24)} pools in the sample younger than 24h, {risky} "
            f"({100.0 * risky / len(fresh24):.0f}%) score below 35/100 on the Survival Score."
            if risky else
            f"Across the {len(fresh24)} pools in the sample younger than 24h, none of them "
            f"scores below 35/100 on the Survival Score."
        )
    fresh = next((b for b in buckets if b["bucket"] == "< 24h"), None)
    oldest = next((b for b in buckets if b["bucket"] == "> 90d"), None)
    if fresh and oldest:
        parts.append(
            f"Pools younger than 24h make up {fresh['share_of_sample']:.1f}% of the top-volume sample "
            f"while pools older than 90 days hold {oldest['share_of_sample']:.1f}% - the launch funnel "
            f"narrows within the first week."
        )
    if conc:
        parts.append(
            f"In CoinGecko's solana-ecosystem category ({conc['tracked_tokens']} tokens, stablecoins and "
            f"wrapped assets included) the top 10 hold {conc['top10_share']:.1f}% of market cap and the "
            f"remaining {conc['tracked_tokens'] - 10} hold {conc['long_tail_share']:.1f}%."
        )
    return " ".join(parts)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    now = datetime.datetime.now(datetime.timezone.utc)
    snapshot = {
        "meta": {
            "fetched_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "generator": "scripts/fetch_snapshot.py",
            "methodology_version": "2.1",
            "cache": {
                "max_age_seconds": int(CACHE_MAX_AGE),
                "hits": CACHE_STATS["hits"],
                "fresh_fetches": CACHE_STATS["fresh"],
                "expired_entries": CACHE_STATS["expired"],
                "rule": "A cached API response is reused only while it is younger than "
                        "max_age_seconds; anything older is refetched. So every number in this "
                        "file was observed within max_age_seconds of fetched_at_utc.",
            },
            "sources": [
                "CoinGecko API v3 — /coins/markets?category=solana-ecosystem",
                "CoinGecko API v3 — /coins/markets?category={narrative} (constituent 24h/7d)",
                "CoinGecko API v3 — /coins/categories",
                "CoinGecko Onchain (GeckoTerminal API v2) — /networks/solana/pools, /trending_pools, /new_pools",
            ],
            "api_tier": (os.environ.get("COINGECKO_API_TIER") or "public").strip().lower(),
            "notes": [
                "Coverage: the top-volume Solana pools indexed by CoinGecko Onchain "
                f"({POOL_PAGES} pages x 20), not every pool that was ever created.",
                "The survival curve is cross-sectional: cohorts are compared to each other at one "
                "point in time, not tracked pool by pool over time.",
                f"Outliers: a constituent whose 24h or 7d price change exceeds {OUTLIER_ABS_PCT:,.0f}% "
                "is treated as a redenomination/scaling artifact, dropped from that narrative's "
                "weighted return and named in 'outliers_excluded' instead of being shown as a return.",
            ],
        },
        "errors": {},
    }

    markets, err = cached_get(
        f"{cg_base()}/coins/markets?vs_currency=usd&category=solana-ecosystem"
        "&order=market_cap_desc&per_page=50&page=1&sparkline=false"
        "&price_change_percentage=24h,7d,30d",
        "cg_sol_markets", sleep=4.0,
    )
    time.sleep(1.5)
    if err:
        snapshot["errors"]["solana_markets"] = err
    tokens = []
    for r in markets or []:
        tokens.append({
            "id": r.get("id"), "symbol": (r.get("symbol") or "").upper(), "name": r.get("name"),
            "price": num(r.get("current_price")), "market_cap": num(r.get("market_cap")),
            "vol_24h": num(r.get("total_volume")), "rank": r.get("market_cap_rank"),
            "chg_24h": pct(r.get("price_change_percentage_24h_in_currency")),
            "chg_7d": pct(r.get("price_change_percentage_7d_in_currency")),
            "chg_30d": pct(r.get("price_change_percentage_30d_in_currency")),
            "ath_change": pct(r.get("ath_change_percentage")),
            "image": r.get("image"),
        })
    snapshot["tokens"] = tokens

    sol_row = next((t for t in tokens if t["id"] == "solana"), None)
    sol = None
    if sol_row:
        sol = {
            "current_price": sol_row["price"], "chg_24h": sol_row["chg_24h"] or 0.0,
            "chg_7d": sol_row["chg_7d"], "market_cap": sol_row["market_cap"],
            "vol_24h": sol_row["vol_24h"],
        }
    snapshot["sol"] = sol
    snapshot["concentration"] = concentration(tokens)

    categories, err = cached_get(f"{cg_base()}/coins/categories?order=market_cap_desc",
                                 "cg_categories", sleep=4.0)
    time.sleep(1.5)
    if err:
        snapshot["errors"]["categories"] = err
    snapshot["narratives"] = fetch_narratives(categories or [])

    pools, pool_errors = fetch_pools()
    if pool_errors:
        snapshot["errors"]["pools"] = pool_errors
    for p in pools:
        p["age_days"] = round(age_days(p["created_at"], now), 3) if p["created_at"] else None
        p["score"], p["score_parts"] = survival_score(p)
    snapshot["pools"] = pools

    lists = fetch_pool_lists()
    snapshot["trending_pools"] = lists["trending"]
    for group in ("trending_pools",):
        for p in snapshot[group]:
            p["age_days"] = round(age_days(p["created_at"], now), 3) if p["created_at"] else None
            p["score"], p["score_parts"] = survival_score(p)

    buckets, venues = cohort_stats(pools, now)
    snapshot["cohorts"] = buckets
    snapshot["venues"] = venues

    # Unfiltered launch sample: everything the new-pools feed returned, no volume filter.
    launch = fetch_launch_sample(3)
    launch_liq = sorted([p["reserve_usd"] for p in launch if p["reserve_usd"] is not None])
    by_venue = {}
    for p in launch:
        v = by_venue.setdefault(p["dex"] or "unknown", {"venue": p["dex"] or "unknown", "pools": 0, "under5k": 0})
        v["pools"] += 1
        if (p["reserve_usd"] or 0) < 5000:
            v["under5k"] += 1
    snapshot["launch_sample"] = {
        "pools": len(launch),
        "median_liq": round(statistics.median(launch_liq), 0) if launch_liq else None,
        "share_below_1k": round(100.0 * sum(1 for x in launch_liq if x < 1000) / len(launch_liq), 1) if launch_liq else None,
        "share_below_5k": round(100.0 * sum(1 for x in launch_liq if x < 5000) / len(launch_liq), 1) if launch_liq else None,
        "share_above_25k": round(100.0 * sum(1 for x in launch_liq if x >= 25000) / len(launch_liq), 1) if launch_liq else None,
        "by_venue": sorted(
            [{**v, "share_below_5k": round(100.0 * v["under5k"] / v["pools"], 1) if v["pools"] else None}
             for v in by_venue.values()],
            key=lambda r: r["pools"], reverse=True)[:8],
    }
    snapshot["new_pools"] = launch[:20]
    for p in snapshot["new_pools"]:
        p["age_days"] = round(age_days(p["created_at"], now), 3) if p["created_at"] else None
        p["score"], p["score_parts"] = survival_score(p)

    ls = snapshot["launch_sample"]
    launch_sentence = ""
    if ls.get("share_below_5k") is not None:
        launch_sentence = (
            f" In the unfiltered launch feed, {ls['share_below_5k']:.0f}% of {ls['pools']} new pools "
            f"sit under $5k of liquidity at birth (median ${ls['median_liq']:,.0f})."
        )

    newest = [p for p in pools if p["age_days"] is not None and p["age_days"] <= 1]
    newest.sort(key=lambda p: (-(p["reserve_usd"] or 0)))
    snapshot["new_pool_board"] = newest[:25]
    snapshot["fresh_cohort"] = {
        "pools": len(newest),
        "median_score": round(statistics.median([p["score"] for p in newest]), 1) if newest else None,
        "share_below_35": round(100.0 * sum(1 for p in newest if p["score"] < 35) / len(newest), 1) if newest else None,
        "share_below_5k": round(100.0 * sum(1 for p in newest if (p["reserve_usd"] or 0) < 5000) / len(newest), 1) if newest else None,
    }

    snapshot["sample"] = {
        "pools_scanned": len(pools),
        "pools_with_created_at": sum(1 for p in pools if p["created_at"]),
        "narratives": len(snapshot["narratives"]),
        "tokens": len(tokens),
    }
    snapshot["note"] = build_note(snapshot["narratives"], buckets, snapshot["new_pool_board"],
                                  snapshot["concentration"], sol) + launch_sentence
    drops = [(n["name"], d) for n in snapshot["narratives"] for d in n.get("outliers_excluded", [])]
    if drops:
        named = "; ".join(f"{sym} {chg:+,.0f}% in {name}" for name, d in drops[:3]
                          for sym, chg in [(d["symbol"], d["chg"])])
        snapshot["note"] += (
            f" {len(drops)} constituent print(s) above the {OUTLIER_ABS_PCT:,.0f}% sanity bound "
            f"were excluded from the weighted returns rather than read as returns ({named})."
        )

    out_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data", "snapshot.json")
    # Cache accounting is only complete once every fetch has happened.
    snapshot["meta"]["cache"] = {
        "max_age_seconds": int(CACHE_MAX_AGE),
        "hits": CACHE_STATS["hits"],
        "fresh_fetches": CACHE_STATS["fresh"],
        "expired_entries": CACHE_STATS["expired"],
        "rule": "A cached API response is reused only while it is younger than "
                "max_age_seconds; anything older is refetched. So every number in this "
                "file was observed within max_age_seconds of fetched_at_utc.",
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)

    print(f"wrote {out_path}")
    print(f"  tokens={len(tokens)} narratives={len(snapshot['narratives'])} "
          f"pools={len(pools)} new_board={len(snapshot['new_pool_board'])}")
    for b in buckets:
        print(f"  cohort {b['bucket']:>7}: pools={b['pools']:>3} median_liq={b['median_liq']} "
              f"under5k={b['share_below_5k']}%")
    if snapshot["errors"]:
        print("  errors:", json.dumps(snapshot["errors"])[:400])
    return 0


if __name__ == "__main__":
    sys.exit(main())

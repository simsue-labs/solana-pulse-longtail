# Solana Pulse — Narrative Rotation & Launch Survival Lab

**Live app → https://simsue-labs.github.io/solana-pulse-longtail/**

Built during the **Long Tail: Analytics, Data & Media with Coingecko Data** hackathon (December 1–15, 2026), Solana track.

**What it is.** One static page that answers three questions a Solana trader asks in the same minute: which narrative is being bought, whether a freshly launched pool is real, and what an address actually holds.

**Why CoinGecko data.** Narrative rotation needs market-cap-weighted returns across category constituents, and launch survival needs pool-level liquidity, volume and creation time — both come from the CoinGecko API and CoinGecko Onchain (GeckoTerminal), which is why the whole product is one data pipeline plus one view.

**How to check it without a key.** Open the live app (the committed snapshot renders immediately), or in a clone run `python3 scripts/verify_snapshot.py --live` — it re-checks every claim the page makes against the snapshot and against the live SOL price, and `python3 scripts/test_checks.py` proves those checks catch damaged data.

Solana traders ask three questions in the same minute: *which narrative is being bought?*, *is this new pool real?*, and *what am I actually holding?* Solana Pulse answers all three in one static page — no backend, no key required to review it.

![Narrative rotation, drawn from the committed snapshot](docs/chart-rotation.png)

![Launch survival by pool age, drawn from the committed snapshot](docs/chart-survival.png)

---

## Data freshness and integrity (added 2026-12-11)

A dashboard that shows week-old numbers under a live-looking page is the failure mode this section exists to prevent. Three rules are enforced in code, and each one has a check a reviewer can run.

1. **No number is older than 15 minutes at capture time.** The builder keeps a build cache so a rate-limited run can resume, but `cached_get`/`cached_page` reuse a cached response only while it is younger than `meta.cache.max_age_seconds` (900 s by default); anything older is refetched. `meta.cache` records how many responses were hits, fresh fetches and expired, and the shipped snapshot was rebuilt with **22 responses reused from inside that window and 0 expired entries**. The header badge in the app shows the actual age (e.g. `snapshot · 12 min old`) computed in the browser from `meta.fetched_at_utc`.
2. **Absurd prints are excluded and named, never silently averaged in.** A constituent whose 24h or 7d change exceeds ±1,000% is a redenomination/scaling artifact, not a return. It is dropped from that narrative's weighted return and listed in `narratives[].outliers_excluded`; the generated note says how many were excluded. This is not hypothetical: before the rule, one constituent (`SC`, +6,176,125% over 7 days) pushed the Meme narrative's 7d weighted return to **+128,805%**, and the generated note printed it. After the rule, the same capture reads **−11.5%** and the note names the exclusion.
3. **The snapshot is rebuilt every 6 hours and the build is gated.** `.github/workflows/refresh.yml` runs `scripts/fetch_snapshot.py` → `scripts/render_charts.py` → `scripts/verify_snapshot.py` → `scripts/test_checks.py` on a 6-hour cron and commits only when the numbers changed. The gate comes after the redraw on purpose: `verify_snapshot.py` checks that the committed SVGs carry the capture time of the snapshot they illustrate, so verifying first would fail on exactly the refreshes that change the data. A failed check fails the job and no data is committed, so the repository keeps the last good snapshot instead of publishing a broken one. Evidence it runs: [run 48675436077](https://github.com/simsue-labs/solana-pulse-longtail/actions/runs/48675436077) rebuilt, verified and committed `483339a` (capture `2026-12-10T23:45Z`, 198 pools).

What a reviewer can run in a clone (no key, no network beyond one optional price check):

```bash
python3 scripts/verify_snapshot.py --live
# Solana Pulse snapshot verification
#   ok   capture time 2026-12-10T23:20:36Z (0.05 h old)
#   ok   input freshness bound 900s (hits=22, fresh=0, expired=0)
#   ok   no NaN or infinite values
#   ok   note agrees with sol.current_price ($57.92)
#   ok   7 narratives within +/-1000%, 1 print(s) excluded and named
#   ok   199 pools: base58 addresses, non-negative liquidity/volume, creation before capture
#   ok   age cohorts partition the sample (199 pools)
#   ok   SOL price within 1.6% of live GeckoTerminal ($58.85)
#   8 passed, 0 failed

python3 scripts/test_checks.py
# 11/11 cases behaved as expected
```

`test_checks.py` mutates the real snapshot eleven ways — a future capture time, a missing freshness bound, a loosened bound, an outlier leaked back into a weighted return, a note that contradicts its own data, NaN, a non-base58 address, a pool created after the capture, a broken cohort partition, negative liquidity — and fails unless the verifier catches every one and passes the clean file.

The two charts above are generated by `python3 scripts/render_charts.py` from the same snapshot (SVG with the standard library, PNG with Pillow), and each one stamps its capture time into the image so a stale picture is recognisable as stale.

---

## What it does

### 1. Narrative rotation (not just a leaderboard)
Seven Solana-relevant narratives (AI, Meme, DePIN, RWA, DeFi, Liquid Staking, Gaming) are rebuilt from their **top 30 constituents**: a market-cap-weighted 24h and 7d return per narrative, plotted in a rotation quadrant so you can see the difference between a narrative with momentum and one merely bouncing after a drawdown.

![Rotation quadrant and generated note](docs/screenshot-rotation.png)

A **generated market note** turns the measured fields into plain sentences (SOL price and 7d move, which narrative holds up best, the liquidity gap between fresh and one-week-old pools, how much of the ecosystem sits in the long tail). Every clause is computed from the data file, never typed by hand — copy it with one button.

### 2. Launch Survival Lab
Memecoin launches are cheap; liquidity that survives is not. The lab compares:

- **age cohorts** of the top-volume Solana pools (`< 24h`, `1–7d`, `7–30d`, `30–90d`, `> 90d`) — median and 25th-percentile liquidity, share under $5k / above $25k / above $250k, median turnover, median trade count;
- the **unfiltered launch feed** — every pool the newest-pools endpoint returns, i.e. the population a trader sees at launch;
- a published **0–100 Survival Score** per fresh pool.

![Survival lab](docs/screenshot-lab.png)

![Movers](docs/screenshot-movers.png)

![Method and limitations](docs/screenshot-method.png)

**Survival Score weights** (all visible in the app's Method tab):

| Component | Points | Rule |
|---|---|---|
| Liquidity depth | 0–40 | log scale, $1k → 0, $1M → 40 |
| Turnover sanity | 0–20 | 24h volume ÷ liquidity; 0.5×–10× full marks, dust and churn penalised |
| Trade balance | 0–15 | buys ÷ (buys + sells) near 0.5 scores best; one-sided tape with <10 trades is halved |
| Age | 0–15 | surviving 24h / 7d / 30d is the strongest observable signal |
| Price behaviour | 0–10 | a −80% day is a rug signature, not a dip |

### 3. Movers and the long tail
50 tracked Solana tokens with 24h / 7d / 30d performance, filterable to **the long tail only** (outside the top 10 by market cap) — useful when you want to see what small caps are doing without the majors dominating the screen.

### 4. Live wallet inspector
Paste a Solana address (or connect Phantom) and the app reads mainnet directly: SOL balance, SPL token accounts with mint and amount, recent signature count — with the SOL balance priced by the CoinGecko SOL ticker.

---

## How the CoinGecko API is used

| Endpoint | What it powers |
|---|---|
| `/coins/markets?category=solana-ecosystem&price_change_percentage=24h,7d,30d` | SOL ticker, 50-token movers table, long-tail concentration |
| `/coins/markets?category={narrative}&price_change_percentage=24h,7d` | market-cap-weighted 24h and 7d returns per narrative (rotation quadrant) |
| `/coins/categories` | narrative market caps, 24h changes and volumes |
| CoinGecko Onchain · GeckoTerminal `/networks/solana/pools`, `/trending_pools`, `/new_pools` | pool liquidity, 24h volume, trade counts, pool creation time (cohorts, venue table, Survival Score) |

A **Demo or Analyst key is optional**: `data/snapshot.json` is a real capture committed to the repo, so a judge can open the app and inspect live-shaped data immediately. The committed snapshot was taken with a CoinGecko **Analyst** key against `pro-api.coingecko.com` (`meta.fetched_at_utc` records the capture time). With a key, **Live prices** refreshes the SOL price and every token row in the browser; the key stays in `localStorage` and is never committed.

## How Solana is used

- Solana **mainnet RPC**: `getBalance`, `getTokenAccountsByOwner` (jsonParsed, SPL Token program), `getSignaturesForAddress` for the wallet inspector.
- **Phantom** wallet connect for the user's own address.
- Every pool, venue and figure in the lab is a Solana mainnet object: pool address, DEX venue id, token mint and pool creation slot time.

Read-only. Nothing is signed or written on-chain.

---

## Run it locally

```bash
git clone https://github.com/simsue-labs/solana-pulse-longtail.git
cd solana-pulse-longtail

# 1. (optional) refresh the data with your own CoinGecko key
cp .env.example .env          # add COINGECKO_API_KEY / COINGECKO_API_TIER
python3 scripts/fetch_snapshot.py

# 2. serve the static site
python3 -m http.server 8080
# open http://localhost:8080
```

No build step, no dependencies beyond Python 3 (standard library only) for the data script and a CDN copy of Chart.js for the page.

### Data pipeline

`scripts/fetch_snapshot.py` is the whole backend:

1. pulls Solana ecosystem markets, categories and per-narrative constituents from the CoinGecko API;
2. pulls Solana pools (top-volume pages, trending, newest) from CoinGecko Onchain / GeckoTerminal;
3. computes narrative weighted returns, concentration, age cohorts, venue stats, the Survival Score and the market note;
4. writes `data/snapshot.json` with a `meta` block recording the capture time, sources and coverage caveats.

Responses are cached in `data/.cache/` during a build so a run can resume without re-hitting rate limits — **but the cache expires**: an entry is reused only while it is younger than `meta.cache.max_age_seconds` (15 min), so a resumed run can never publish numbers older than that under a fresh timestamp. Nothing in `data/snapshot.json` is hand-written, and `scripts/verify_snapshot.py` re-checks that claim (including that the generated note agrees with the fields it quotes).

After a refresh, `python3 scripts/render_charts.py` redraws the two repository charts; `python3 scripts/test_checks.py` proves the verifier still catches the defect classes this repo has actually had.

---

## Method and limits (also in the app)

- **Coverage.** The pool sample is the highest-volume Solana pools the public API returns (up to 200 pools, 10 pages x 20, on the free tier). Pools with no 24h volume are not in it, so the sample is survivorship-biased by construction — the lab says so on the page.
- **Cross-section, not tracking.** Cohorts are compared at one instant; individual pools are not followed over time.
- **Weighted returns** are the market-cap-weighted return of each narrative's top 30 constituents — a momentum proxy, not a tradable index. A constituent printing more than ±1,000% in the window is treated as a redenomination artifact and excluded by name (`outliers_excluded`), not smoothed away.
- **No fabricated numbers.** Every value in the UI is read from `data/snapshot.json` or from a live API/RPC call made in the browser.
- **Freshness is measured, not asserted.** The app prints the snapshot's age next to the badge, the builder refuses to reuse an input older than 15 minutes, and the 6-hour rebuild is gated on the checks above.

## Attribution

Market, category and on-chain pool data by [CoinGecko API](https://www.coingecko.com/en/api). On-chain reads by the public Solana mainnet RPC. Charting by Chart.js.

## Demo video

[![Solana Pulse demo](https://i.ytimg.com/vi/pQf5QAD5kO4/hqdefault.jpg)](https://www.youtube.com/watch?v=pQf5QAD5kO4)

**2:37 English walkthrough → https://www.youtube.com/watch?v=pQf5QAD5kO4**

**60-second version, no narration needed → [`docs/solana-pulse-60s.mp4`](docs/solana-pulse-60s.mp4)** (1600×900, captioned, silent). It is generated from this repository, not screen-recorded: `python3 scripts/build_demo_video.py` (in this repo) redraws every frame from `data/snapshot.json` and the real stdout of `scripts/verify_snapshot.py`, so the clip cannot show a number the committed snapshot does not contain. It writes `demo_build/solana-pulse-60s.mp4`; the copy in `docs/` is that output.

Recorded against the live app on 4 December 2026: the rotation quadrant and the generated market note, the Launch Survival Lab with the 0–100 score and its hover breakdown, movers with the long-tail filter, a live wallet read from Solana mainnet, and the Method tab's endpoints, weights and limits. No numbers in the video are mocked — it is the deployed page reading `data/snapshot.json`.

## License

MIT

# Solana Pulse — Narrative Rotation & Launch Survival Lab

**Live app → https://simsue-labs.github.io/solana-pulse-longtail/**

Built during the **Long Tail: Analytics, Data & Media with Coingecko Data** hackathon (December 1–15, 2026), Solana track.

Solana traders ask three questions in the same minute: *which narrative is being bought?*, *is this new pool real?*, and *what am I actually holding?* Solana Pulse answers all three in one static page — no backend, no key required to review it.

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

Responses are cached in `data/.cache/` during a build so a run can resume without re-hitting rate limits. Nothing in `data/snapshot.json` is hand-written.

---

## Method and limits (also in the app)

- **Coverage.** The pool sample is the highest-volume Solana pools the public API returns (up to 200 pools, 10 pages x 20, on the free tier). Pools with no 24h volume are not in it, so the sample is survivorship-biased by construction — the lab says so on the page.
- **Cross-section, not tracking.** Cohorts are compared at one instant; individual pools are not followed over time.
- **Weighted returns** are the market-cap-weighted return of each narrative's top 30 constituents — a momentum proxy, not a tradable index.
- **No fabricated numbers.** Every value in the UI is read from `data/snapshot.json` or from a live API/RPC call made in the browser.

## Attribution

Market, category and on-chain pool data by [CoinGecko API](https://www.coingecko.com/en/api). On-chain reads by the public Solana mainnet RPC. Charting by Chart.js.

## Demo video

[![Solana Pulse demo](https://i.ytimg.com/vi/pQf5QAD5kO4/hqdefault.jpg)](https://www.youtube.com/watch?v=pQf5QAD5kO4)

**2:37 English walkthrough → https://www.youtube.com/watch?v=pQf5QAD5kO4**

Recorded against the live app on 4 December 2026: the rotation quadrant and the generated market note, the Launch Survival Lab with the 0–100 score and its hover breakdown, movers with the long-tail filter, a live wallet read from Solana mainnet, and the Method tab's endpoints, weights and limits. No numbers in the video are mocked — it is the deployed page reading `data/snapshot.json`.

## License

MIT

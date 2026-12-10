# EGX Market Data

Egyptian Exchange (EGX) data, fetched and stored automatically by one GitHub
Actions workflow. Public data for personal research. Not investment advice.

## What is collected

| Data | Source | Coverage | File |
| --- | --- | --- | --- |
| Stock list (289 listed) | egxhub.com/MarketData | refreshed every run | `instruments/stocks.csv` |
| Daily OHLCV per stock | EGXHub chart API (recent year) + Yahoo Finance `.CA` (back to ~2000 where covered) | all listed stocks | `data/stocks/daily/{SYM}.csv` |
| 5-minute intraday candles | EGXHub chart API (current session) | every session, captured from the day this repo started | `data/stocks/intraday/{SYM}.csv` |
| Full-market EOD snapshot | egxhub.com/MarketData | daily: price, change, high/low, volume, value, P/E | `data/snapshots/{date}.csv` |
| Indices (EGX 30 / 70 / 100) | egxhub.com homepage | daily | `data/indices.csv` |
| Fund NAVs (sanadi2 el estesmar) | EGXHub funds API (~54 funds) + SNDUK (100+ funds, incl. Thndr T70, Beltone Meya Meya) | daily NAV going forward | `data/funds/daily/{CODE}.csv` |
| Fund monthly NAV history | SNDUK history pages | back to each fund's inception | `data/funds/monthly/{CODE}.csv` |

Run status: `status_stocks.json`, `status_intraday.json`, `status_funds.json`
(last run, counts, warnings).

## Workflow

`EGX All Updates` — one consolidated workflow, three parallel jobs
(stocks-daily, stocks-intraday, funds-and-indices), same pattern as the BiH
and HUN repos. Each job validates its own output, commits only its own files,
and turns red only on real problems.

Schedule (UTC; Cairo is UTC+2 winter / UTC+3 summer, session 10:00-14:30):
- Sun-Thu 13:15 UTC: everything (post-close capture, ~45 min after the 14:30 close in winter)
- Sun-Thu 08:30 UTC: intraday only (mid-session capture)
- Sunday 05:15 UTC: instrument list refresh + fund monthly history

Manual run: Actions → EGX All Updates → Run workflow. With `run_model=false`
and `backfill=false` (the defaults), a manual dispatch runs all three data jobs:
`stocks-daily`, `stocks-intraday`, and `funds-and-indices`. Do not enable
`backfill` for a routine run; it requests historical refetches.

GitHub scheduled workflow runs may start hours after their cron time. This was
observed on Dec 9-10, 2026: runs #28, #30, and #31 started many hours late.
Because EGXHub intraday data is current-session only, those late runs returned
only 1-3 of 289 stocks and failed the intraday completeness check. When timing
matters, use a manual post-close dispatch rather than waiting for the scheduled
run. A manual dispatch runs all three data jobs, not just intraday. Check the
run and status files to confirm each job's output.

Verified example: manual run #32 on Dec 10, 2026 ran and committed all three
data jobs. It updated 289/289 daily stocks, captured 289/289 intraday stocks
(16,060 bars), and updated funds and indices. The monthly model job was
skipped. See [run #32](https://github.com/georgesmichael1/egx-market-data/actions/runs/48555788901).

## Rules the pipeline follows

- Validity over speed: fetched values must match what the source website shows.
- Missing values stay empty, never zero. A row with no real close is skipped.
- Good data is committed first, even if a later check fails.
- One consolidated workflow; new feeds join it, not a new workflow.

## Honest limits

- Intraday 5-minute history starts from this repo's first run. The free
  EGXHub API serves intraday for the current session only; older minute data
  is paid (egx.news sells 1-minute CSVs back to Aug 2026).
- Yahoo covers most large caps fully but some small caps only under ISIN-style
  tickers (resolved by name search into `instruments/yahoo_map.csv`) and some
  shallowly or not at all (`status_stocks.json` lists unmatched). EGXHub is
  the authoritative source for the recent year.
- Yahoo's quote snapshot metadata for EGX is stale; only its daily chart bars
  are used. Its pre-2010 history can contain glitches; the validator
  cross-checks EGXHub vs Yahoo closes on overlapping recent dates.
- Funds are not exchange-traded: one NAV per day, no intraday. Historical
  daily NAVs are not published for free; SNDUK gives monthly history back to
  inception plus the latest daily NAV.
- Index values are end-of-day snapshots from the EGXHub homepage.

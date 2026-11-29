# The learning machine (model/)

A walk-forward stock-ranking engine for EGX, built on this repo's daily data.
It never trades and never touches money. Its only output is a ranked
watchlist with measured hit rates. Not financial advice.

## Run it

```
pip install -r model/requirements.txt
python model/run_model.py        # from the repo root
```

Outputs land in `model/results/`:
- `summary.json` - all backtest stats, today's watchlist, learned weights
- `equity_curves.csv` - net equity curve per model vs the benchmark
- `baseline_periods.csv`, `ridge_periods.csv`, `lgbm_periods.csv` - every
  walk-forward period: scores, picks, hit

## How it works (plain words)

1. **Collect history** - reads every `data/stocks/daily/*.csv`.
2. **Signals** - per stock per day: 1/3/6-month momentum, 20-day volatility,
   distance from 52-week high, volume change, liquidity (turnover). Each
   signal is z-scored against all stocks that day, so it means "sigmas
   above/below the average stock".
3. **Answer** - the return over the next 21 trading days, minus that day's
   universe average (teaches ranking, not market direction). The model only
   sees this in training, never when deciding.
4. **Three models** - BASELINE (fixed hand-picked weights), RIDGE (linear
   regression with weight shrinking), LIGHTGBM (boosted trees).
5. **Honest testing** - walk-forward only: train on a rolling 8-year past
   window, test the next month, roll. A purge gap wider than the horizon
   sits between train and test. Dates are never shuffled.
6. **Liquid subset** - at each date only the top 60 stocks by trailing
   6-month median turnover, each with 2.5+ years of history.
7. **Buy-or-cash rules** - tested as variants on top: market-trend filter
   (equal-weight liquid index under its ~200-day average), minimum-score
   floor, and a hold-buffer that keeps positions while they stay in the
   top 15 to cut trading costs. All results are net of 0.8% round-trip costs.

## What the first honest test found (data through 2026-11-29)

- **No model beat simply holding the liquid 60 equally, after costs.**
  Benchmark: ~13.4%/yr (EGP, nominal) with a -51% worst drawdown.
  Best model variant (LightGBM, always invested): ~5.3%/yr net.
- Ranking power is weak: average rank-IC 0.006 (baseline) to 0.020
  (LightGBM). Under ~0.03 is considered noise-level.
- Signal diagnostic (which signals had any power, 2010-2026, liquid 60):
  - low 20-day volatility: the strongest (IC -0.045, calm stocks win)
  - falling volume: helps (volume spikes come before drops)
  - smaller turnover: mild help (size effect)
  - near 52-week high: mild help
  - 1/3/6-month momentum: nothing on EGX
- Two bugs were caught and fixed during testing (a cost-calculation bug and
  a future-leak in the market filter); the numbers above are after the fixes.
- 21 strategy variants were tested (3 models x 7 rule sets) plus the
  per-signal diagnostic.

**Honest weaknesses:** today's stock list means delisted stocks are missing
(survivorship bias); EGX returns are nominal EGP through big devaluations;
0.8% round-trip cost is an estimate; ~200 test periods is a small sample;
a real order book has slippage the test ignores.

## Today's watchlist (2026-11-29, ridge ranking)

EGBE, ROTO, PRDC, OFH, ELSH - suggestion only, from a model with the weak
edge described above. See `model/results/summary.json` for all scores.

## Knobs to edit (top of run_model.py)

`TOP_K_HOLD` (stocks held), `HORIZON` (holding period), `TOP_N_LIQUID`,
`COST_PER_SIDE`, `TRAIN_YEARS`, `RIDGE_ALPHA`, `LGBM_PARAMS`, feature
weights in `BASELINE_W`.

## Ideas for v2

fundamental features from the daily snapshot P/E, shorter-horizon labels,
EGX30-index market filter once `data/indices.csv` has a year of history,
monthly retraining as a job in the consolidated workflow.

## v2 round (Nov 29, evening)

Asked: add valuation data, an index trend filter, monthly retraining.

- **Valuation (P/E):** not tested. The repo has only one daily snapshot
  (2026-11-29) with P/E, so there is no history to test on, and no free
  historical P/E source was found. It will become testable after months of
  daily snapshots. Nothing was faked.
- **Index trend filter:** free EGX30 history does not exist (Yahoo returns a
  single point). So the "market" is a proxy: equal-weight daily returns of the
  30 most liquid stocks (members picked from yesterday's liquidity, no peeking).
  Rule: stay in cash while the proxy is below its 100 or 200-day average on
  the decision day. `model/trend_filter_test.py`, results in
  `model/results/trend_filter_test.json`. 6 variants (3 models x 2 windows).
  Result: the 100-day filter cut the worst drop (LightGBM -75% to -45%) and
  lifted LightGBM to ~8.3%/yr, but still below simply holding the liquid 60
  (13.4%/yr). 200-day was worse. Cash earns 0% in the test (real EGP deposits
  pay interest, so the filter looks worse here than it would in life). Picked
  between two windows on the same data, so treat any gain as unproven.
- **Monthly retrain:** new `model-monthly` job in the same `egx_all.yml`
  workflow. Runs on the 2nd of each month (06:30 UTC) or when a manual run
  ticks `run_model`. It only writes `model/results/`; the three data jobs are
  untouched and still run on their own schedules.

Total variants tried so far: 21 (v1) + 6 (v2) + ~8 single-signal checks.

## v3 round: macro series and event dates (Nov 29)
Free daily series from Yahoo (saved in model/data_macro/): USD/EGP, Brent, gold, S&P 500, VIX. All values lagged one trading row (known at the previous close).
- macro_regime_test.py: 6 fixed cash rules x 4 portfolios = 24 variants. None beat simply holding; most cut return and several worsened the worst drop. (macro_regime_test.json)
- macro_factor_test.py: 4 feature sets (plain, macro inputs, stock sensitivities to USD/EGP and Brent, both). Differences are small and the rank skill (IC) stays near zero. Best: LightGBM + sensitivities 6.5%/yr net vs 5.3% plain, vs 13.4% for holding the liquid 60. Not adopted. (macro_factor_test_*.json)
- event_study.py: 11 dated events (dates checked against Reuters/AP/IMF). No consistent pattern; far too few events to learn from. (event_study.json)
- gdelt_tone_test.py (Level 3): GDELT daily Egypt news tone. The free API rate-limited hard, so only 2018, 2021, 2022, 2023, 2025 were downloaded (model/data_gdelt/egypt_tone.csv). 2 fixed cash rules x 4 portfolios = 8 variants over 43 periods. The rules fired in only 2 periods; no usable signal, and the sample is too thin to say more. (gdelt_tone_test.json)
- Macro CSVs are too large to paste through the web editor; model/fetch_macro.py re-creates them from Yahoo.
Variants this round: 24 + 4 + 8 (GDELT) + 11 event windows. Running total so far about 21+6+8+2+24+4 = 65 model/rule variants plus the event study.

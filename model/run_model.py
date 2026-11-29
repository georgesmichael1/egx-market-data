"""
EGX learning machine: walk-forward stock ranking engine.

Plain-words summary of what this script does:
1. Loads daily price/volume history for every EGX stock in data/stocks/daily/.
2. Turns that history into signals (features) per stock per day.
3. Trains three models to predict the next ~1 month (21 trading days) return:
   - BASELINE: fixed hand-picked weights on the signals (no learning).
   - RIDGE: linear regression with weight-shrinking (regularization).
   - LIGHTGBM: gradient-boosted trees, the flexible challenger.
4. Tests honestly, walk-forward only: train on the past, test on the next
   chunk the model never saw, roll forward. A purge gap between train and
   test blocks the future from leaking in through overlapping labels.
5. Ranks only a LIQUID subset: at each date, the top stocks by trailing
   6-month median turnover (EGP), each with enough history to learn from.
6. Applies buy-or-cash rules on top and reports results NET of trading costs.
7. Prints today's ranked watchlist - a suggestion only. It never trades,
   never touches money. Not financial advice.
"""

import os, glob, json, time
import numpy as np
import pandas as pd

# ----------------------------- settings (edit these) -----------------------------
DATA_DIR = "data/stocks/daily"
HORIZON = 21                 # prediction horizon in trading days (~1 month)
TOP_N_LIQUID = 60            # point-in-time liquid universe size
MIN_HISTORY_DAYS = 500       # bars (~2.5 years) before a stock can enter
TOP_K_HOLD = 5               # how many top-ranked stocks the test portfolio holds
COST_PER_SIDE = 0.004        # 0.4% per trade side (0.8% round trip)
RIDGE_ALPHA = 10.0           # ridge weight-shrinking strength
TRAIN_YEARS = 8              # rolling training window (recent history counts more)
LGBM_PARAMS = dict(n_estimators=200, max_depth=4, learning_rate=0.05,
                   num_leaves=15, subsample=0.8, colsample_bytree=0.8,
                   min_child_samples=100, verbose=-1)
FIRST_TEST_DATE = "2010-01-01"
RANDOM_SEED = 42

FEATURES = ["mom_21", "mom_63", "mom_126", "vol_20",
            "dist_high_252", "vol_chg_21", "log_turnover"]

# ----------------------------- data loading -----------------------------
def load_panel(data_dir):
    frames = []
    for f in sorted(glob.glob(os.path.join(data_dir, "*.csv"))):
        sym = os.path.basename(f)[:-4]
        df = pd.read_csv(f, parse_dates=["date"])
        df = df.dropna(subset=["close"])
        df = df[df["close"] > 0]
        if len(df) < MIN_HISTORY_DAYS:
            continue
        df["symbol"] = sym
        frames.append(df[["date", "symbol", "open", "high", "low", "close", "volume"]])
    panel = pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"])
    return panel.drop_duplicates(["symbol", "date"], keep="last")

# ----------------------------- features -----------------------------
def add_features(g):
    """Per-stock signals. g is one symbol's full history, sorted by date."""
    c = g["close"]
    r = c.pct_change()
    g["mom_21"] = c / c.shift(21) - 1                      # 1-month momentum
    g["mom_63"] = c / c.shift(63) - 1                      # 3-month momentum
    g["mom_126"] = c / c.shift(126) - 1                    # 6-month momentum
    g["vol_20"] = r.rolling(20).std()                      # jumpiness
    g["dist_high_252"] = c / c.rolling(252, min_periods=60).max() - 1
    avg_vol_21 = g["volume"].rolling(21).mean()
    avg_vol_63_prev = g["volume"].rolling(63).mean().shift(21)
    g["vol_chg_21"] = avg_vol_21 / avg_vol_63_prev.replace(0, np.nan) - 1
    turnover = c * g["volume"]
    g["log_turnover"] = np.log(turnover.rolling(20).median().replace(0, np.nan))
    g["turnover_6m"] = turnover.rolling(126, min_periods=60).median()
    # label: absolute forward 21-day return. Future info - never a model input.
    g["fwd_ret"] = c.shift(-HORIZON) / c - 1
    return g

def build_dataset(panel):
    panel = pd.concat([add_features(g.copy()) for _, g in panel.groupby("symbol", sort=False)], ignore_index=True)
    panel = panel.dropna(subset=FEATURES + ["turnover_6m"])
    # cross-sectional z-scores per date, once, vectorized:
    # each signal becomes "how many sigmas above/below the average stock that day"
    for f in FEATURES:
        mu = panel.groupby("date")[f].transform("mean")
        sd = panel.groupby("date")[f].transform("std").replace(0, 1.0)
        panel[f + "_z"] = (panel[f] - mu) / sd
    # training label: forward return minus that day's universe average
    # (teaches ranking, not market direction)
    panel["fwd_excess"] = panel["fwd_ret"] - panel.groupby("date")["fwd_ret"].transform("mean")
    return panel

ZFEATURES = [f + "_z" for f in FEATURES]

# ----------------------------- models -----------------------------
BASELINE_W = {"mom_21_z": 0.25, "mom_63_z": 0.45, "mom_126_z": 0.30,
              "vol_20_z": -0.35, "dist_high_252_z": 0.20,
              "vol_chg_21_z": 0.10, "log_turnover_z": 0.0}

def baseline_scores(zdf):
    s = sum(w * zdf[f] for f, w in BASELINE_W.items())
    return s / sum(abs(v) for v in BASELINE_W.values())

def fit_ridge(X, y):
    from sklearn.linear_model import Ridge
    m = Ridge(alpha=RIDGE_ALPHA)
    m.fit(X, y)
    return m

def fit_lgbm(X, y):
    from lightgbm import LGBMRegressor
    m = LGBMRegressor(random_state=RANDOM_SEED, **LGBM_PARAMS)
    m.fit(X, y)
    return m

def train_models(train):
    tr = train.dropna(subset=["fwd_excess"])
    if len(tr) < 3000:
        return {}
    X, y = tr[ZFEATURES].values, tr["fwd_excess"].values
    out = {}
    try: out["ridge"] = fit_ridge(X, y)
    except Exception: pass
    try: out["lgbm"] = fit_lgbm(X, y)
    except Exception: pass
    return out

# ----------------------------- walk-forward engine -----------------------------
def run(panel):
    all_dates = np.sort(panel["date"].unique())
    start_idx = np.searchsorted(all_dates, np.datetime64(FIRST_TEST_DATE))
    rebal_dates = all_dates[start_idx::HORIZON]

    results = {m: [] for m in ["baseline", "ridge", "lgbm"]}
    prev = {m: [] for m in results}          # last period's holdings per model
    prev_buf = {m: [] for m in results}      # buffer-rule holdings per model
    market_curve = []
    panel_by_date = dict(list(panel.groupby("date")))
    gap_days = int(HORIZON * 1.6)          # calendar-day purge gap > horizon

    for i, t in enumerate(rebal_dates):
        day = panel_by_date.get(pd.Timestamp(t))
        if day is None:
            continue
        day = day[day["turnover_6m"] > 0].nlargest(TOP_N_LIQUID, "turnover_6m")
        if len(day) < 20:
            continue

        mkt = day[["symbol", "fwd_ret"]].dropna()
        if len(mkt) > 0:
            market_curve.append({"date": t, "ret": mkt["fwd_ret"].mean()})

        train_end = pd.Timestamp(t) - pd.Timedelta(days=gap_days)
        train_start = train_end - pd.Timedelta(days=TRAIN_YEARS * 365)
        train = panel[(panel["date"] <= train_end) & (panel["date"] >= train_start) &
                      (panel["symbol"].isin(day["symbol"]))]
        models = train_models(train)

        scored = day[["symbol", "fwd_ret"]].copy()
        scored["baseline"] = baseline_scores(day)
        for name, mdl in models.items():
            scored[name] = mdl.predict(day[ZFEATURES].values)

        for m in ["baseline", "ridge", "lgbm"]:
            if m not in scored.columns:
                continue
            sc = scored.dropna(subset=["fwd_ret"])
            if len(sc) < 20:
                continue
            ic = sc[m].corr(sc["fwd_ret"], method="spearman")
            top = sc.nlargest(TOP_K_HOLD, m)
            turnover = 1 - len(set(top["symbol"]) & set(prev[m])) / TOP_K_HOLD if prev[m] else 1.0
            prev[m] = list(top["symbol"])
            # buffer rule: keep a holding while it stays in the top 3xK ranks
            ranked = list(sc.sort_values(m, ascending=False)["symbol"])
            keep = [s_ for s_ in prev_buf[m] if s_ in ranked[: 3 * TOP_K_HOLD]]
            for s_ in ranked:
                if len(keep) >= TOP_K_HOLD:
                    break
                if s_ not in keep:
                    keep.append(s_)
            buf_ret = sc.set_index("symbol").reindex(keep)["fwd_ret"].mean()
            buf_turn = 1 - len(set(keep) & set(prev_buf[m])) / TOP_K_HOLD if prev_buf[m] else 1.0
            prev_buf[m] = keep
            results[m].append({"date": t, "ic": ic, "top_ret": top["fwd_ret"].mean(),
                               "top_syms": ",".join(top["symbol"]),
                               "avg_score_top": top[m].mean(), "turnover": turnover,
                               "buf_ret": buf_ret, "buf_turnover": buf_turn})
        if i % 40 == 0:
            print(f"  ... {pd.Timestamp(t).date()} ({i}/{len(rebal_dates)})", flush=True)

    return results, pd.DataFrame(market_curve)

# ----------------------------- portfolio math -----------------------------
def equity_stats(df, cost_per_side=0.0, cash_mask=None):
    rets = df["top_ret"].copy()
    if cash_mask is not None:
        rets = rets.where(~cash_mask, 0.0)
    net = rets - df["turnover"] * 2 * cost_per_side
    eq = (1 + net).cumprod()
    n_years = len(net) * HORIZON / 252
    ann = eq.iloc[-1] ** (1 / n_years) - 1 if len(net) > 0 else np.nan
    vol = net.std() * np.sqrt(252 / HORIZON)
    return dict(ann_ret=ann, ann_vol=vol, sharpe=ann / vol if vol > 0 else np.nan,
                max_dd=(eq / eq.cummax() - 1).min(), total_ret=eq.iloc[-1] - 1,
                mean_ic=df["ic"].mean(), hit_rate=(net > 0).mean(), periods=len(net))

def run_with_rules(res, mkt):
    out = {}
    for m, rows in res.items():
        df = pd.DataFrame(rows)
        if df.empty:
            continue
        mk = mkt.set_index("date")["ret"]
        # shift(1): the return logged at date t is only realized horizon days
        # later, so the decision at t may use index levels through t-1 only
        idx_eq = (1 + mk).cumprod().shift(1)
        ma200 = idx_eq.rolling(200 // HORIZON, min_periods=5).mean()
        below_ma = (idx_eq < ma200).reindex(df.set_index("date").index).fillna(False).values
        df = df.set_index("date")
        mask_score = df["avg_score_top"].values <= 0

        dfb = df.copy()
        dfb["top_ret"], dfb["turnover"] = dfb["buf_ret"], dfb["buf_turnover"]
        variants = {
            "always_invested_gross": equity_stats(df, 0.0),
            "always_invested_net": equity_stats(df, COST_PER_SIDE),
            "market_filter_net": equity_stats(df, COST_PER_SIDE, below_ma),
            "score_floor_net": equity_stats(df, COST_PER_SIDE, mask_score),
            "mkt_plus_score_net": equity_stats(df, COST_PER_SIDE, below_ma | mask_score),
            "buffer_hold_net": equity_stats(dfb, COST_PER_SIDE),
            "buffer_plus_mkt_net": equity_stats(dfb, COST_PER_SIDE, below_ma),
        }
        out[m] = {k: {kk: (round(vv, 4) if isinstance(vv, (float, np.floating)) else vv)
                      for kk, vv in v.items()} for k, v in variants.items()}
    return out

# ----------------------------- today's watchlist -----------------------------
def current_watchlist(panel):
    last = panel["date"].max()
    day = panel[panel["date"] == last]
    day = day[day["turnover_6m"] > 0].nlargest(TOP_N_LIQUID, "turnover_6m")
    train_end = last - pd.Timedelta(days=int(HORIZON * 1.6))
    train_start = train_end - pd.Timedelta(days=TRAIN_YEARS * 365)
    train = panel[(panel["date"] <= train_end) & (panel["date"] >= train_start) &
                  (panel["symbol"].isin(day["symbol"]))]
    models = train_models(train)
    scored = day[["symbol", "turnover_6m"]].copy()
    scored["baseline"] = baseline_scores(day)
    for name, mdl in models.items():
        scored[name] = mdl.predict(day[ZFEATURES].values)
    return scored.sort_values("ridge" if "ridge" in scored else "baseline",
                              ascending=False), last, models

# ----------------------------- main -----------------------------
if __name__ == "__main__":
    t0 = time.time()
    print("loading panel...")
    panel = load_panel(DATA_DIR)
    print(f"  {panel['symbol'].nunique()} stocks, {len(panel):,} rows, "
          f"{panel['date'].min().date()} -> {panel['date'].max().date()}")
    print("building features...")
    panel = build_dataset(panel)
    print(f"  {len(panel):,} usable rows after features")
    print("walk-forward...")
    res, mkt = run(panel)
    stats = run_with_rules(res, mkt)

    mkt_s = mkt.set_index("date")["ret"]
    eq = (1 + mkt_s).cumprod()
    n_years = len(mkt_s) * HORIZON / 252
    stats["_benchmark_equal_weight_liquid60"] = dict(
        ann_ret=round(eq.iloc[-1] ** (1 / n_years) - 1, 4),
        max_dd=round((eq / eq.cummax() - 1).min(), 4), periods=len(mkt_s))

    watch, last, models = current_watchlist(panel)
    watch_out = watch.head(15).copy()
    for c in ["baseline", "ridge", "lgbm"]:
        if c in watch_out:
            watch_out[c] = watch_out[c].round(3)
    stats["_watchlist_as_of"] = str(last.date())
    stats["_watchlist"] = watch_out.to_dict("records")

    # what the learned models actually rely on
    if "ridge" in models:
        stats["_ridge_weights"] = {f: round(w, 4) for f, w in
                                   zip(ZFEATURES, models["ridge"].coef_)}
    if "lgbm" in models:
        imp = models["lgbm"].feature_importances_
        stats["_lgbm_importance"] = {f: int(v) for f, v in
                                     sorted(zip(ZFEATURES, imp), key=lambda x: -x[1])}

    # equity curves (net, per model, always-invested vs market-filter) for charting
    curves = {}
    for m, rows in res.items():
        df = pd.DataFrame(rows)
        if df.empty:
            continue
        df = df.set_index("date")
        net = df["top_ret"] - df["turnover"] * 2 * COST_PER_SIDE
        curves[m + "_net"] = (1 + net).cumprod()
    mkt_s2 = mkt.set_index("date")["ret"]
    curves["benchmark_liquid60"] = (1 + mkt_s2).cumprod()
    pd.DataFrame(curves).to_csv("model/results/equity_curves.csv")

    os.makedirs("model/results", exist_ok=True)
    with open("model/results/summary.json", "w") as f:
        json.dump(stats, f, indent=2, default=str)
    for m, rows in res.items():
        pd.DataFrame(rows).to_csv(f"model/results/{m}_periods.csv", index=False)
    print(json.dumps(stats, indent=2, default=str))
    print(f"done in {time.time()-t0:.0f}s")

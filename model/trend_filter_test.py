"""
Trend-filter test (v2). Free EGX30 history does not exist (Yahoo gives one point),
so the 'market' is a proxy built from our own data: equal-weight daily return of
the 30 most liquid stocks (point-in-time, ranked by trailing turnover).
Rule: if proxy index < its N-day average ON THE DECISION DAY (data up to that day
only), hold cash for the next period. Costs 0.4%/side on entries/exits.
Every (model, window) variant is counted and printed.
"""
# Uses the saved walk-forward picks from run_model.py (model/results/*_periods.csv)
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, "model")
import run_model as rm

full = rm.load_panel(rm.DATA_DIR)
full["ret"] = full.groupby("symbol")["close"].pct_change()
full["turn"] = (full["close"] * full["volume"]).groupby(full["symbol"]).transform(lambda s: s.rolling(126, min_periods=60).median())
full["rank"] = full.groupby("date")["turn"].rank(ascending=False)
# use yesterday's liquidity rank to pick today's members (no peeking)
full["rank_prev"] = full.groupby("symbol")["rank"].shift(1)
top = full[(full["rank_prev"] <= 30) & full["ret"].between(-0.3, 0.3)]
proxy_ret = top.groupby("date")["ret"].mean().fillna(0)
proxy = (1 + proxy_ret).cumprod()

res = {m: pd.read_csv(f"model/results/{m}_periods.csv", parse_dates=["date"]).to_dict("records") for m in ["baseline","ridge","lgbm"]}
eq_c = pd.read_csv("model/results/equity_curves.csv", index_col=0, parse_dates=True)["benchmark_liquid60"]
mkt = eq_c.pct_change().fillna(eq_c.iloc[0]-1).rename("ret").reset_index().rename(columns={"index":"date"})
out, n_variants = {}, 0
for m, rows in res.items():
    df = pd.DataFrame(rows).set_index("date")
    for win in (100, 200):
        ma = proxy.rolling(win).mean()
        risk_off = (proxy < ma).reindex(df.index).fillna(False).values
        n_variants += 1
        s = rm.equity_stats(df, rm.COST_PER_SIDE, risk_off)
        # extra cost when switching in/out of cash
        sw = np.abs(np.diff(np.r_[0, (~risk_off).astype(int)]))
        net = np.where(risk_off, 0.0, df["top_ret"].values) - df["turnover"].values * 2 * rm.COST_PER_SIDE * (~risk_off)
        eq = np.cumprod(1 + net); yrs = len(net) * rm.HORIZON / 252
        out[f"{m}_ma{win}"] = dict(ann_ret=round(eq[-1] ** (1 / yrs) - 1, 4),
                                   max_dd=round((eq / np.maximum.accumulate(eq) - 1).min(), 4),
                                   cash_share=round(float(risk_off.mean()), 3))
mk = mkt.set_index("date")["ret"]
eqb = (1 + mk).cumprod()
out["benchmark_liquid60"] = dict(ann_ret=round(eqb.iloc[-1] ** (252 / rm.HORIZON / len(mk)) - 1, 4),
                                 max_dd=round((eqb / eqb.cummax() - 1).min(), 4))
out["_variants_counted"] = n_variants
print(json.dumps(out, indent=2))
json.dump(out, open("model/results/trend_filter_test.json", "w"), indent=2)

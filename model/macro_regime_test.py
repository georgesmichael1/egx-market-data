"""
Level 1 (regime part): do free daily macro series (USD/EGP, Brent, gold, S&P 500, VIX)
help decide when to hold cash? Rules are fixed in advance (no tuning), each series is
lagged one full trading day (value known at the PREVIOUS day's close), and every rule
is counted. Uses saved walk-forward picks from run_model.py, so the stock picks are
still out-of-sample. Costs: 0.4%/side; entering from cash costs one buy, going to cash
costs one sell, staying invested costs turnover*2*0.4%.
"""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, "model")
import run_model as rm

def load(n):
    s = pd.read_csv(f"model/data_macro/{n}.csv", parse_dates=["date"]).set_index("date")["close"]
    return s[~s.index.duplicated(keep="last")].sort_index()

M = {n: load(n) for n in ["usdegp", "brent", "gold", "spx", "vix"]}
ma = lambda s, n: s.rolling(n).mean()
chg = lambda s, n: s / s.shift(n) - 1
# signals computed on each series' own trading days, then shifted ONE row (=previous close)
sig = {
  "vix_gt_25":          M["vix"] > 25,
  "spx_below_200dma":   M["spx"] < ma(M["spx"], 200),
  "brent_63d_down_20":  chg(M["brent"], 63) < -0.20,
  "gold_63d_up_10":     chg(M["gold"], 63) > 0.10,
  "usd_21d_up_5_cash":  chg(M["usdegp"], 21) > 0.05,     # devaluation shock -> cash
}
sig = {k: v.astype(float).shift(1) for k, v in sig.items()}
# inverse rule: ONLY invested for 63 trading days after a devaluation jump (>5% in 21d)
jump = (chg(M["usdegp"], 21) > 0.05).astype(float)
recent_jump = jump.rolling(63, min_periods=1).max()
sig["only_after_devaluation_63d"] = (1 - recent_jump).shift(1)    # cash unless recent jump

res = {m: pd.read_csv(f"model/results/{m}_periods.csv", parse_dates=["date"]).set_index("date") for m in ["baseline", "ridge", "lgbm"]}
eq_c = pd.read_csv("model/results/equity_curves.csv", index_col=0, parse_dates=True)["benchmark_liquid60"]
bench = eq_c.pct_change(); bench.iloc[0] = eq_c.iloc[0] - 1
bench = pd.DataFrame({"top_ret": bench, "turnover": 0.0})   # equal weight: ignore its small rebalancing

def stats(df, cash):
    c = rm.COST_PER_SIDE
    inv = ~cash
    prev_inv = np.r_[False, inv[:-1]]
    cost = np.where(inv & prev_inv, df["turnover"].values * 2 * c,
           np.where(inv & ~prev_inv, c, np.where(~inv & prev_inv, c, 0.0)))
    net = np.where(inv, df["top_ret"].values, 0.0) - cost
    eq = np.cumprod(1 + net); yrs = len(net) * rm.HORIZON / 252
    h = len(net) // 2
    def ann(x): return float(np.prod(1 + x) ** (252 / rm.HORIZON / len(x)) - 1)
    return dict(ann_ret=round(float(eq[-1] ** (1 / yrs) - 1), 4),
                max_dd=round(float((eq / np.maximum.accumulate(eq) - 1).min()), 4),
                cash_share=round(float(cash.mean()), 3),
                first_half=round(ann(net[:h]), 4), second_half=round(ann(net[h:]), 4))

out, n = {}, 0
for who, df in list(res.items()) + [("benchmark_liquid60", bench)]:
    out[who + "|always_invested"] = stats(df, np.zeros(len(df), bool))
    for k, s in sig.items():
        # value known as of the previous close, for each decision date
        v = s.dropna().reindex(s.index.union(df.index)).ffill().reindex(df.index)
        cash = (v.fillna(0.0).values > 0.5) if k != "only_after_devaluation_63d" else (v.fillna(1.0).values > 0.5)
        n += 1
        out[f"{who}|{k}"] = stats(df, cash)
out["_variants_counted"] = n
print(json.dumps(out, indent=1))
json.dump(out, open("model/results/macro_regime_test.json", "w"), indent=1)

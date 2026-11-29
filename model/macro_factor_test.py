"""
Level 1 (factor part): do free daily macro series help the stock-ranking models?
Walk-forward exactly as run_model.py (same purge gap, same liquid universe, same costs),
only the inputs change. Every macro value is lagged one trading row (known at the
previous close). Three feature sets are tried, each counted as a variant:
  F1 macro level/trend inputs (USD/EGP 21d & 63d change, Brent 63d, gold 63d, S&P 63d, VIX)
  F2 stock-specific sensitivities: 252-day rolling beta of each stock to USD/EGP and to Brent
  F3 both
Compared with the plain v1 inputs run in the same script (F0).
"""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, "model")
import run_model as rm

def load(n):
    s = pd.read_csv(f"model/data_macro/{n}.csv", parse_dates=["date"]).set_index("date")["close"]
    return s[~s.index.duplicated(keep="last")].sort_index()
M = {n: load(n) for n in ["usdegp", "brent", "gold", "spx", "vix"]}

panel = rm.load_panel(rm.DATA_DIR)
panel = rm.build_dataset(panel)
dates = pd.DataFrame({"date": np.sort(panel["date"].unique())})

# ---- F1: macro regime inputs, same for all stocks on a date, lagged one row ----
chg = lambda s, n: s / s.shift(n) - 1
mac = pd.DataFrame({"usd_21": chg(M["usdegp"], 21), "usd_63": chg(M["usdegp"], 63),
                    "brent_63": chg(M["brent"], 63), "gold_63": chg(M["gold"], 63),
                    "spx_63": chg(M["spx"], 63), "vix": M["vix"]})
mac = mac.shift(1)                                  # known as of previous close
mac = mac.reindex(mac.index.union(dates["date"])).ffill().reindex(dates["date"])
mac.index.name = "date"
panel = panel.merge(mac.reset_index(), on="date", how="left")
MACRO = list(mac.columns)
panel[MACRO] = panel[MACRO].fillna(0.0)

# ---- F2: rolling beta of each stock to USD/EGP and Brent daily returns (through previous day) ----
def fxret(s):
    r = s.reindex(s.index.union(dates["date"])).ffill().reindex(dates["date"]).pct_change()
    return r.clip(-0.2, 0.2)
fx_r, oil_r = fxret(M["usdegp"]), fxret(M["brent"])
panel = panel.sort_values(["symbol", "date"]).reset_index(drop=True)
panel["_ret"] = panel.groupby("symbol")["close"].pct_change().clip(-0.3, 0.3)
panel["_fx"] = panel["date"].map(fx_r); panel["_oil"] = panel["date"].map(oil_r)
def beta(g, col):
    c = g["_ret"].rolling(252, min_periods=120).cov(g[col])
    v = g[col].rolling(252, min_periods=120).var()
    return (c / v.replace(0, np.nan)).shift(1)       # lag one row
for col, name in (("_fx", "fx_beta"), ("_oil", "oil_beta")):
    panel[name] = np.concatenate([beta(g, col).values for _, g in panel.groupby("symbol", sort=False)])
    panel[name] = panel[name].clip(-5, 5)
    mu = panel.groupby("date")[name].transform("mean")
    sd = panel.groupby("date")[name].transform("std").replace(0, 1.0)
    panel[name + "_z"] = ((panel[name] - mu) / sd).fillna(0.0)
BETAS = ["fx_beta_z", "oil_beta_z"]

base_z = list(rm.ZFEATURES)
sets = {"F0_plain": base_z, "F1_macro_inputs": base_z + MACRO,
        "F2_stock_betas": base_z + BETAS, "F3_both": base_z + MACRO + BETAS}
out = {}
ONLY = sys.argv[1:] or list(sets)
for name, zf in [(k, v) for k, v in sets.items() if k in ONLY]:
    rm.ZFEATURES = zf
    res, mkt = rm.run(panel)
    out[name] = {}
    for m, rows in res.items():
        df = pd.DataFrame(rows)
        if df.empty: continue
        s = rm.equity_stats(df, rm.COST_PER_SIDE)
        h = len(df) // 2
        s1 = rm.equity_stats(df.iloc[:h], rm.COST_PER_SIDE); s2 = rm.equity_stats(df.iloc[h:], rm.COST_PER_SIDE)
        out[name][m] = {k: round(float(s[k]), 4) for k in ("ann_ret", "max_dd", "sharpe", "mean_ic")}
        out[name][m]["first_half"] = round(float(s1["ann_ret"]), 4)
        out[name][m]["second_half"] = round(float(s2["ann_ret"]), 4)
    print(name, json.dumps(out[name]), flush=True)
out["_variants_counted"] = len(out)
json.dump(out, open("model/results/macro_factor_test_%s.json" % "_".join(ONLY), "w"), indent=1)

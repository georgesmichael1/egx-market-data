"""
Level 3: GDELT average news tone for 'Egypt' (free API, daily). The API rate-limited us
hard, so only 2018, 2021, 2022, 2023 and 2025 could be downloaded (1,807 days). Signal:
z = (mean tone of last 21 days - mean of last 90 days) / std of last 90 days, using only
days up to the PREVIOUS day (one-day lag) and only inside a downloaded year (needs 90 days
of history, so Jan-Mar of each year are skipped). Two fixed rules, no tuning:
  A: cash when z < -1 (news tone worsening fast)     B: cash when z > +1 (euphoria)
Compared with always-invested over exactly the same periods. Costs as run_model.py.
"""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, "model")
import run_model as rm
t = pd.read_csv("model/data_gdelt/egypt_tone.csv", parse_dates=["date"]).set_index("date")["tone"]
z = pd.Series(np.nan, index=t.index)
for y, g in t.groupby(t.index.year):
    m21, m90, s90 = g.rolling(21).mean(), g.rolling(90).mean(), g.rolling(90).std()
    z.loc[g.index] = ((m21 - m90) / s90).values
z = z.shift(1)                                    # known as of previous day
res = {m: pd.read_csv(f"model/results/{m}_periods.csv", parse_dates=["date"]).set_index("date") for m in ["baseline", "ridge", "lgbm"]}
eq_c = pd.read_csv("model/results/equity_curves.csv", index_col=0, parse_dates=True)["benchmark_liquid60"]
b = eq_c.pct_change(); b.iloc[0] = eq_c.iloc[0] - 1
res["benchmark_liquid60"] = pd.DataFrame({"top_ret": b, "turnover": 0.0})
out, n = {}, 0
for who, df in res.items():
    v = z.reindex(df.index)
    ok = v.notna().values
    d = df[ok]; vv = v[ok].values
    def stat(cash):
        c = rm.COST_PER_SIDE; inv = ~cash; prev = np.r_[False, inv[:-1]]
        cost = np.where(inv & prev, d["turnover"].values * 2 * c, np.where(inv ^ prev, c, 0.0))
        net = np.where(inv, d["top_ret"].values, 0.0) - cost
        eq = np.cumprod(1 + net)
        return dict(avg_period_ret_pct=round(float(net.mean() * 100), 2), total_ret=round(float(eq[-1] - 1), 3),
                    max_dd=round(float((eq / np.maximum.accumulate(eq) - 1).min()), 3), cash_share=round(float(cash.mean()), 2))
    out[f"{who}|always_invested"] = dict(periods=int(ok.sum()), **stat(np.zeros(len(d), bool)))
    for k, cash in (("A_cash_if_tone_worsening", vv < -1), ("B_cash_if_tone_euphoric", vv > 1)):
        n += 1; out[f"{who}|{k}"] = stat(cash)
out["_variants_counted"] = n
print(json.dumps(out, indent=1)); json.dump(out, open("model/results/gdelt_tone_test.json", "w"), indent=1)

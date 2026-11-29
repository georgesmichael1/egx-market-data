"""
Level 2: dated event list, event-study (NOT a learned feature: ~12 events are far too few
to train a model on). Events and their public dates (each date checked against a news/IMF
source; see README). We start measuring from the NEXT trading day's close (one-day lag,
no peeking), and compare the proxy market's return over the next 5 and 21 trading days
with the average 5/21-day return of all days. Proxy = equal-weight return of the 30 most
liquid stocks (membership from the prior day's liquidity rank).
"""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, "model")
import run_model as rm
EVENTS = [
 ("2011-01-25","shock","January 2011 uprising begins (EGX closed from Jan 27 to Mar 23)"),
 ("2013-07-03","shock","President removed by army"),
 ("2016-11-03","devaluation","Pound floated"),
 ("2016-11-11","deal","IMF board approves $12bn programme"),
 ("2022-02-24","shock","Russia invades Ukraine"),
 ("2022-03-21","devaluation","Pound devalued ~14%, rate hike"),
 ("2022-10-27","devaluation","Flexible FX regime, pound falls, IMF $3bn deal"),
 ("2023-01-11","devaluation","Pound hits new lows after shift to flexible regime"),
 ("2023-10-07","shock","Gaza war begins"),
 ("2024-02-23","deal","UAE Ras El-Hekma $35bn deal"),
 ("2024-03-06","devaluation","Pound floated again, IMF raised to $8bn"),
]
full = rm.load_panel(rm.DATA_DIR)
full["ret"] = full.groupby("symbol")["close"].pct_change()
full["turn"] = (full["close"] * full["volume"]).groupby(full["symbol"]).transform(lambda s: s.rolling(126, min_periods=60).median())
full["rank"] = full.groupby("date")["turn"].rank(ascending=False)
full["rank_prev"] = full.groupby("symbol")["rank"].shift(1)
top = full[(full["rank_prev"] <= 30) & full["ret"].between(-0.3, 0.3)]
r = top.groupby("date")["ret"].mean().fillna(0)
lr = np.log1p(r)
def fwd(n):  # return from close of day d+1 to close of day d+1+n
    c = lr.cumsum()
    return np.expm1(c.shift(-(1 + n)) - c.shift(-1))
out = {"events": [], "_events_counted": len(EVENTS)}
for n in (5, 21):
    f = fwd(n).dropna()
    out[f"all_days_avg_{n}d"] = round(float(np.expm1(np.log1p(f).mean())), 4)
for d, kind, desc in EVENTS:
    t = pd.Timestamp(d); idx = r.index.searchsorted(t)   # first trading day on/after event
    row = {"date": d, "kind": kind, "what": desc}
    for n in (5, 21):
        s = fwd(n)
        row[f"next_{n}d"] = round(float(s.iloc[idx]), 4) if idx < len(s) and not np.isnan(s.iloc[idx]) else None
    out["events"].append(row)
for kind in ("devaluation", "deal", "shock"):
    for n in (5, 21):
        v = [e[f"next_{n}d"] for e in out["events"] if e["kind"] == kind and e[f"next_{n}d"] is not None]
        out[f"{kind}_mean_{n}d"] = round(float(np.mean(v)), 4); out[f"{kind}_wins_{n}d"] = f"{sum(x > out[f'all_days_avg_{n}d'] for x in v)}/{len(v)}"
print(json.dumps(out, indent=1))
json.dump(out, open("model/results/event_study.json", "w"), indent=1)

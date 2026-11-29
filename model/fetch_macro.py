"""Re-creates model/data_macro/*.csv (free Yahoo daily closes) used by macro_regime_test.py and macro_factor_test.py.
Run from the repo root: python3 model/fetch_macro.py"""
import json, os, urllib.request, datetime as d
os.makedirs("model/data_macro", exist_ok=True)
for sym, name in [("EGP=X", "usdegp"), ("BZ=F", "brent"), ("GC=F", "gold"), ("%5EGSPC", "spx"), ("%5EVIX", "vix")]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1=946684800&period2={int(d.datetime.utcnow().timestamp())}&interval=1d"
    j = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})))["chart"]["result"][0]
    with open(f"model/data_macro/{name}.csv", "w") as f:
        f.write("date,close\n")
        for t, c in zip(j["timestamp"], j["indicators"]["quote"][0]["close"]):
            if c: f.write(f"{d.datetime.utcfromtimestamp(t).date().isoformat()},{round(c,5)}\n")

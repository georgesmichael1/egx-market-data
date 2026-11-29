"""Daily OHLCV for every listed EGX stock.

Sources:
  EGXHub chart API  /api/stocks/{SYM}/chart?timeframe=1W|1Y  (matches the website,
    authoritative for the recent year; daily candles)
  Yahoo Finance     {SYM}.CA daily bars back to ~2000, with a name-search fallback
    (some small caps live under ISIN-style tickers like EGS7D5P1C019.CA).
    Yahoo's quote snapshot is stale for EGX, so only its daily chart bars are used.

Incremental run: EGXHub 1W per stock, merge.
Backfill (BACKFILL=1): EGXHub 1Y + Yahoo max per stock, merge; on the same date
EGXHub wins (it matches the source website George checks against).

Writes:
  data/stocks/daily/{SYM}.csv   date,open,high,low,close,volume,source
  instruments/yahoo_map.csv     symbol,yahoo_symbol,status
  status_stocks.json
"""

import os
import re
import time
import urllib.parse
from datetime import date

from common import http_get

from common import (
    EGXHUB,
    YAHOO_CHART,
    YAHOO_SEARCH,
    http_get_json,
    merge_rows,
    now_cairo,
    read_csv,
    save_status,
    write_csv,
)

FIELDS = ["date", "open", "high", "low", "close", "volume", "source"]
BACKFILL = os.environ.get("BACKFILL") == "1"
SLEEP = 0.15


def egxhub_daily(symbol, timeframe):
    data = http_get_json(f"{EGXHUB}/api/stocks/{symbol}/chart?timeframe={timeframe}")
    if not data or not isinstance(data, dict) or "candles" not in data:
        return []
    rows = []
    for c in data["candles"]:
        d = str(c.get("time", ""))[:10]
        close = c.get("close")
        if not d or close is None or close <= 0:
            continue  # missing stays empty: skip the row, never write zeros
        rows.append(
            {
                "date": d,
                "open": c.get("open"),
                "high": c.get("high"),
                "low": c.get("low"),
                "close": close,
                "volume": c.get("volume"),
                "source": "egxhub",
            }
        )
    return rows


def english_name(symbol):
    """EGXHub stock pages carry the English name as 'Name • EGX30'."""
    html = http_get(f"{EGXHUB}/Stock/{symbol}", timeout=30)
    if not html:
        return ""
    m = re.search(r"([A-Za-z][A-Za-z0-9 &.,()'-]{6,80})\s*\u2022\s*EGX", html)
    return m.group(1).strip() if m else ""


def yahoo_symbol_for(symbol, name_ar):
    """Resolve the Yahoo ticker: SYMBOL.CA first, then an English-name search.
    Yahoo's search rejects Arabic queries, and some small caps only exist under
    ISIN-style tickers (EGS....CA), so the English name is the fallback key."""
    data = http_get_json(YAHOO_CHART.format(sym=f"{symbol}.CA", rng="5d"))
    if data and data.get("chart", {}).get("result"):
        return f"{symbol}.CA", "direct"
    name_en = english_name(symbol)
    if not name_en:
        return "", "unmatched"
    data = http_get_json(YAHOO_SEARCH.format(q=urllib.parse.quote(name_en)))
    for q in (data or {}).get("quotes", []):
        if q.get("exchange") == "CAI" and str(q.get("symbol", "")).endswith(".CA"):
            return q["symbol"], "name-search"
    return "", "unmatched"


def yahoo_daily(yahoo_symbol):
    # period1/period2 forces true daily bars; range=max silently returns monthly
    now = int(time.time()) + 86400
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{yahoo_symbol}?interval=1d&period1=946684800&period2={now}")
    data = http_get_json(url)
    try:
        result = data["chart"]["result"][0]
        ts = result["timestamp"]
        q = result["indicators"]["quote"][0]
    except (TypeError, KeyError, IndexError):
        return []
    rows = []
    for i, t in enumerate(ts):
        close = (q.get("close") or [None] * len(ts))[i]
        if close is None or close <= 0:
            continue
        rows.append(
            {
                "date": date.fromtimestamp(t).isoformat(),
                "open": (q.get("open") or [None] * len(ts))[i],
                "high": (q.get("high") or [None] * len(ts))[i],
                "low": (q.get("low") or [None] * len(ts))[i],
                "close": close,
                "volume": (q.get("volume") or [None] * len(ts))[i],
                "source": "yahoo",
            }
        )
    return rows


def sane(rows):
    out = []
    for r in rows:
        try:
            o, h, l, c = (float(r[k]) for k in ("open", "high", "low", "close"))
        except (TypeError, ValueError):
            continue
        if c <= 0 or h < l or h <= 0:
            continue
        out.append(r)
    return out


def main():
    stocks = read_csv("instruments/stocks.csv")
    if not stocks:
        print("::error::instruments/stocks.csv is empty, run fetch_instruments first")
        return {"problems": ["no instrument list"]}

    ymap = {r["symbol"]: r for r in read_csv("instruments/yahoo_map.csv")}
    problems, warnings = [], []
    counts = {"stocks": len(stocks), "updated": 0, "yahoo_mapped": 0, "unmatched": []}

    for i, s in enumerate(stocks):
        sym, name = s["symbol"], s["name_ar"]
        new_rows = egxhub_daily(sym, "1Y" if BACKFILL else "1W")
        if not new_rows:
            warnings.append(f"{sym}: no EGXHub daily candles")
        if BACKFILL:
            m = ymap.get(sym)
            if not m:
                ysym, how = yahoo_symbol_for(sym, name)
                m = {"symbol": sym, "yahoo_symbol": ysym, "status": how}
                ymap[sym] = m
                time.sleep(SLEEP)
            if m["yahoo_symbol"]:
                if m["status"] != "ok-skip":
                    yrows = yahoo_daily(m["yahoo_symbol"])
                    if yrows:
                        new_rows = yrows + new_rows
                        counts["yahoo_mapped"] += 1
                    else:
                        m["status"] = "no-data"
            else:
                counts["unmatched"].append(sym)

        path = f"data/stocks/daily/{sym}.csv"
        merged = sane(merge_rows(read_csv(path), new_rows, "date"))
        if merged:
            write_csv(path, FIELDS, merged)
            counts["updated"] += 1
        if (i + 1) % 25 == 0:
            print(f"  {i + 1}/{len(stocks)} stocks")
        time.sleep(SLEEP)

    write_csv(
        "instruments/yahoo_map.csv",
        ["symbol", "yahoo_symbol", "status"],
        [ymap[k] for k in sorted(ymap)],
    )

    status = {
        "area": "stocks-daily",
        "backfill": BACKFILL,
        "stocks_total": counts["stocks"],
        "stocks_updated": counts["updated"],
        "yahoo_mapped": counts["yahoo_mapped"],
        "yahoo_unmatched": counts["unmatched"],
        "warnings": warnings[:50],
        "problems": problems,
    }
    if counts["updated"] < counts["stocks"] * 0.9:
        problems.append(f"only {counts['updated']}/{counts['stocks']} stocks updated")
    save_status("status_stocks.json", status)
    print(f"Updated {counts['updated']}/{counts['stocks']} stocks; "
          f"yahoo mapped {counts['yahoo_mapped']}; unmatched {len(counts['unmatched'])}")
    for p in problems:
        print(f"::error::{p}")
    return status


if __name__ == "__main__":
    import sys

    sys.exit(1 if main()["problems"] else 0)

"""5-minute intraday candles for every listed EGX stock.

Source: EGXHub chart API /api/stocks/{SYM}/chart?timeframe=1D
(5-minute candles for the current session, live during market hours).

The API serves intraday for the current day only, so history is built by
capturing every session going forward. The post-close run captures the full
day; the mid-session run captures what exists so far. Rows are keyed by their
Cairo timestamp, so reruns never duplicate.

Backfill mode (BACKFILL=1): also requests the custom range from=today-10d
to=today. EGXHub keeps 5-minute bars for only the last ~3 trading sessions
(older ranges come back as daily rows with date-string times, which are
skipped here), so this picks up the few sessions before the pipeline started.

Honest limit: deeper 5-minute history is not available for free anywhere
(egx.news sells 1-minute CSVs for ~85 sessions back to ~Aug 2026).

Writes:
  data/stocks/intraday/{SYM}.csv  ts,open,high,low,close,volume  (ts = Cairo local)
  status_intraday.json
"""

import os
import time
from datetime import datetime, timedelta

from common import CAIRO, EGXHUB, http_get_json, merge_rows, read_csv, save_status, write_csv

FIELDS = ["ts", "open", "high", "low", "close", "volume"]
SLEEP = 0.15
REQUEST_SLEEP = 0.5  # pace EGXHub chart calls to avoid HTTP 429 rate limits


def _candles_to_rows(data):
    rows = []
    for c in data["candles"]:
        t = c.get("time")
        close = c.get("close")
        if not isinstance(t, int) or close is None or close <= 0:
            continue  # daily rows use date strings; skip them
        ts = datetime.fromtimestamp(t, CAIRO).strftime("%Y-%m-%d %H:%M")
        rows.append(
            {
                "ts": ts,
                "open": c.get("open"),
                "high": c.get("high"),
                "low": c.get("low"),
                "close": close,
                "volume": c.get("volume") if c.get("volume") is not None else "",
            }
        )
    return rows


FULL_SESSION_BARS = 40  # a complete EGX session is ~55 5-minute bars


def _days_needed(path, today, span):
    """Days within the free window that need (re)fetching: today always,
    earlier days only when missing or clearly partial, so routine runs stay
    fast and a missed run self-heals while the window still covers it."""
    have = {}
    for r in read_csv(path):
        day = r.get("ts", "")[:10]
        have[day] = have.get(day, 0) + 1
    days = []
    for delta in range(0, span):
        day = str(today - timedelta(days=delta))
        if delta == 0 or have.get(day, 0) < FULL_SESSION_BARS:
            days.append(day)
    return days


def _fetch_days(symbol, days):
    rows = []
    for day in days:
        data = http_get_json(
            f"{EGXHUB}/api/stocks/{symbol}/chart?from={day}&to={day}"
        )
        if data and isinstance(data, dict) and "candles" in data:
            rows.extend(_candles_to_rows(data))
        # Several missing/partial days can trigger multiple requests per stock.
        # Space every chart request, not just each stock, to avoid EGXHub 429s.
        time.sleep(REQUEST_SLEEP)
    return rows


def egxhub_intraday(symbol, path):
    """Today plus any missing/partial day in the last 4. EGXHub keeps 5-minute
    bars for only the last ~3 sessions, so this captures today and self-heals
    a missed recent day inside that window. Merge by ts never duplicates."""
    today = datetime.now(CAIRO).date()
    return _fetch_days(symbol, _days_needed(path, today, 5))


BACKFILL = os.environ.get("BACKFILL") == "1"


def egxhub_intraday_backfill(symbol, path):
    """Wider net for a one-off backfill run: last 8 days, day by day."""
    today = datetime.now(CAIRO).date()
    return _fetch_days(symbol, _days_needed(path, today, 9))


def main():
    stocks = read_csv("instruments/stocks.csv")
    if not stocks:
        print("::error::instruments/stocks.csv is empty, run fetch_instruments first")
        return {"problems": ["no instrument list"]}

    problems, warnings = [], []
    updated, total_bars = 0, 0
    for i, s in enumerate(stocks):
        sym = s["symbol"]
        path = f"data/stocks/intraday/{sym}.csv"
        if BACKFILL:
            rows = egxhub_intraday_backfill(sym, path)
        else:
            rows = egxhub_intraday(sym, path)
        if not rows:
            warnings.append(f"{sym}: no new intraday candles (up to date, market closed, or no trades)")
        else:
            merged = merge_rows(read_csv(path), rows, "ts")
            write_csv(path, FIELDS, merged)
            updated += 1
            total_bars += len(rows)
        if (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(stocks)} stocks")
        time.sleep(SLEEP)

    if updated < len(stocks) * 0.5:
        problems.append(
            f"intraday: only {updated}/{len(stocks)} stocks returned candles "
            "(expected most stocks during/after a session)"
        )

    status = {
        "area": "stocks-intraday",
        "backfill": BACKFILL,
        "stocks_total": len(stocks),
        "stocks_with_candles": updated,
        "bars_this_run": total_bars,
        "warnings_count": len(warnings),
        "problems": problems,
    }
    save_status("status_intraday.json", status)
    print(f"Intraday: {updated}/{len(stocks)} stocks, {total_bars} bars")
    for p in problems:
        print(f"::error::{p}")
    return status


if __name__ == "__main__":
    import sys

    sys.exit(1 if main()["problems"] else 0)

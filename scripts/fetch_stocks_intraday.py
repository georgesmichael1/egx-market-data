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


def egxhub_intraday(symbol):
    data = http_get_json(f"{EGXHUB}/api/stocks/{symbol}/chart?timeframe=1D")
    if not data or not isinstance(data, dict) or "candles" not in data:
        return []
    rows = []
    for c in data["candles"]:
        t = c.get("time")
        close = c.get("close")
        if not isinstance(t, int) or close is None or close <= 0:
            continue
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


BACKFILL = os.environ.get("BACKFILL") == "1"


def egxhub_intraday_backfill(symbol):
    """Ask for each of the last 7 days individually (longer ranges come back
    downsampled to daily). EGXHub keeps 5-minute bars for only the last ~3
    trading sessions; days already rolled to daily return one date-string
    candle, which is skipped here."""
    today = datetime.now(CAIRO).date()
    rows = []
    for delta in range(1, 8):
        day = today - timedelta(days=delta)
        data = http_get_json(
            f"{EGXHUB}/api/stocks/{symbol}/chart?from={day}&to={day}"
        )
        if not data or not isinstance(data, dict) or "candles" not in data:
            continue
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


def main():
    stocks = read_csv("instruments/stocks.csv")
    if not stocks:
        print("::error::instruments/stocks.csv is empty, run fetch_instruments first")
        return {"problems": ["no instrument list"]}

    problems, warnings = [], []
    updated, total_bars = 0, 0
    for i, s in enumerate(stocks):
        sym = s["symbol"]
        rows = egxhub_intraday_backfill(sym) if BACKFILL else egxhub_intraday(sym)
        if not rows:
            warnings.append(f"{sym}: no intraday candles (market closed or no trades)")
        else:
            path = f"data/stocks/intraday/{sym}.csv"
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

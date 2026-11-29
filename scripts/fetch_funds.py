"""Investment fund NAVs (sanadi2 el estesmar).

Funds are not exchange-traded: they publish one NAV per day. Intraday fund
prices do not exist.

Sources:
  EGXHub chart API  /api/funds/{CODE}/chart?timeframe=1Y  (daily NAV, ~54 funds)
  SNDUK             snduk.com/eg/funds/{slug}              (latest daily NAV,
                    covers funds EGXHub lacks, e.g. Thndr T70, Beltone Meya Meya)
  SNDUK history     snduk.com/eg/funds/{slug}/history      (monthly NAV back to
                    inception; refreshed on backfill or Sundays)

Writes:
  data/funds/daily/{CODE}.csv    date,nav,source
  data/funds/monthly/{CODE}.csv  month,date,nav,change_pct
  instruments/funds_snduk.csv    slug,name,code,manager,fund_type
  status_funds.json
"""

import os
import re
import time

from common import (
    EGXHUB,
    SNDUK,
    clean_number,
    http_get,
    http_get_json,
    merge_rows,
    now_cairo,
    read_csv,
    save_status,
    write_csv,
)

DAILY_FIELDS = ["date", "nav", "source"]
MONTHLY_FIELDS = ["month", "date", "nav", "change_pct"]
SLEEP = 0.15
BACKFILL = os.environ.get("BACKFILL") == "1"
MONTHLY = BACKFILL or os.environ.get("MONTHLY") == "1"


def egxhub_fund_nav(code):
    data = http_get_json(f"{EGXHUB}/api/funds/{code}/chart?timeframe=1Y")
    if not data or not isinstance(data, dict) or "candles" not in data:
        return []
    rows = []
    for c in data["candles"]:
        d = str(c.get("time", ""))[:10]
        nav = c.get("close")
        if not d or nav is None or nav <= 0:
            continue
        rows.append({"date": d, "nav": nav, "source": "egxhub"})
    return rows


FUND_CODE_RE = re.compile(r"Fund code:\s*([A-Za-z0-9-]+)")
NAV_RE = re.compile(
    r'<div class="text-2xl font-bold">EGP\s*(?:&nbsp;)?\s*([0-9.,]+)</div>.*?'
    r"Document Price - Last Updated:<!-- --> <span[^>]*>([^<]+)</span>",
    re.S,
)
MANAGER_RE = re.compile(r"managed by\s*([^.<]+)")
TYPE_RE = re.compile(r"Fund type:\s*([a-z-]+)")
MONTH_ROW_RE = re.compile(
    r"<tr><td>([A-Za-z]+ \d{4})</td><td>(\d{4}-\d{2}-\d{2})</td>"
    r"<td>([0-9.]+) EGP</td><td>([^<]*)</td></tr>"
)


def snduk_fund(slug):
    """Latest NAV + fund facts from the SNDUK fund page."""
    html = http_get(f"{SNDUK}/eg/funds/{slug}?lang=en", timeout=45)
    if not html:
        return None
    code_m = FUND_CODE_RE.search(html)
    nav_m = NAV_RE.search(html)
    mgr_m = MANAGER_RE.search(html)
    type_m = TYPE_RE.search(html)
    out = {
        "code": code_m.group(1).upper() if code_m else "",
        "manager": mgr_m.group(1).strip() if mgr_m else "",
        "fund_type": type_m.group(1) if type_m else "",
    }
    if nav_m:
        nav = clean_number(nav_m.group(1))
        # date looks like '11/29/26, 12:00 AM' (US order, 2-digit year)
        dm = re.match(r"(\d{2})/(\d{2})/(\d{2})", nav_m.group(2).strip())
        if nav and dm:
            y = 2000 + int(dm.group(3))
            out["latest"] = {"date": f"{y}-{dm.group(1)}-{dm.group(2)}", "nav": nav}
    return out


def snduk_monthly(slug):
    html = http_get(f"{SNDUK}/eg/funds/{slug}/history?lang=en", timeout=45)
    if not html:
        return []
    return [
        {"month": m.group(1), "date": m.group(2), "nav": m.group(3),
         "change_pct": m.group(4).replace("%", "").replace("+", "")}
        for m in MONTH_ROW_RE.finditer(html)
    ]


def main():
    egxhub_funds = read_csv("instruments/funds_egxhub.csv")
    snduk_funds = read_csv("instruments/funds_snduk.csv")
    if not egxhub_funds and not snduk_funds:
        print("::error::no fund instrument lists, run fetch_instruments first")
        return {"problems": ["no fund lists"]}

    problems, warnings = [], []

    # 1) EGXHub funds: daily NAV series.
    egxhub_codes = set()
    updated_h = 0
    for f in egxhub_funds:
        code = f["code"]
        rows = egxhub_fund_nav(code)
        if rows:
            egxhub_codes.add(code)
            path = f"data/funds/daily/{code}.csv"
            write_csv(path, DAILY_FIELDS, merge_rows(read_csv(path), rows, "date"))
            updated_h += 1
        else:
            warnings.append(f"egxhub fund {code}: no NAV candles")
        time.sleep(SLEEP)
    print(f"EGXHub funds updated: {updated_h}/{len(egxhub_funds)}")

    # 2) SNDUK funds: latest daily NAV (all funds), monthly history on schedule.
    snduk_rows_out = []
    updated_s, monthly_done = 0, 0
    for i, f in enumerate(snduk_funds):
        slug = f["slug"]
        info = snduk_fund(slug)
        if not info:
            warnings.append(f"snduk {slug}: page unreadable")
            continue
        snduk_rows_out.append(
            {"slug": slug, "name": f.get("name", ""), "code": info["code"],
             "manager": info["manager"], "fund_type": info["fund_type"]}
        )
        code = info["code"] or slug.upper().replace("-", "_")
        if info.get("latest"):
            path = f"data/funds/daily/{code}.csv"
            new = [{"date": info["latest"]["date"], "nav": info["latest"]["nav"],
                    "source": "snduk"}]
            write_csv(path, DAILY_FIELDS, merge_rows(read_csv(path), new, "date"))
            updated_s += 1
        if MONTHLY:
            rows = snduk_monthly(slug)
            if rows:
                path = f"data/funds/monthly/{code}.csv"
                write_csv(path, MONTHLY_FIELDS,
                          merge_rows(read_csv(path), rows, "date"))
                monthly_done += 1
            time.sleep(SLEEP)
        if (i + 1) % 25 == 0:
            print(f"  {i + 1}/{len(snduk_funds)} SNDUK funds")
        time.sleep(SLEEP)

    write_csv("instruments/funds_snduk.csv",
              ["slug", "name", "code", "manager", "fund_type"], snduk_rows_out)

    if updated_h + updated_s == 0:
        problems.append("no fund NAVs updated at all")

    status = {
        "area": "funds",
        "egxhub_funds_total": len(egxhub_funds),
        "egxhub_funds_updated": updated_h,
        "snduk_funds_total": len(snduk_funds),
        "snduk_funds_updated": updated_s,
        "monthly_refreshed": monthly_done,
        "warnings": warnings[:50],
        "problems": problems,
    }
    save_status("status_funds.json", status)
    print(f"SNDUK funds updated: {updated_s}/{len(snduk_funds)}; monthly: {monthly_done}")
    for p in problems:
        print(f"::error::{p}")
    return status


if __name__ == "__main__":
    import sys

    sys.exit(1 if main()["problems"] else 0)

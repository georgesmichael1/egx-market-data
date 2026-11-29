"""Daily snapshot: EGX indices + full-market snapshot table.

Sources (server-rendered EGXHub pages, same values the website shows):
  egxhub.com            EGX 30 / EGX 70 / EGX 100 index values
  egxhub.com/MarketData all 289 stocks: price, change, high/low, volume, value, P/E

Writes:
  data/indices.csv                  date,egx30,egx70,egx100
  data/snapshots/{YYYY-MM-DD}.csv   symbol,price,change_pct,high,low,volume,value,pe
"""

import html as html_mod
import re

from common import EGXHUB, clean_number, http_get, merge_rows, now_cairo, read_csv, write_csv


def parse_indices(html):
    """Homepage index values from the nav badge elements (id=navBadgeEgx30 etc)."""
    out = {}
    for key, el_id in (("egx30", "navBadgeEgx30"), ("egx70", "navBadgeEgx70"),
                       ("egx100", "navBadgeEgx100")):
        m = re.search(rf'id="{el_id}">\s*([0-9][0-9,]*\.?[0-9]*)', html)
        if m:
            out[key] = clean_number(m.group(1))
    return out


def parse_snapshot(html):
    rows = []
    for m in re.finditer(
        r'<tr class="stock-row[^"]*" data-symbol="([^"]+)"(.*?)</tr>', html, re.S
    ):
        sym, body = m.group(1), m.group(2)

        def cell(cls, occurrence=0):
            found = re.findall(rf'md-{cls}[\s"][^>]*>\s*(.*?)</td>', body, re.S)
            if occurrence >= len(found):
                return ""
            return html_mod.unescape(re.sub(r"<[^>]+>", " ", found[occurrence]))

        price = clean_number(cell("px"))
        chg = clean_number(cell("chg"))
        hl = re.findall(r"[\d,]+\.?\d*", cell("hl"))
        rows.append(
            {
                "symbol": sym,
                "price": price if price is not None else "",
                "change_pct": chg if chg is not None else "",
                "high": clean_number(hl[0]) if len(hl) > 0 else "",
                "low": clean_number(hl[1]) if len(hl) > 1 else "",
                "volume": clean_number(cell("vol")),
                "value": clean_number(cell("val", 0)),
                "pe": clean_number(cell("val", 1)),
            }
        )
    for r in rows:  # keep missing values empty, never zero
        for k in ("volume", "value", "pe"):
            if r[k] is None:
                r[k] = ""
    return rows


def main():
    problems = []
    today = now_cairo().strftime("%Y-%m-%d")

    home = http_get(f"{EGXHUB}/", timeout=60)
    idx = parse_indices(home or "")
    if idx:
        new = [{"date": today, "egx30": idx.get("egx30", ""),
                "egx70": idx.get("egx70", ""), "egx100": idx.get("egx100", "")}]
        write_csv("data/indices.csv", ["date", "egx30", "egx70", "egx100"],
                  merge_rows(read_csv("data/indices.csv"), new, "date"))
        print(f"Indices: {idx}")
    else:
        problems.append("could not parse index values from EGXHub homepage")

    md = http_get(f"{EGXHUB}/MarketData", timeout=60)
    snap = parse_snapshot(md or "")
    if len(snap) >= 250:
        write_csv(f"data/snapshots/{today}.csv",
                  ["symbol", "price", "change_pct", "high", "low", "volume", "value", "pe"],
                  snap)
        print(f"Snapshot: {len(snap)} stocks for {today}")
    else:
        problems.append(f"market snapshot looks short: {len(snap)} stocks")

    for p in problems:
        print(f"::error::{p}")
    return problems


if __name__ == "__main__":
    import sys

    sys.exit(1 if main() else 0)

"""Refresh instrument lists.

Stocks: EGXHub /MarketData (server-rendered table, all 289 listed stocks).
Funds: EGXHub /Fund cards + SNDUK /eg/funds listing (covers funds EGXHub lacks,
e.g. Thndr T70 and Beltone Meya Meya).

Writes:
  instruments/stocks.csv       symbol,name_ar,sector
  instruments/funds_egxhub.csv code,name_ar,on_thndr
  instruments/funds_snduk.csv  slug,name
"""

import re

from common import EGXHUB, SNDUK, http_get, write_csv


def parse_egxhub_stocks(html):
    rows = []
    for m in re.finditer(
        r'<tr class="stock-row[^"]*" data-symbol="([^"]+)" data-name="([^"]*)" data-sector="([^"]*)"',
        html,
    ):
        rows.append(
            {"symbol": m.group(1), "name_ar": m.group(2), "sector": m.group(3)}
        )
    return rows


def parse_egxhub_funds(html):
    """Fund cards: <span class="stock-ticker-chip">$AZG</span> ... <h3> name."""
    chips = list(
        re.finditer(r'<span class="stock-ticker-chip"[^>]*>\s*\$([A-Z0-9-]+)\s*</span>', html)
    )
    rows = []
    seen = set()
    for m in chips:
        code = m.group(1)
        if code in seen:
            continue
        seen.add(code)
        tail = html[m.end() : m.end() + 4000]
        h = re.search(r"<h3[^>]*>(.*?)</h3>", tail, re.S)
        name = re.sub(r"<[^>]+>", "", h.group(1)).strip() if h else ""
        on_thndr = "Thndr" in tail[:1500]
        rows.append({"code": code, "name_ar": name, "on_thndr": "1" if on_thndr else "0"})
    return rows


def parse_snduk_fund_list_slugs(html):
    return set(re.findall(r'/eg/funds/([a-z0-9-]+)', html))


def main():
    problems = []

    html = http_get(f"{EGXHUB}/MarketData", timeout=60)
    stocks = parse_egxhub_stocks(html or "")
    write_csv("instruments/stocks.csv", ["symbol", "name_ar", "sector"], stocks)
    print(f"EGXHub stocks: {len(stocks)}")
    if len(stocks) < 250:
        problems.append(f"EGXHub stock list looks short: {len(stocks)}")

    html = http_get(f"{EGXHUB}/Fund", timeout=60)
    funds_h = parse_egxhub_funds(html or "")
    write_csv("instruments/funds_egxhub.csv", ["code", "name_ar", "on_thndr"], funds_h)
    print(f"EGXHub funds: {len(funds_h)}")
    if len(funds_h) < 40:
        problems.append(f"EGXHub fund list looks short: {len(funds_h)}")

    # SNDUK: the /eg/funds listing shows only a subset; the sitemap lists
    # every fund page (incl. Thndr T70, thndr-gold). Merge both sources.
    skip = {"compare", "categories", "bond", ""}
    slugs = set()
    html = http_get(f"{SNDUK}/eg/funds?lang=en", timeout=60)
    slugs.update(parse_snduk_fund_list_slugs(html or ""))
    sm = http_get(f"{SNDUK}/sitemap.xml", timeout=60)
    slugs.update(parse_snduk_fund_list_slugs(sm or ""))
    funds_s = [
        {"slug": s, "name": s.replace("-", " ")} for s in sorted(slugs) if s not in skip
    ]
    write_csv("instruments/funds_snduk.csv", ["slug", "name"], funds_s)
    print(f"SNDUK funds: {len(funds_s)}")
    if len(funds_s) < 80:
        problems.append(f"SNDUK fund list looks short: {len(funds_s)}")

    for p in problems:
        print(f"::error::{p}")
    return problems


if __name__ == "__main__":
    import sys

    sys.exit(1 if main() else 0)

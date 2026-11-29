"""Offline parser tests with small fixtures. No network."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from common import merge_rows
from fetch_indices import parse_indices, parse_snapshot
from fetch_instruments import (
    parse_egxhub_funds,
    parse_egxhub_stocks,
    parse_snduk_fund_list_slugs,
)

MD_HTML = """
<tbody>
<tr class="stock-row md-row" data-symbol="AALR" data-name="شركة أ" data-sector="الأغذية والمشروبات">
<td class="md-td"><a href="/stock/aalr" class="md-sym">$AALR</a></td>
<td class="md-td md-name">شركة أ</td>
<td class="price-cell md-td md-px" id="price-AALR">224.98 <span class="md-unit">ج.م</span></td>
<td class="change-cell md-td md-chg md-up" id="change-AALR">&#x2B;3.21%</td>
<td class="md-td md-hl"><span class="md-up">225.50</span> / <span class="md-dn">217.98</span></td>
<td class="md-td">4,055</td>
<td class="md-td">888,045 ج.م</td>
<td class="md-td">12.0</td>
</tr>
</tbody>
"""

FUND_HTML = """
<span class="stock-ticker-chip" style="color:gold;"> $AZG </span>
<span title="متاح داخل تطبيق ثندر"><i></i> Thndr </span>
<h3 class="fund-name">صندوق أزيموت للذهب (AZ-Gold)</h3>
<span class="stock-ticker-chip"> $B70 </span>
<h3>صندوق بلتون المتداول إي جي إكس 70 (B70)</h3>
"""

SNDUK_LIST = '<a href="/eg/funds/thndr-t70-fund">x</a><a href="/eg/funds/beltone-meya-100">y</a><a href="/eg/funds/compare">z</a>'

HOME_HTML = ('<span class="index-quick-val num-mono" id="navBadgeEgx30">50,191.20</span>'
             '<span class="index-quick-val num-mono" id="navBadgeEgx70">16,810.40</span>'
             '<span class="index-quick-val num-mono" id="navBadgeEgx100">22,546.10</span>')


class TestParsers(unittest.TestCase):
    def test_stocks(self):
        rows = parse_egxhub_stocks(MD_HTML)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["symbol"], "AALR")
        self.assertEqual(rows[0]["sector"], "الأغذية والمشروبات")

    def test_snapshot(self):
        rows = parse_snapshot(MD_HTML)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["price"], 224.98)
        self.assertEqual(r["change_pct"], 3.21)
        self.assertEqual(r["high"], 225.50)
        self.assertEqual(r["low"], 217.98)

    def test_funds_egxhub(self):
        rows = parse_egxhub_funds(FUND_HTML)
        self.assertEqual([r["code"] for r in rows], ["AZG", "B70"])
        self.assertEqual(rows[0]["on_thndr"], "1")
        self.assertIn("أزيموت", rows[0]["name_ar"])

    def test_snduk_list(self):
        slugs = parse_snduk_fund_list_slugs(SNDUK_LIST)
        self.assertIn("thndr-t70-fund", slugs)
        self.assertGreaterEqual(len(slugs), 2)

    def test_indices(self):
        idx = parse_indices(HOME_HTML)
        self.assertEqual(idx["egx30"], 50191.20)
        self.assertEqual(idx["egx70"], 16810.40)
        self.assertEqual(idx["egx100"], 22546.10)

    def test_merge_wins_and_sorts(self):
        old = [{"date": "2026-11-27", "close": "1.0"}, {"date": "2026-11-26", "close": "1.0"}]
        new = [{"date": "2026-11-27", "close": "2.0"}]
        merged = merge_rows(old, new, "date")
        self.assertEqual([r["date"] for r in merged], ["2026-11-26", "2026-11-27"])
        self.assertEqual(merged[1]["close"], "2.0")


if __name__ == "__main__":
    unittest.main()

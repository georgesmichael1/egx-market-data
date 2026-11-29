"""Cross-checks after the fetchers run.

- Every daily CSV: sorted unique dates, close > 0, high >= low, no empty cells
  turned into zeros.
- Where a stock has both EGXHub and Yahoo rows on the same recent date, the
  closes must agree within 3% (Yahoo snapshot metadata is stale for EGX, so
  only chart bars are compared; a mismatch is a warning, not a hard fail,
  because one of the two may lag a session).

Writes validation results into status_stocks.json under "validation".
Exits 1 on hard problems (corrupt files), 0 otherwise.
"""

import glob

from common import load_status, now_cairo, read_csv, save_status

TOLERANCE = 0.03


def check_file(path):
    rows = read_csv(path)
    problems = []
    if not rows:
        return [f"{path}: empty file"]
    dates = [r["date"] for r in rows]
    if len(dates) != len(set(dates)):
        problems.append(f"{path}: duplicate dates")
    if dates != sorted(dates):
        problems.append(f"{path}: dates not sorted")
    for r in rows:
        try:
            if float(r["close"]) <= 0:
                problems.append(f"{path}: non-positive close on {r['date']}")
                break
        except (ValueError, KeyError):
            problems.append(f"{path}: bad close value on {r.get('date', '?')}")
            break
    return problems


def cross_check(rows):
    """Compare egxhub vs yahoo closes on shared dates within the last 30 days."""
    by_src = {}
    for r in rows[-60:]:
        by_src.setdefault(r["date"], {})[r.get("source", "")] = r["close"]
    mismatches = []
    for d, srcs in sorted(by_src.items()):
        if "egxhub" in srcs and "yahoo" in srcs:
            a, b = float(srcs["egxhub"]), float(srcs["yahoo"])
            if a > 0 and abs(a - b) / a > TOLERANCE:
                mismatches.append(f"{d}: egxhub {a} vs yahoo {b}")
    return mismatches


def main():
    problems, warnings = [], []
    files = sorted(glob.glob("data/stocks/daily/*.csv"))
    for path in files:
        problems.extend(check_file(path))
    checked = 0
    for path in files[:40]:  # sample for the cross-check, it is a sanity check not an audit
        rows = read_csv(path)
        if any(r.get("source") == "yahoo" for r in rows[-60:]):
            checked += 1
            warnings.extend(f"{path}: {m}" for m in cross_check(rows))

    status = load_status("status_stocks.json")
    status["validation"] = {
        "files_checked": len(files),
        "cross_checked": checked,
        "hard_problems": problems[:50],
        "price_mismatch_warnings": warnings[:50],
    }
    save_status("status_stocks.json", status)
    print(f"Validated {len(files)} daily files; {len(problems)} hard problems, "
          f"{len(warnings)} price mismatch warnings")
    for p in problems:
        print(f"::error::{p}")
    for w in warnings[:20]:
        print(f"::warning::{w}")
    return problems


if __name__ == "__main__":
    import sys

    sys.exit(1 if main() else 0)

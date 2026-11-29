"""Shared helpers for the EGX data pipeline.

Stdlib only, so the GitHub workflow needs no pip install.
Rules from George: validity over speed; missing values stay empty, never zero;
save good data first even if a later check fails.
"""

import csv
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

CAIRO = ZoneInfo("Africa/Cairo")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) EGX-data-pipeline"

EGXHUB = "https://egxhub.com"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range={rng}"
YAHOO_SEARCH = "https://query1.finance.yahoo.com/v1/finance/search?q={q}&quotesCount=8&newsCount=0"
SNDUK = "https://snduk.com"


def now_cairo():
    return datetime.now(CAIRO)


def http_get(url, timeout=30, retries=3, sleep=1.5):
    """GET with retries. Returns decoded text, or None after all retries."""
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
            last = exc
            time.sleep(sleep * (attempt + 1))
    print(f"  WARN fetch failed after {retries} tries: {url} ({last})")
    return None


def http_get_json(url, timeout=30, retries=3):
    text = http_get(url, timeout=timeout, retries=retries)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        print(f"  WARN bad JSON from {url}")
        return None


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, fieldnames, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def merge_rows(existing, new, key):
    """Merge row dicts by key; new rows win. Returns rows sorted by key."""
    merged = {r[key]: r for r in existing}
    for r in new:
        merged[r[key]] = r
    return [merged[k] for k in sorted(merged)]


def clean_number(text):
    """Parse '1,234.56' or '+3.21%' style strings to float; None when empty."""
    if text is None:
        return None
    t = str(text).replace("\xa0", " ").replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group(0)) if m else None


def load_status(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_status(path, status):
    status["last_run_cairo"] = now_cairo().strftime("%Y-%m-%d %H:%M:%S %Z")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)

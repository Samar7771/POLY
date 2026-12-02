"""
Read-only Polymarket collector.
Each run writes a small compressed CSV (snap_*.csv.gz) plus a market-name
lookup (meta.csv.gz) into ./out. The workflow uploads them to a daily GitHub
Release, so nothing grows inside the repo itself.
"""
import csv
import gzip
import json
import os
import re
import time
from datetime import datetime, timezone

import requests

GAMMA_URL = "https://gamma-api.polymarket.com/markets"
OUT_DIR = "out"

# --- What to track -------------------------------------------------
# Option A: exact markets, by slug (the last part of the market's URL).
WATCH_SLUGS = [
    # "will-the-fed-cut-rates-in-december",
]
# Option B: any active market whose question contains these words.
WATCH_KEYWORDS = [
    # "cpi", "recession",
]
# If both lists are empty, it tracks every market it can find.
# If both have entries, the slugs win.

ORDERINGS = [
    ("volume24hr", "false"), ("volume24hr", "true"),
    ("volume", "false"), ("volume", "true"),
    ("liquidity", "false"), ("liquidity", "true"),
    ("startDate", "false"), ("startDate", "true"),
    ("endDate", "false"), ("endDate", "true"),
]


def get_page(params):
    resp = None
    for attempt in range(3):
        resp = requests.get(GAMMA_URL, params=params, timeout=20)
        if resp.status_code == 429:
            time.sleep(5 * (attempt + 1))
            continue
        return resp
    return resp


def fetch_active_markets(max_pages=100, page_size=100):
    seen = {}
    for order, ascending in ORDERINGS:
        for page in range(max_pages):
            resp = get_page({
                "active": "true",
                "closed": "false",
                "limit": page_size,
                "offset": page * page_size,
                "order": order,
                "ascending": ascending,
            })
            if resp.status_code in (400, 422):
                break
            resp.raise_for_status()
            batch = resp.json()
            if not batch:
                break
            for m in batch:
                seen[m["id"]] = m
            time.sleep(0.1)
    return list(seen.values())


def select_markets():
    if WATCH_SLUGS:
        found = {}
        for slug in WATCH_SLUGS:
            resp = get_page({"slug": slug})
            if resp.status_code == 200:
                for m in resp.json():
                    found[m["id"]] = m
            else:
                print(f"Could not fetch {slug}: {resp.status_code}")
            time.sleep(0.1)
        return list(found.values())

    markets = fetch_active_markets()
    if WATCH_KEYWORDS:
        pattern = re.compile(
            r"\b(" + "|".join(re.escape(k) for k in WATCH_KEYWORDS) + r")\b",
            re.I,
        )
        markets = [m for m in markets if pattern.search(m.get("question") or "")]
    return markets


def parse_prices(m):
    try:
        prices = m.get("outcomePrices")
        if isinstance(prices, str):
            prices = json.loads(prices)
        return float(prices[0]), float(prices[1])
    except (TypeError, ValueError, IndexError):
        return None, None


def main():
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    stamp = now.strftime("%Y%m%d_%H%M%S")
    markets = select_markets()
    os.makedirs(OUT_DIR, exist_ok=True)

    saved = 0
    snap_path = os.path.join(OUT_DIR, f"snap_{stamp}.csv.gz")
    with gzip.open(snap_path, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ts", "market_id", "yes_price", "no_price", "volume", "liquidity"])
        for m in markets:
            yes, no = parse_prices(m)
            if yes is None:
                continue
            w.writerow([
                ts, m["id"], yes, no,
                float(m.get("volume") or 0),
                float(m.get("liquidity") or 0),
            ])
            saved += 1

    meta_path = os.path.join(OUT_DIR, "meta.csv.gz")
    with gzip.open(meta_path, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["market_id", "question", "slug", "end_date"])
        for m in markets:
            w.writerow([m["id"], m.get("question"), m.get("slug"), m.get("endDate")])

    print(f"{ts}: matched {len(markets)} markets, saved {saved} snapshots")


if __name__ == "__main__":
    main()

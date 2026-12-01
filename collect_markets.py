"""
Read-only Polymarket data collector.
Pulls public market data (no account, no trading) and logs snapshots to SQLite
so you can backtest and paper-trade strategies later.

Usage:
    pip install requests
    python collect_markets.py            # one snapshot
    python collect_markets.py --loop 300 # snapshot every 300 seconds
"""
import argparse
import json
import sqlite3
import time
from datetime import datetime, timezone

import requests

GAMMA_URL = "https://gamma-api.polymarket.com/markets"
DB_PATH = "markets.db"
SAVE_ALL = True

# Keywords for macro / financial / climate markets (the kinds you can
# legally trade from Alberta via IBKR/Wealthsimple). Edit freely.
KEYWORDS = [
    "cpi", "inflation", "fed", "interest rate", "rate cut", "recession",
    "gdp", "unemployment", "jobs report", "temperature", "hottest",
    "s&p", "nasdaq", "bitcoin", "oil",
]


def init_db(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS markets (
            id TEXT PRIMARY KEY,
            question TEXT,
            slug TEXT,
            end_date TEXT
        );
        CREATE TABLE IF NOT EXISTS snapshots (
            ts TEXT,
            market_id TEXT,
            yes_price REAL,
            no_price REAL,
            volume REAL,
            liquidity REAL
        );
        CREATE INDEX IF NOT EXISTS idx_snap ON snapshots (market_id, ts);
        """
    )


def fetch_active_markets(max_pages=100, page_size=100):
    orderings = [
        ("volume24hr", "false"), ("volume24hr", "true"),
        ("volume", "false"), ("volume", "true"),
        ("liquidity", "false"), ("liquidity", "true"),
        ("startDate", "false"), ("startDate", "true"),
        ("endDate", "false"), ("endDate", "true"),
    ]
    seen = {}
    for order, ascending in orderings:
        for page in range(max_pages):
            resp = requests.get(
                GAMMA_URL,
                params={
                    "active": "true",
                    "closed": "false",
                    "limit": page_size,
                    "offset": page * page_size,
                    "order": order,
                    "ascending": ascending,
                },
                timeout=20,
            )
            if resp.status_code == 422:
                break
            resp.raise_for_status()
            batch = resp.json()
            if not batch:
                break
            for m in batch:
                seen[m["id"]] = m
    return list(seen.values())


def parse_prices(m):
    """outcomePrices comes back as a JSON-encoded string, e.g. '["0.62","0.38"]'."""
    try:
        prices = m.get("outcomePrices")
        if isinstance(prices, str):
            prices = json.loads(prices)
        return float(prices[0]), float(prices[1])
    except (TypeError, ValueError, IndexError):
        return None, None


def matches_keywords(question):
    q = (question or "").lower()
    return any(k in q for k in KEYWORDS)


def snapshot(conn):
    ts = datetime.now(timezone.utc).isoformat()
    markets = fetch_active_markets()
    saved = 0
    for m in markets:
                if not SAVE_ALL and not matches_keywords(m.get("question")):
            continue
        yes, no = parse_prices(m)
        if yes is None:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO markets VALUES (?, ?, ?, ?)",
            (m["id"], m.get("question"), m.get("slug"), m.get("endDate")),
        )
        conn.execute(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)",
            (
                ts,
                m["id"],
                yes,
                no,
                float(m.get("volume") or 0),
                float(m.get("liquidity") or 0),
            ),
        )
        saved += 1
    conn.commit()
    print(f"{ts}: scanned {len(markets)} markets, saved {saved} matching snapshots")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", type=int, default=0, help="seconds between snapshots")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    if args.loop:
        while True:
            try:
                snapshot(conn)
            except requests.RequestException as e:
                print(f"Request failed, will retry: {e}")
            time.sleep(args.loop)
    else:
        snapshot(conn)


if __name__ == "__main__":
    main()

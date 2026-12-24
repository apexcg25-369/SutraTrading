"""
SutraFlow v2.9 Intraday 5m Bar Backfill Tool
Populates `ohlcv_5m` in `cache/market_cache.db` so `research_loop.py` can run
statistically meaningful 70/30 OOS backtests (oos_trades >= 30).

Data source priority:
1. Alpaca Market Data REST v2 (requires ALPACA_API_KEY + ALPACA_SECRET_KEY in env/.env)
2. yfinance fallback (up to ~60 calendar days of 5m bars)

Usage:
  python engine/backfill_5m.py
  python engine/backfill_5m.py --symbols NVDA,AMD,AVGO,MRVL,SITM,SPY,QQQ,META --days 90
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from env_loader import ensure_env_loaded

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DB = os.path.join(BASE_DIR, "cache", "market_cache.db")
DEFAULT_WATCHLIST = ["NVDA", "AMD", "AVGO", "MRVL", "SITM", "SPY", "QQQ", "META"]


def _init_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ohlcv_5m (
            ticker TEXT NOT NULL,
            ts TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            source TEXT NOT NULL,
            PRIMARY KEY (ticker, ts)
        )
        """
    )
    conn.commit()


def _fetch_alpaca_5m(symbol: str, days: int) -> list[tuple]:
    ensure_env_loaded()
    key = (os.environ.get("ALPACA_API_KEY") or "").strip()
    sec = (os.environ.get("ALPACA_SECRET_KEY") or "").strip()
    if not key or not sec:
        return []

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec}
    rows: list[tuple] = []
    page_token: str | None = None

    while True:
        params = {
            "timeframe": "5Min",
            "start": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": "10000",
            "adjustment": "split",
            "feed": "iex",
        }
        if page_token:
            params["page_token"] = page_token
        url = f"https://data.alpaca.markets/v2/stocks/{urllib.parse.quote(symbol)}/bars?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for b in data.get("bars") or []:
            rows.append(
                (
                    symbol,
                    str(b["t"]),
                    float(b["o"]),
                    float(b["h"]),
                    float(b["l"]),
                    float(b["c"]),
                    float(b.get("v") or 0.0),
                    "alpaca_iex",
                )
            )
        page_token = data.get("next_page_token")
        if not page_token:
            break
    return rows


def _fetch_yfinance_5m(symbol: str, days: int) -> list[tuple]:
    try:
        import yfinance as yf  # type: ignore
    except ImportError:
        return []
    period = f"{min(max(days, 5), 60)}d"
    df = yf.download(symbol, period=period, interval="5m", progress=False, auto_adjust=False)
    if df is None or df.empty:
        return []
    rows: list[tuple] = []
    for idx, r in df.iterrows():
        ts = idx.isoformat()
        o = float(r["Open"].iloc[0] if hasattr(r["Open"], "iloc") else r["Open"])
        h = float(r["High"].iloc[0] if hasattr(r["High"], "iloc") else r["High"])
        l = float(r["Low"].iloc[0] if hasattr(r["Low"], "iloc") else r["Low"])
        c = float(r["Close"].iloc[0] if hasattr(r["Close"], "iloc") else r["Close"])
        v = float(r["Volume"].iloc[0] if hasattr(r["Volume"], "iloc") else r["Volume"])
        if c > 0:
            rows.append((symbol, ts, o, h, l, c, v, "yfinance"))
    return rows


def backfill(symbols: list[str], days: int = 90) -> dict[str, dict]:
    os.makedirs(os.path.dirname(CACHE_DB), exist_ok=True)
    conn = sqlite3.connect(CACHE_DB)
    _init_table(conn)
    summary: dict[str, dict] = {}
    try:
        for sym in symbols:
            s = sym.strip().upper()
            if not s:
                continue
            rows: list[tuple] = []
            src = "none"
            try:
                rows = _fetch_alpaca_5m(s, days)
                if rows:
                    src = "alpaca_iex"
            except Exception as exc:
                print(f"[WARN] Alpaca 5m fetch failed for {s}: {exc}")

            if not rows:
                try:
                    rows = _fetch_yfinance_5m(s, days)
                    if rows:
                        src = "yfinance"
                except Exception as exc:
                    print(f"[WARN] yfinance 5m fetch failed for {s}: {exc}")

            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO ohlcv_5m (ticker, ts, open, high, low, close, volume, source) VALUES (?,?,?,?,?,?,?,?)",
                    rows,
                )
                conn.commit()
            summary[s] = {"rows": len(rows), "source": src}
            print(f"  {s:<5} -> {len(rows):>5} bars ({src})")
    finally:
        conn.close()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill 5m OHLCV bars into cache/market_cache.db")
    parser.add_argument("--symbols", default=",".join(DEFAULT_WATCHLIST), help="Comma-separated tickers")
    parser.add_argument("--days", type=int, default=90, help="Lookback calendar days (Alpaca supports 90+; yfinance max 60)")
    args = parser.parse_args()
    syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    print(f"[INFO] Backfilling 5m bars for {syms} ({args.days}d) -> {CACHE_DB}")
    backfill(syms, days=args.days)


if __name__ == "__main__":
    main()

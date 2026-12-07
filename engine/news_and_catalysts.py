"""
SutraFlow Live Breaking News & Earnings Catalyst Guard
Uses Alpaca News API ($0/mo with existing key) + yfinance Earnings Calendar with 60s TTL cache.
"""

import json
import time
import urllib.request
from datetime import date, datetime

from sutra_market_engine import _get_alpaca_keys

_NEWS_CACHE: dict[str, tuple[float, dict]] = {}


def fetch_news_and_earnings(ticker: str, cache_ttl: int = 60) -> dict:
    tk = ticker.split(":")[-1].strip().upper() or "NVDA"
    now_ts = time.time()
    if tk in _NEWS_CACHE and (now_ts - _NEWS_CACHE[tk][0]) < cache_ttl:
        return _NEWS_CACHE[tk][1]

    headlines = []
    key, secret = _get_alpaca_keys()
    if key and secret:
        try:
            url = f"https://data.alpaca.markets/v1beta1/news?symbols={tk}&limit=8&sort=desc"
            req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
            with urllib.request.urlopen(req, timeout=8) as r:
                items = json.loads(r.read().decode("utf-8")).get("news", [])
            for n in items:
                hl = (n.get("headline") or "").strip()
                if not hl:
                    continue
                low = hl.lower()
                sent = "BULL" if any(w in low for w in ("beat", "surge", "rally", "upgrade", "record", "jump", "soar", "raise", "bull")) else (
                    "BEAR" if any(w in low for w in ("miss", "drop", "plunge", "downgrade", "cut", "lawsuit", "slump", "fall", "bear", "warn")) else "NEUTRAL"
                )
                headlines.append({
                    "title": hl,
                    "source": n.get("source") or "Alpaca",
                    "time": (n.get("created_at") or "")[:16].replace("T", " "),
                    "url": n.get("url") or "",
                    "sentiment": sent,
                })
        except Exception:
            pass

    # Earnings date via yfinance
    earnings_date = None
    days_to_earnings = None
    try:
        import yfinance as yf
        cal = yf.Ticker(tk).calendar
        if isinstance(cal, dict) and cal.get("Earnings Date"):
            ed = cal["Earnings Date"][0]
            ed_date = ed.date() if hasattr(ed, "date") else date.fromisoformat(str(ed)[:10])
            earnings_date = ed_date.isoformat()
            days_to_earnings = (ed_date - date.today()).days
    except Exception:
        pass

    earnings_warning = None
    if days_to_earnings is not None and 0 <= days_to_earnings <= 14:
        earnings_warning = f"EARNINGS IN {days_to_earnings} DAY(S) ({earnings_date}) — High gap risk on swing OCO!"

    res = {
        "ok": True,
        "ticker": tk,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "earnings_date": earnings_date,
        "days_to_earnings": days_to_earnings,
        "earnings_warning": earnings_warning,
        "headlines": headlines[:8],
    }
    _NEWS_CACHE[tk] = (now_ts, res)
    return res

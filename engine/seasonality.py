"""
SutraFlow 5-Year Seasonal Tendencies Engine
Computes historical 5-year average monthly cumulative return curve vs. current-year YTD curve
for any stock using Alpaca Daily Bars (native Windows SSL urllib, 30m TTL cache).
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

_SEAS_CACHE: dict[str, tuple[float, dict]] = {}
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def compute_seasonal_tendencies(ticker: str, years: int = 5) -> dict:
    tk = ticker.upper().split(":")[-1]
    now = time.time()
    if tk in _SEAS_CACHE and (now - _SEAS_CACHE[tk][0]) < 1800.0:
        return _SEAS_CACHE[tk][1]

    key = os.environ.get("ALPACA_API_KEY", "").strip()
    sec = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    if not key or not sec:
        return {"ok": False, "ticker": tk, "error": "Missing Alpaca credentials"}

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=365 * (years + 1))
    url = (
        f"https://data.alpaca.markets/v2/stocks/{tk}/bars"
        f"?timeframe=1Day&start={start.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        f"&end={end.strftime('%Y-%m-%dT%H:%M:%SZ')}&limit=5000&feed=iex&adjustment=split"
    )
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            bars = json.loads(r.read().decode("utf-8")).get("bars") or []
    except Exception as e:
        return {"ok": False, "ticker": tk, "error": str(e)}

    if len(bars) < 60:
        return {"ok": False, "ticker": tk, "error": "Insufficient daily history for seasonality"}

    # Group month-end closes by (year, month)
    ym_close: dict[tuple[int, int], float] = {}
    ym_open: dict[tuple[int, int], float] = {}
    for b in bars:
        t = b["t"]
        y, m = int(t[:4]), int(t[5:7])
        if (y, m) not in ym_open:
            ym_open[(y, m)] = float(b["o"])
        ym_close[(y, m)] = float(b["c"])

    cur_year = end.year
    cur_month = end.month
    monthly_rets: dict[int, list[float]] = defaultdict(list)
    ytd_rets: dict[int, float] = {}

    for (y, m), c in sorted(ym_close.items()):
        o = ym_open.get((y, m), c)
        if o <= 0:
            continue
        ret_pct = ((c - o) / o) * 100.0
        if y == cur_year:
            ytd_rets[m] = round(ret_pct, 2)
        elif y >= cur_year - years:
            monthly_rets[m].append(ret_pct)

    avg_monthly = []
    hist_cum = []
    ytd_cum = []
    h_acc = 0.0
    y_acc = 0.0
    for m in range(1, 13):
        vals = monthly_rets.get(m, [])
        avg_m = round(sum(vals) / len(vals), 2) if vals else 0.0
        win_pct = round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 0) if vals else 0.0
        h_acc = round(h_acc + avg_m, 2)
        avg_monthly.append({"month": MONTH_NAMES[m - 1], "avg_ret": avg_m, "win_pct": int(win_pct), "n": len(vals)})
        hist_cum.append(h_acc)
        if m in ytd_rets:
            y_acc = round(y_acc + ytd_rets[m], 2)
            ytd_cum.append(y_acc)
        else:
            ytd_cum.append(None)

    cur_m_stat = avg_monthly[cur_month - 1]
    out = {
        "ok": True,
        "ticker": tk,
        "years": years,
        "current_month": MONTH_NAMES[cur_month - 1],
        "current_month_avg_ret": cur_m_stat["avg_ret"],
        "current_month_win_pct": cur_m_stat["win_pct"],
        "monthly": avg_monthly,
        "hist_cum": hist_cum,
        "ytd_cum": ytd_cum,
    }
    _SEAS_CACHE[tk] = (now, out)
    return out

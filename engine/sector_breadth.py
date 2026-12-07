"""
SutraFlow Live S&P 500 Sector Breadth & Rotation Engine (/api/breadth)
Zero-Bottleneck Design:
  - 1 single Alpaca IEX batch snapshot call across all 11 S&P 500 Sector ETFs + SMH + SPY/QQQ/IWM (~220ms)
  - 60-second TTL cache shared by the 5-Bot Fleet, AI Gatekeeper, and Flow Tape Right Sidebar
  - Outputs: green_count/11, regime (RISK_ON / MIXED / RISK_OFF), SMH relative strength vs SPY,
    and sorted sector leaders/laggards.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime

SECTOR_ETFS = {
    "XLK": "Tech",
    "SMH": "Semis",
    "XLF": "Financials",
    "XLV": "Health",
    "XLE": "Energy",
    "XLY": "Cons Disc",
    "XLC": "Comm Svcs",
    "XLI": "Industrials",
    "XLP": "Staples",
    "XLU": "Utilities",
    "XLB": "Materials",
    "XLRE": "Real Est",
}
CORE_11 = ["XLK", "XLF", "XLV", "XLE", "XLY", "XLC", "XLI", "XLP", "XLU", "XLB", "XLRE"]
BENCHMARKS = ["SPY", "QQQ", "IWM", "DIA"]
ALL_BREADTH_SYMS = list(SECTOR_ETFS.keys()) + BENCHMARKS

_BREADTH_CACHE: dict = {"ts": 0.0, "data": None}


def get_sector_breadth(cache_ttl: float = 60.0) -> dict:
    now = time.time()
    if _BREADTH_CACHE["data"] and (now - _BREADTH_CACHE["ts"]) < cache_ttl:
        return _BREADTH_CACHE["data"]

    key = os.environ.get("ALPACA_API_KEY", "").strip()
    sec = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    if not key or not sec:
        return {"ok": False, "error": "Missing Alpaca credentials"}

    url = f"https://data.alpaca.markets/v2/stocks/snapshots?symbols={','.join(ALL_BREADTH_SYMS)}&feed=iex"
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            snaps = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}

    pct_map: dict[str, float] = {}
    px_map: dict[str, float] = {}
    for sym, snap in snaps.items():
        tr = snap.get("latestTrade") or {}
        prev = snap.get("prevDailyBar") or {}
        daily = snap.get("dailyBar") or {}
        px = float(tr.get("p") or daily.get("c") or 0)
        prev_c = float(prev.get("c") or daily.get("o") or 0)
        if px > 0 and prev_c > 0:
            pct_map[sym] = round(((px - prev_c) / prev_c) * 100.0, 2)
            px_map[sym] = round(px, 2)

    spy_pct = pct_map.get("SPY", 0.0)
    sectors = []
    for etf, name in SECTOR_ETFS.items():
        chg = pct_map.get(etf, 0.0)
        sectors.append({
            "etf": etf,
            "name": name,
            "price": px_map.get(etf, 0.0),
            "chg_pct": chg,
            "rs_vs_spy": round(chg - spy_pct, 2),
        })
    sectors.sort(key=lambda x: x["chg_pct"], reverse=True)

    green_11 = sum(1 for s in CORE_11 if pct_map.get(s, 0.0) > 0)
    if green_11 >= 8:
        regime = "RISK_ON"
    elif green_11 <= 3:
        regime = "RISK_OFF"
    else:
        regime = "MIXED"

    smh_rs = round(pct_map.get("SMH", 0.0) - spy_pct, 2)
    out = {
        "ok": True,
        "regime": regime,
        "green_count": green_11,
        "total_sectors": len(CORE_11),
        "spy_pct": spy_pct,
        "qqq_pct": pct_map.get("QQQ", 0.0),
        "iwm_pct": pct_map.get("IWM", 0.0),
        "dia_pct": pct_map.get("DIA", 0.0),
        "smh_pct": pct_map.get("SMH", 0.0),
        "smh_rs_vs_spy": smh_rs,
        "leaders": sectors[:3],
        "laggards": sectors[-3:][::-1],
        "sectors": sectors,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
    }
    _BREADTH_CACHE["ts"] = now
    _BREADTH_CACHE["data"] = out
    return out


def check_macro_breadth_block(sym: str, side: str) -> str | None:
    """Macro Breadth Guard: block counter-regime bot entries during extreme Risk-On / Risk-Off tapes."""
    b = get_sector_breadth()
    if not b.get("ok"):
        return None
    regime = b["regime"]
    gc = b["green_count"]
    s = side.upper()
    if regime == "RISK_OFF" and s == "BUY":
        return f"Macro Breadth Guard: RISK_OFF ({gc}/11 sectors green, SPY {b['spy_pct']:+.2f}%) — LONG blocked"
    if regime == "RISK_ON" and s == "SELL":
        return f"Macro Breadth Guard: RISK_ON ({gc}/11 sectors green, SPY {b['spy_pct']:+.2f}%) — SHORT blocked"
    # Semi-specific relative strength guard for AI Semis
    if sym.upper() in ("NVDA", "AMD", "AVGO", "SITM", "MRVL", "MU"):
        if s == "BUY" and b["smh_pct"] <= -1.2 and b["smh_rs_vs_spy"] <= -0.6:
            return f"Sector Guard: SMH lagging ({b['smh_pct']:+.2f}%, RS {b['smh_rs_vs_spy']:+.2f}%) — Semi LONG blocked"
        if s == "SELL" and b["smh_pct"] >= 1.2 and b["smh_rs_vs_spy"] >= 0.6:
            return f"Sector Guard: SMH leading ({b['smh_pct']:+.2f}%, RS {b['smh_rs_vs_spy']:+.2f}%) — Semi SHORT blocked"
    return None

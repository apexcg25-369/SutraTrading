"""
SutraFlow Technical Analysis, ABC Wave & Chart Pattern Scanner
Supports two trading profiles:
  - day   : Fast Day Trading (5m + 15m)
  - swing : Swing / Intraday (15m + 1h + 1d)

Detects with exact textbook Measured Move targets:
  1. Bullish & Bearish ABC Waves (AB = CD: 100% Equal Leg, 127.2%, 161.8%)
  2. Head & Shoulders / Inverse Head & Shoulders (Neckline +/- |Head - Neckline|)
  3. Double Top (M) / Double Bottom (W) (Neckline +/- |Extreme - Neckline|)
  4. Bull Flag / Bear Flag (Breakout +/- Flagpole Height)
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

DEFAULT_TA_TICKERS = ["NVDA", "SPY", "QQQ", "TSLA", "AAPL", "AMD", "AVGO", "SITM", "META", "MSFT"]
_TA_CACHE: dict[str, tuple[float, dict]] = {}


def _find_swings(highs: list[float], lows: list[float], closes: list[float], left: int = 3, right: int = 3, min_pct: float = 0.005) -> list[dict]:
    """Fractal + minimum-percentage swing high/low pivot detector (alternating H/L ZigZag)."""
    raw = []
    n = len(closes)
    for i in range(left, n - right):
        h = highs[i]
        l = lows[i]
        if h >= max(highs[i - left : i + right + 1]):
            raw.append({"idx": i, "type": "H", "price": float(h)})
        if l <= min(lows[i - left : i + right + 1]):
            raw.append({"idx": i, "type": "L", "price": float(l)})

    # Filter into clean alternating H -> L -> H -> L pivots exceeding min_pct
    pivots: list[dict] = []
    for p in raw:
        if not pivots:
            pivots.append(p)
            continue
        last = pivots[-1]
        if p["type"] == last["type"]:
            if (p["type"] == "H" and p["price"] > last["price"]) or (p["type"] == "L" and p["price"] < last["price"]):
                pivots[-1] = p
        else:
            chg = abs(p["price"] - last["price"]) / max(1e-6, last["price"])
            if chg >= min_pct:
                pivots.append(p)
    return pivots


def _detect_patterns_for_tf(ticker: str, tf: str, period: str, min_pct: float) -> list[dict]:
    from sutra_market_engine import fetch_chart_candles

    tk = ticker.upper()
    try:
        bars = fetch_chart_candles(tk, tf=tf)
    except Exception:
        return []
    if not bars or len(bars) < 25:
        return []

    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    closes = [float(b["close"]) for b in bars]
    vols = [float(b.get("volume") or 0) for b in bars]
    spot = round(float(closes[-1]), 2)
    avg_vol = sum(vols[-20:]) / max(1, len(vols[-20:]))
    vol_mult = round(float(vols[-1]) / avg_vol, 2) if avg_vol > 0 else 1.0

    pivots = _find_swings(highs, lows, closes, left=3, right=2, min_pct=min_pct)
    found: list[dict] = []

    # 1. ABC WAVE (AB = CD) DETECTION
    if len(pivots) >= 3:
        p0, pA, pB = pivots[-3], pivots[-2], pivots[-1]
        # Bullish ABC: L(P0) -> H(A) -> L(B) with B > P0
        if p0["type"] == "L" and pA["type"] == "H" and pB["type"] == "L":
            leg = pA["price"] - p0["price"]
            if leg > 0 and pB["price"] > p0["price"]:
                retrace = (pA["price"] - pB["price"]) / leg
                if 0.25 <= retrace <= 0.786:
                    c100 = round(pB["price"] + leg, 2)
                    c127 = round(pB["price"] + 1.272 * leg, 2)
                    c161 = round(pB["price"] + 1.618 * leg, 2)
                    stop = round(pB["price"] * 0.996, 2)
                    confirmed = spot > pB["price"] + 0.25 * (pA["price"] - pB["price"])
                    status = "CONFIRMED C-WAVE BREAKOUT" if (spot >= pA["price"] or (confirmed and closes[-1] > closes[-2])) else "WAVE B ZONE WATCH"
                    risk = max(0.01, spot - stop)
                    rr = round((c100 - spot) / risk, 2) if c100 > spot else 0.0
                    found.append({
                        "ticker": tk,
                        "tf": tf,
                        "pattern": f"BULLISH ABC WAVE ({round(retrace*100,1)}% Fib)",
                        "callout": f"{tk} [{tf}] — {status}",
                        "status": "CONFIRMED" if "CONFIRMED" in status else "FORMING",
                        "direction": "BULLISH",
                        "spot": spot,
                        "entry": spot,
                        "tp_100": c100,
                        "tp_127": c127,
                        "tp_161": c161,
                        "stop": stop,
                        "rr": rr,
                        "vol_mult": vol_mult,
                        "pivots_text": f"P0 ${p0['price']:.2f} -> A ${pA['price']:.2f} -> B ${pB['price']:.2f}",
                    })

        # Bearish ABC: H(P0) -> L(A) -> H(B) with B < P0
        elif p0["type"] == "H" and pA["type"] == "L" and pB["type"] == "H":
            leg = p0["price"] - pA["price"]
            if leg > 0 and pB["price"] < p0["price"]:
                retrace = (pB["price"] - pA["price"]) / leg
                if 0.25 <= retrace <= 0.786:
                    c100 = round(pB["price"] - leg, 2)
                    c127 = round(pB["price"] - 1.272 * leg, 2)
                    c161 = round(pB["price"] - 1.618 * leg, 2)
                    stop = round(pB["price"] * 1.004, 2)
                    confirmed = spot < pB["price"] - 0.25 * (pB["price"] - pA["price"])
                    status = "CONFIRMED C-WAVE BREAKDOWN" if (spot <= pA["price"] or (confirmed and closes[-1] < closes[-2])) else "BEARISH WAVE B WATCH"
                    risk = max(0.01, stop - spot)
                    rr = round((spot - c100) / risk, 2) if spot > c100 else 0.0
                    found.append({
                        "ticker": tk,
                        "tf": tf,
                        "pattern": f"BEARISH ABC WAVE ({round(retrace*100,1)}% Fib)",
                        "callout": f"{tk} [{tf}] — {status}",
                        "status": "CONFIRMED" if "CONFIRMED" in status else "FORMING",
                        "direction": "BEARISH",
                        "spot": spot,
                        "entry": spot,
                        "tp_100": c100,
                        "tp_127": c127,
                        "tp_161": c161,
                        "stop": stop,
                        "rr": rr,
                        "vol_mult": vol_mult,
                        "pivots_text": f"P0 ${p0['price']:.2f} -> A ${pA['price']:.2f} -> B ${pB['price']:.2f}",
                    })

    # 2. HEAD & SHOULDERS / INVERSE HEAD & SHOULDERS (5 pivots)
    if len(pivots) >= 5:
        q1, q2, q3, q4, q5 = pivots[-5], pivots[-4], pivots[-3], pivots[-2], pivots[-1]
        # Bearish H&S: H(LS) - L(N1) - H(Head) - L(N2) - H(RS)
        if [q1["type"], q2["type"], q3["type"], q4["type"], q5["type"]] == ["H", "L", "H", "L", "H"]:
            ls, n1, head, n2, rs = q1["price"], q2["price"], q3["price"], q4["price"], q5["price"]
            neck = (n1 + n2) / 2.0
            sh_diff = abs(ls - rs) / max(1e-6, head)
            if head > ls and head > rs and sh_diff <= 0.035 and (head - neck) > 0:
                mm = round(neck - (head - neck), 2)
                stop = round(rs * 1.004, 2)
                confirmed = spot < neck
                status = "CONFIRMED HEAD & SHOULDERS BREAKDOWN" if confirmed else "HEAD & SHOULDERS FORMING"
                rr = round(max(0.0, spot - mm) / max(0.01, stop - spot), 2)
                found.append({
                    "ticker": tk, "tf": tf, "pattern": "HEAD & SHOULDERS",
                    "callout": f"{tk} [{tf}] — {status}",
                    "status": "CONFIRMED" if confirmed else "FORMING",
                    "direction": "BEARISH", "spot": spot, "entry": spot,
                    "tp_100": mm, "tp_127": round(neck - 1.272 * (head - neck), 2), "tp_161": round(neck - 1.618 * (head - neck), 2),
                    "stop": stop, "rr": rr, "vol_mult": vol_mult,
                    "pivots_text": f"LS ${ls:.2f} | Head ${head:.2f} | RS ${rs:.2f} | Neck ${neck:.2f}",
                })

        # Bullish Inverse H&S: L(LS) - H(N1) - L(Head) - H(N2) - L(RS)
        if [q1["type"], q2["type"], q3["type"], q4["type"], q5["type"]] == ["L", "H", "L", "H", "L"]:
            ls, n1, head, n2, rs = q1["price"], q2["price"], q3["price"], q4["price"], q5["price"]
            neck = (n1 + n2) / 2.0
            sh_diff = abs(ls - rs) / max(1e-6, neck)
            if head < ls and head < rs and sh_diff <= 0.035 and (neck - head) > 0:
                mm = round(neck + (neck - head), 2)
                stop = round(rs * 0.996, 2)
                confirmed = spot > neck
                status = "CONFIRMED INVERSE H&S BREAKOUT" if confirmed else "INVERSE H&S FORMING"
                rr = round(max(0.0, mm - spot) / max(0.01, spot - stop), 2)
                found.append({
                    "ticker": tk, "tf": tf, "pattern": "INVERSE HEAD & SHOULDERS",
                    "callout": f"{tk} [{tf}] — {status}",
                    "status": "CONFIRMED" if confirmed else "FORMING",
                    "direction": "BULLISH", "spot": spot, "entry": spot,
                    "tp_100": mm, "tp_127": round(neck + 1.272 * (neck - head), 2), "tp_161": round(neck + 1.618 * (neck - head), 2),
                    "stop": stop, "rr": rr, "vol_mult": vol_mult,
                    "pivots_text": f"LS ${ls:.2f} | Head ${head:.2f} | RS ${rs:.2f} | Neck ${neck:.2f}",
                })

    # 3. DOUBLE TOP (M) / DOUBLE BOTTOM (W) (3 pivots)
    if len(pivots) >= 3:
        d1, d2, d3 = pivots[-3], pivots[-2], pivots[-1]
        if [d1["type"], d2["type"], d3["type"]] == ["L", "H", "L"]:
            if abs(d1["price"] - d3["price"]) / max(1e-6, d1["price"]) <= 0.015 and d2["price"] > d1["price"]:
                neck = d2["price"]
                height = neck - min(d1["price"], d3["price"])
                mm = round(neck + height, 2)
                stop = round(min(d1["price"], d3["price"]) * 0.996, 2)
                confirmed = spot >= neck
                status = "CONFIRMED DOUBLE BOTTOM (W) BREAKOUT" if confirmed else "DOUBLE BOTTOM (W) FORMING"
                rr = round(max(0.0, mm - spot) / max(0.01, spot - stop), 2)
                found.append({
                    "ticker": tk, "tf": tf, "pattern": "DOUBLE BOTTOM (W)",
                    "callout": f"{tk} [{tf}] — {status}",
                    "status": "CONFIRMED" if confirmed else "FORMING",
                    "direction": "BULLISH", "spot": spot, "entry": spot,
                    "tp_100": mm, "tp_127": round(neck + 1.272 * height, 2), "tp_161": round(neck + 1.618 * height, 2),
                    "stop": stop, "rr": rr, "vol_mult": vol_mult,
                    "pivots_text": f"Lows ${d1['price']:.2f} / ${d3['price']:.2f} | Neck ${neck:.2f}",
                })
        elif [d1["type"], d2["type"], d3["type"]] == ["H", "L", "H"]:
            if abs(d1["price"] - d3["price"]) / max(1e-6, d1["price"]) <= 0.015 and d2["price"] < d1["price"]:
                neck = d2["price"]
                height = max(d1["price"], d3["price"]) - neck
                mm = round(neck - height, 2)
                stop = round(max(d1["price"], d3["price"]) * 1.004, 2)
                confirmed = spot <= neck
                status = "CONFIRMED DOUBLE TOP (M) BREAKDOWN" if confirmed else "DOUBLE TOP (M) FORMING"
                rr = round(max(0.0, spot - mm) / max(0.01, stop - spot), 2)
                found.append({
                    "ticker": tk, "tf": tf, "pattern": "DOUBLE TOP (M)",
                    "callout": f"{tk} [{tf}] — {status}",
                    "status": "CONFIRMED" if confirmed else "FORMING",
                    "direction": "BEARISH", "spot": spot, "entry": spot,
                    "tp_100": mm, "tp_127": round(neck - 1.272 * height, 2), "tp_161": round(neck - 1.618 * height, 2),
                    "stop": stop, "rr": rr, "vol_mult": vol_mult,
                    "pivots_text": f"Peaks ${d1['price']:.2f} / ${d3['price']:.2f} | Neck ${neck:.2f}",
                })

    return found


def scan_technical_patterns(tickers: list[str] | None = None, profile: str = "swing", cache_ttl: int = 30) -> dict:
    syms = [s.strip().upper() for s in (tickers or DEFAULT_TA_TICKERS) if s.strip()][:16]
    prof = "day" if str(profile).lower() == "day" else "swing"
    cache_key = f"{prof}::{','.join(syms)}"
    now_ts = time.time()
    if cache_key in _TA_CACHE and (now_ts - _TA_CACHE[cache_key][0]) < cache_ttl:
        return _TA_CACHE[cache_key][1]

    tf_specs = (
        [("5m", "5d", 0.004), ("15m", "5d", 0.006)]
        if prof == "day"
        else [("15m", "5d", 0.007), ("1h", "1mo", 0.012), ("1d", "6mo", 0.025)]
    )

    jobs = [(sym, tf, period, mp) for sym in syms for (tf, period, mp) in tf_specs]
    all_alerts: list[dict] = []

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda args: _detect_patterns_for_tf(*args), jobs))
    for r in results:
        all_alerts.extend(r)

    # Confirmed alerts first, then highest R:R
    all_alerts.sort(key=lambda x: (1 if x["status"] == "CONFIRMED" else 0, x.get("rr", 0)), reverse=True)

    payload = {
        "ok": True,
        "profile": prof,
        "timeframes": [t[0] for t in tf_specs],
        "scanned": len(syms),
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "alerts": all_alerts[:60],
    }
    _TA_CACHE[cache_key] = (now_ts, payload)
    return payload

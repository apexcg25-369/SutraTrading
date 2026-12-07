"""
SutraFlow Dealer Gamma Exposure (GEX) & Key Levels Engine
Computes Call Wall (Resistance), Put Wall (Support), Zero-Gamma Flip,
and Net GEX Regime (Long Gamma = Pinning vs. Short Gamma = Volatility Expansion).
"""

import math
from datetime import datetime


def _bs_gamma(S: float, K: float, T: float, r: float, sigma: float) -> float:
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    sqrt_t = math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * sqrt_t)
    nd1 = math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    return nd1 / (S * sigma * sqrt_t)


def compute_gex_profile(ticker: str, max_exps: int = 2) -> dict:
    from datetime import timezone
    from sutra_market_engine import _yahoo_options_raw

    tk_sym = ticker.upper()
    try:
        res0 = _yahoo_options_raw(tk_sym)
    except Exception as e:
        return {"ok": False, "ticker": tk_sym, "error": str(e)}

    exp_dates = (res0.get("expirationDates") or [])[:max_exps]
    if not exp_dates:
        return {"ok": False, "ticker": tk_sym, "error": "No options"}

    quote = res0.get("quote") or {}
    spot = float(quote.get("regularMarketPrice") or quote.get("regularMarketPreviousClose") or 0)
    if spot <= 0:
        return {"ok": False, "ticker": tk_sym, "error": "No spot price"}

    today = datetime.now(timezone.utc).date()
    strike_net_gex: dict[float, float] = {}
    strike_call_gex: dict[float, float] = {}
    strike_put_gex: dict[float, float] = {}
    exps = []

    for idx, exp_ts in enumerate(exp_dates):
        exp_date = datetime.fromtimestamp(exp_ts, tz=timezone.utc).date()
        exp_str = exp_date.strftime("%Y-%m-%d")
        exps.append(exp_str)
        dte = max(1, (exp_date - today).days)
        T = dte / 365.0
        try:
            r_exp = res0 if idx == 0 else _yahoo_options_raw(tk_sym, date_ts=exp_ts)
            opts = (r_exp.get("options") or [{}])[0]
        except Exception:
            continue

        for row in opts.get("calls") or []:
            K = float(row.get("strike") or 0)
            oi = float(row.get("openInterest") or 0)
            iv = float(row.get("impliedVolatility") or 0)
            if oi <= 0 or iv <= 0:
                continue
            g = _bs_gamma(spot, K, T, 0.045, iv)
            gex_val = (g * oi * 100.0 * spot * spot * 0.01) / 1e6
            strike_call_gex[K] = strike_call_gex.get(K, 0.0) + gex_val
            strike_net_gex[K] = strike_net_gex.get(K, 0.0) + gex_val

        for row in opts.get("puts") or []:
            K = float(row.get("strike") or 0)
            oi = float(row.get("openInterest") or 0)
            iv = float(row.get("impliedVolatility") or 0)
            if oi <= 0 or iv <= 0:
                continue
            g = _bs_gamma(spot, K, T, 0.045, iv)
            gex_val = -(g * oi * 100.0 * spot * spot * 0.01) / 1e6
            strike_put_gex[K] = strike_put_gex.get(K, 0.0) + abs(gex_val)
            strike_net_gex[K] = strike_net_gex.get(K, 0.0) + gex_val

    if not strike_net_gex:
        return {"ok": False, "ticker": ticker.upper(), "error": "Insufficient OI/IV"}

    # Directional Walls: Call Wall strictly >= spot (resistance ceiling), Put Wall strictly <= spot (support floor)
    calls_above = {k: v for k, v in strike_call_gex.items() if k >= spot} or strike_call_gex
    puts_below = {k: v for k, v in strike_put_gex.items() if k <= spot} or strike_put_gex
    call_wall = max(calls_above.items(), key=lambda kv: kv[1])[0] if calls_above else None
    put_wall = max(puts_below.items(), key=lambda kv: kv[1])[0] if puts_below else None
    gamma_magnet = max(strike_net_gex.items(), key=lambda kv: abs(kv[1]))[0] if strike_net_gex else None
    net_gex_m = round(sum(strike_net_gex.values()), 2)

    # Zero-Gamma Flip: strike near spot where cumulative/local net GEX crosses 0
    sorted_strikes = sorted(strike_net_gex.keys())
    zero_flip = None
    best_dist = float("inf")
    for i in range(1, len(sorted_strikes)):
        k1, k2 = sorted_strikes[i - 1], sorted_strikes[i]
        v1, v2 = strike_net_gex[k1], strike_net_gex[k2]
        if (v1 < 0 <= v2) or (v1 > 0 >= v2):
            mid = round((k1 + k2) / 2.0, 2)
            if abs(mid - spot) < best_dist:
                best_dist = abs(mid - spot)
                zero_flip = mid

    regime = "LONG GAMMA (Pinning / Mean-Reverting)" if net_gex_m >= 0 else "SHORT GAMMA (High Vol / Trend Expansion)"
    return {
        "ok": True,
        "ticker": ticker.upper(),
        "spot": round(spot, 2),
        "expirations": list(exps),
        "call_wall": call_wall,
        "put_wall": put_wall,
        "gamma_magnet": gamma_magnet,
        "zero_gamma_flip": zero_flip,
        "net_gex_m": net_gex_m,
        "regime": regime,
    }

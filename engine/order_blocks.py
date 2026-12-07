"""
SutraFlow Order-Block & Inflow vs. AI Analysis Engine
Zero-Bottleneck Design:
  - 1 single Alpaca IEX 5m bar call per ticker (20s TTL cache)
  - Pure-math deterministic Bullish & Bearish Order Block detection (<3ms)
  - Intraday Buy vs. Sell Inflow $ Delta & Absorption scoring
  - Optional 2s Groq (openai/gpt-oss-120b) 2-sentence Institutional Verdict with instant deterministic fallback
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone

_OB_CACHE: dict[str, tuple[float, dict]] = {}


def _fetch_5m_bars(tk: str) -> list[dict]:
    key = os.environ.get("ALPACA_API_KEY", "").strip()
    sec = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    if not key or not sec:
        return []
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=5)
    url = (
        f"https://data.alpaca.markets/v2/stocks/{tk}/bars"
        f"?timeframe=5Min&start={start.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        f"&end={end.strftime('%Y-%m-%dT%H:%M:%SZ')}&limit=200&feed=iex&adjustment=raw"
    )
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8")).get("bars") or []


def _groq_verdict(tk: str, spot: float, buy_pct: float, net_m: float, bull_ob: dict | None, bear_ob: dict | None) -> str:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    b_txt = f"${bull_ob['low']:.2f}-${bull_ob['high']:.2f} ({bull_ob['vol_mult']}x vol)" if bull_ob else "None"
    s_txt = f"${bear_ob['low']:.2f}-${bear_ob['high']:.2f} ({bear_ob['vol_mult']}x vol)" if bear_ob else "None"
    fallback = (
        f"{tk} @ ${spot:.2f} | Flow: {buy_pct:.1f}% Buy (Net {'+' if net_m >= 0 else ''}${net_m:.2f}M). "
        f"Demand OB: {b_txt} | Supply OB: {s_txt}."
    )
    if not api_key:
        return fallback

    prompt = (
        f"Ticker {tk} Spot ${spot:.2f}. Intraday Buy Tilt {buy_pct:.1f}%, Net Inflow {'+' if net_m >= 0 else ''}${net_m:.2f}M. "
        f"Nearest Bullish Order Block (Demand): {b_txt}. Nearest Bearish Order Block (Supply): {s_txt}. "
        "Give a sharp 2-sentence institutional tape-reading verdict on whether inflow is absorbing demand or distributing into supply, with exact key trigger/invalidation prices."
    )
    body = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": "You are an institutional order-flow & order-block desk analyst. Be direct, numeric, and under 45 words."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 120,
    }
    try:
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": "SutraFlow/2.6"},
        )
        with urllib.request.urlopen(req, timeout=3.5) as r:
            txt = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
        return txt or fallback
    except Exception:
        return fallback


def analyze_order_blocks_and_inflow(ticker: str, use_ai: bool = True) -> dict:
    tk = ticker.upper().split(":")[-1]
    now = time.time()
    cache_key = f"{tk}_{int(use_ai)}"
    if cache_key in _OB_CACHE and (now - _OB_CACHE[cache_key][0]) < 20.0:
        return _OB_CACHE[cache_key][1]

    try:
        bars = _fetch_5m_bars(tk)
    except Exception as e:
        return {"ok": False, "ticker": tk, "error": str(e)}

    if len(bars) < 25:
        return {"ok": False, "ticker": tk, "error": "Insufficient 5m bars for Order Block scan"}

    spot = float(bars[-1]["c"])
    vols = [float(b.get("v") or 0) for b in bars]
    avg_vol = sum(vols) / max(1, len(vols))

    # Intraday net inflow on most recent 40 bars
    recent = bars[-40:]
    buy_d = sell_d = 0.0
    for b in recent:
        o, c, v = float(b["o"]), float(b["c"]), float(b.get("v") or 0)
        if c >= o:
            buy_d += v * c
        else:
            sell_d += v * c
    tot_d = buy_d + sell_d
    buy_pct = round((buy_d / tot_d) * 100.0, 1) if tot_d > 0 else 50.0
    net_m = round((buy_d - sell_d) / 1_000_000.0, 2)

    bull_obs: list[dict] = []
    bear_obs: list[dict] = []

    for i in range(1, len(bars) - 1):
        prev_b = bars[i - 1]
        imp_b = bars[i]
        imp_v = float(imp_b.get("v") or 0)
        mult = round(imp_v / avg_vol, 2) if avg_vol > 0 else 1.0
        if mult < 1.8:
            continue

        po, pc, ph, pl = float(prev_b["o"]), float(prev_b["c"]), float(prev_b["h"]), float(prev_b["l"])
        io, ic = float(imp_b["o"]), float(imp_b["c"])
        body_pct = abs(ic - io) / max(0.01, io) * 100.0
        if body_pct < 0.15:
            continue

        t_lbl = str(prev_b.get("t", ""))[11:16]
        # Bullish Order Block: last red candle before strong green volume impulse
        if pc < po and ic > io and ic > ph:
            status = "ACTIVE SUPPORT" if spot >= pl else "MITIGATED"
            bull_obs.append({
                "type": "BULLISH_OB",
                "low": round(pl, 2),
                "high": round(ph, 2),
                "mid": round((ph + pl) / 2.0, 2),
                "vol_mult": mult,
                "time": t_lbl,
                "status": status,
                "dist_pct": round(((spot - ph) / spot) * 100.0, 2),
            })
        # Bearish Order Block: last green candle before strong red volume impulse
        elif pc > po and ic < io and ic < pl:
            status = "ACTIVE SUPPLY" if spot <= ph else "MITIGATED"
            bear_obs.append({
                "type": "BEARISH_OB",
                "low": round(pl, 2),
                "high": round(ph, 2),
                "mid": round((ph + pl) / 2.0, 2),
                "vol_mult": mult,
                "time": t_lbl,
                "status": status,
                "dist_pct": round(((pl - spot) / spot) * 100.0, 2),
            })

    # Prioritize active unmitigated blocks closest to spot, then highest impulse volume
    active_bull = [x for x in bull_obs if x["status"] == "ACTIVE SUPPORT"] or bull_obs
    active_bear = [x for x in bear_obs if x["status"] == "ACTIVE SUPPLY"] or bear_obs
    active_bull.sort(key=lambda x: (abs(x["dist_pct"]), -x["vol_mult"]))
    active_bear.sort(key=lambda x: (abs(x["dist_pct"]), -x["vol_mult"]))

    top_bull = active_bull[0] if active_bull else None
    top_bear = active_bear[0] if active_bear else None

    verdict = _groq_verdict(tk, spot, buy_pct, net_m, top_bull, top_bear) if use_ai else (
        f"{tk} @ ${spot:.2f} | {buy_pct:.1f}% Buy Tilt (Net {'+' if net_m >= 0 else ''}${net_m:.2f}M)"
    )

    out = {
        "ok": True,
        "ticker": tk,
        "spot": round(spot, 2),
        "buy_pct": buy_pct,
        "sell_pct": round(100.0 - buy_pct, 1),
        "net_inflow_m": net_m,
        "top_bull_ob": top_bull,
        "top_bear_ob": top_bear,
        "bull_obs": active_bull[:3],
        "bear_obs": active_bear[:3],
        "verdict": verdict,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
    }
    _OB_CACHE[cache_key] = (now, out)
    return out

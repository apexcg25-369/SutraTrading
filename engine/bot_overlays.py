"""
SutraFlow Bot Fleet Risk Overlays (Modular Companion to bot_fleet.py)
  - Overlay A: ai_gatekeeper_check() -> <2s Groq (openai/gpt-oss-120b) pre-trade veto
               (checks deterministic Earnings Guard + GEX Call/Put Wall conflict)
  - Overlay B: run_auto_breakeven()  -> Auto-locks unified OCO SL to breakeven at +X% gain
"""

from __future__ import annotations

import json
import os
import urllib.request

from broker_bridge import get_alpaca_orders, route_attach_oco
from news_and_catalysts import fetch_news_and_earnings


def ai_gatekeeper_check(alert: dict, gex: dict | None = None) -> tuple[bool, str]:
    """Fast <2s pre-trade veto checking Earnings proximity + Dealer GEX wall conflict."""
    sym = alert["ticker"]
    # 1. Deterministic Earnings Guard (60s cached, zero API lag)
    try:
        nc = fetch_news_and_earnings(sym)
        days = nc.get("earnings", {}).get("days_until")
        if days is not None and 0 <= int(days) <= 2:
            return False, f"VETO: {sym} earnings in {days}d (event risk)"
    except Exception:
        pass

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return True, "AI Gatekeeper: Earnings clear (no GROQ_API_KEY)"

    gex = gex or {}
    br_txt = ""
    try:
        from sector_breadth import get_sector_breadth
        br = get_sector_breadth()
        if br.get("ok"):
            br_txt = f" | Macro Breadth: {br['regime']} ({br['green_count']}/11 green, SPY {br['spy_pct']:+.2f}%, SMH {br['smh_pct']:+.2f}%)"
    except Exception:
        pass
    prompt = (
        f"Trade proposal: {alert['side']} {sym} @ ${alert['spot']} | TP ${alert['tp_100']} | SL ${alert['stop']} | "
        f"R:R {alert['rr']} | Setup: {alert['callout']} | "
        f"GEX Call Wall: ${gex.get('call_wall')} | Put Wall: ${gex.get('put_wall')} | Regime: {gex.get('regime')}{br_txt}. "
        'Reply ONLY JSON: {"decision":"APPROVE" or "VETO", "reason":"<12 words max with exact $ level>"}'
    )
    body = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a strict institutional risk gatekeeper. Veto only clear structural conflicts "
                    "(buying directly into a Call Wall or shorting directly into a Put Wall). Output compact JSON only."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 120,
    }
    try:
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": "SutraFlow/2.6"},
        )
        with urllib.request.urlopen(req, timeout=4) as r:
            txt = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
        s, e = txt.find("{"), txt.rfind("}")
        parsed = json.loads(txt[s : e + 1]) if s >= 0 and e > s else {}
        dec = str(parsed.get("decision", "APPROVE")).upper()
        reason = str(parsed.get("reason", "Cleared"))[:90]
        return (dec != "VETO"), f"AI {dec}: {reason}"
    except Exception:
        return True, "AI Gatekeeper: Timeout fallback (approved)"


def run_auto_breakeven(positions: list[dict], cfg: dict, moved_set: set[str], log_fn) -> None:
    """Move unified OCO Stop Loss to breakeven once an open position hits +breakeven_trigger_pct."""
    if not cfg.get("auto_breakeven") or not positions:
        return
    trig = max(0.5, float(cfg.get("breakeven_trigger_pct", 1.5)))
    active_syms = {p.get("symbol", "") for p in positions}
    moved_set.intersection_update(active_syms)

    ords_r = get_alpaca_orders(limit=50, status="open")
    open_orders = ords_r.get("orders", []) if ords_r.get("ok") else []

    for p in positions:
        sym = p.get("symbol", "")
        if not sym or sym in moved_set:
            continue
        plpc = float(p.get("unrealized_plpc", 0) or 0) * 100.0
        if plpc < trig:
            continue
        entry = float(p.get("avg_entry_price", 0) or 0)
        qty = abs(float(p.get("qty", 0) or 0))
        is_long = str(p.get("side", "long")).lower() == "long"
        if entry <= 0 or qty <= 0:
            continue

        existing_tp = None
        for o in open_orders:
            if o.get("symbol") != sym:
                continue
            for lg in (o.get("legs") or [o]):
                if lg.get("limit_price"):
                    existing_tp = float(lg["limit_price"])
                    break
        tp_px = existing_tp or round(entry * (1.04 if is_long else 0.96), 2)
        be_sl = round(entry * (1.0005 if is_long else 0.9995), 2)
        exit_side = "sell" if is_long else "buy"
        res = route_attach_oco(cfg["broker"], sym, qty, exit_side, tp_px, be_sl)
        if res.get("ok"):
            moved_set.add(sym)
            log_fn(f"AUTO-BREAKEVEN {sym}: +{plpc:.2f}% reached -> SL locked @ ${be_sl:.2f} (TP ${tp_px:.2f})")
        else:
            log_fn(f"AUTO-BREAKEVEN FAILED {sym}: {res.get('error', 'unknown')}")


def _ema_series(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    if len(vals) < n:
        return out
    k = 2.0 / (n + 1)
    e = sum(vals[:n]) / n
    out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1 - k)
        out[i] = e
    return out


def compute_intraday_trend_state(bars_5m: list[dict], bars_15m: list[dict] | None = None) -> dict:
    """Compute intraday VWAP, 20-EMA, session high/low, and 15m 14/30 EMA crossover state."""
    if not bars_5m:
        return {"ok": False}
    # Current session bars (last ~45 bars of 5m or same UTC day as latest bar)
    latest_ts = int(bars_5m[-1].get("time", 0))
    day_bars = [b for b in bars_5m[-78:] if latest_ts - int(b.get("time", 0)) <= 28800] or bars_5m[-40:]
    pv = 0.0
    vv = 0.0
    for b in day_bars:
        typ = (float(b["high"]) + float(b["low"]) + float(b["close"])) / 3.0
        v = float(b.get("volume") or 0)
        pv += typ * v
        vv += v
    spot = float(day_bars[-1]["close"])
    vwap = (pv / vv) if vv > 0 else spot
    closes_5m = [float(b["close"]) for b in bars_5m[-60:]]
    ema20_s = _ema_series(closes_5m, 20)
    ema20 = ema20_s[-1] if ema20_s and ema20_s[-1] is not None else spot
    s_hi = max(float(b["high"]) for b in day_bars)
    s_lo = min(float(b["low"]) for b in day_bars)

    cross_up = False
    cross_dn = False
    if bars_15m and len(bars_15m) >= 32:
        c15 = [float(b["close"]) for b in bars_15m[-60:]]
        e14 = _ema_series(c15, 14)
        e30 = _ema_series(c15, 30)
        if e14[-2] is not None and e30[-2] is not None and e14[-1] is not None and e30[-1] is not None:
            cross_up = e14[-2] <= e30[-2] and e14[-1] > e30[-1]
            cross_dn = e14[-2] >= e30[-2] and e14[-1] < e30[-1]

    return {
        "ok": True,
        "spot": spot,
        "vwap": round(vwap, 2),
        "ema20": round(ema20, 2),
        "above_vwap": spot >= vwap,
        "above_ema20": spot >= ema20,
        "session_high": s_hi,
        "session_low": s_lo,
        "ema14_cross_up": cross_up,
        "ema14_cross_dn": cross_dn,
    }


def check_correlation_block(sym: str, side: str, open_positions: list[dict]) -> str | None:
    """Prevent holding both SPY and QQQ in the exact same direction simultaneously."""
    tk = sym.upper()
    if tk not in ("SPY", "QQQ"):
        return None
    peer = "QQQ" if tk == "SPY" else "SPY"
    want_dir = "long" if side.upper() == "BUY" else "short"
    for p in open_positions:
        if str(p.get("symbol", "")).upper() == peer and str(p.get("side", "")).lower() == want_dir:
            return f"Correlation Guard: already holding {peer} {want_dir.upper()}"
    return None

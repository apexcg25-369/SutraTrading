"""
SutraFlow Multi-Strategy Bot Fleet Engine (v2.6)
Zero-Bottleneck Architecture:
  - ONE single background daemon thread (`SutraBotFleet`) with shared TTL caches
    (GEX 180s, Flow/Tilt 45s, TA Patterns 30s) so 4 bots + 2 overlays never spam APIs.
  - GET /api/bots is a <1ms lock-protected memory snapshot.
Bots (each independently toggleable: PAUSED | SEEK_APPROVAL | FULL_AUTO):
  1. wave_breakout   : Confirmed ABC Waves (AB=CD), H&S, Double Top/Bottom (>= Min R:R)
  2. gex_wall_bounce : Dealer Put Wall support bounce / Call Wall rejection + Flow Tilt confirm
  3. flow_tilt_spike : Institutional >=2.2x Volume Spike + >=66% Buy/Sell Order-Flow Tilt
  4. dip_hunter_scale: Session pullback + bounce off intraday low (supports Unified Scale-In)
Overlays:
  - ai_gatekeeper    : Groq (openai/gpt-oss-120b) 2s pre-trade veto (earnings + GEX wall check)
  - auto_breakeven   : Auto-moves unified OCO Stop Loss to breakeven once position hits +X%
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from alert_dispatcher import send_ntfy_push
from bot_overlays import (
    ai_gatekeeper_check,
    check_correlation_block,
    compute_intraday_trend_state,
    run_auto_breakeven,
)
from sector_breadth import check_macro_breadth_block
from broker_bridge import get_alpaca_account, get_alpaca_positions, route_order
from gex_engine import compute_gex_profile
from sutra_market_engine import fetch_chart_candles, fetch_intraday_tilt_and_whales, fetch_live_tickers
from technical_scanner import scan_technical_patterns

DEFAULT_FLEET_TICKERS = ["NVDA", "QQQ", "SPY", "TSLA", "AMD", "AVGO", "SITM", "AAPL"]

_LOCK = threading.Lock()
_SEQ = 0
_WORKER_STARTED = False
_RISK_CHECK_FN = None

# Shared TTL caches to guarantee zero duplicate API bottlenecks across all 4 bots
_GEX_CACHE: dict[str, tuple[float, dict]] = {}
_TILT_CACHE: dict[str, tuple[float, dict]] = {}
_SEEN_SIG: dict[str, float] = {}
_BE_MOVED: set[str] = set()  # symbols already moved to breakeven in current hold

_PENDING: list[dict] = []
_LOG: list[str] = []

_GLOBAL_CFG: dict = {
    "broker": "ALPACA_PAPER",
    "profile": "day",
    "min_rr": 1.3,
    "risk_pct": 1.0,
    "max_positions": 4,
    "tickers": list(DEFAULT_FLEET_TICKERS),
    "ntfy_topic": "",
    "ai_gatekeeper": False,
    "auto_breakeven": True,
    "breakeven_trigger_pct": 1.5,
}

_BOTS: dict[str, dict] = {
    "wave_breakout": {"id": "wave_breakout", "name": "Wave & Pattern Breakout", "desc": "Confirmed ABC Waves (AB=CD), H&S & Double Top/Bottom", "mode": "PAUSED", "signals": 0, "executed": 0, "last_signal": ""},
    "gex_wall_bounce": {"id": "gex_wall_bounce", "name": "GEX Wall Bounce", "desc": "0.6% Put/Call Wall + >=60% Tilt + VWAP Trend Gate", "mode": "PAUSED", "signals": 0, "executed": 0, "last_signal": ""},
    "flow_tilt_spike": {"id": "flow_tilt_spike", "name": "Flow Tilt + Whale Spike", "desc": ">=2.2x Whale Volume + >=64% Tilt aligned with VWAP", "mode": "PAUSED", "signals": 0, "executed": 0, "last_signal": ""},
    "dip_hunter_scale": {"id": "dip_hunter_scale", "name": "Dip-Hunter & Scale-In", "desc": "Session pullback + VWAP/EMA20 reclaim (Unified OCO)", "mode": "PAUSED", "signals": 0, "executed": 0, "last_signal": ""},
    "ema_14_30_vwap": {"id": "ema_14_30_vwap", "name": "15m EMA 14/30 + VWAP", "desc": "15m 14/30 EMA Trend Cross gated by VWAP (1.5% SL / 3% TP)", "mode": "PAUSED", "signals": 0, "executed": 0, "last_signal": ""},
}


def set_fleet_risk_check_fn(fn):
    global _RISK_CHECK_FN
    _RISK_CHECK_FN = fn


def _add_log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    _LOG.insert(0, f"[{ts}] {msg}")
    if len(_LOG) > 40:
        del _LOG[40:]


def _calc_qty(spot: float, stop: float, risk_pct: float, equity: float, max_notional_pct: float = 20.0) -> int:
    """Size by % Equity Risk AND hard-cap single-position notional at <=20% Equity (zero margin blowouts)."""
    risk_dollars = max(50.0, equity * (max(0.25, min(5.0, risk_pct)) / 100.0))
    risk_per_sh = max(0.05, abs(spot - stop))
    qty_by_risk = int(risk_dollars // risk_per_sh)
    max_notional = max(500.0, equity * (max_notional_pct / 100.0))
    qty_by_cap = int(max_notional // max(1.0, spot))
    return max(1, min(500, qty_by_risk, qty_by_cap))


def _get_cached_tilt(sym: str) -> dict:
    now = time.time()
    if sym in _TILT_CACHE and (now - _TILT_CACHE[sym][0]) < 45.0:
        return _TILT_CACHE[sym][1]
    try:
        res = fetch_intraday_tilt_and_whales(sym)
        if res.get("ok"):
            _TILT_CACHE[sym] = (now, res)
            return res
    except Exception:
        pass
    return {}


def _get_cached_gex(sym: str) -> dict:
    now = time.time()
    if sym in _GEX_CACHE and (now - _GEX_CACHE[sym][0]) < 180.0:
        return _GEX_CACHE[sym][1]
    try:
        res = compute_gex_profile(sym)
        if res.get("ok"):
            _GEX_CACHE[sym] = (now, res)
            return res
    except Exception:
        pass
    return {}


def _ai_gatekeeper_check(alert: dict) -> tuple[bool, str]:
    return ai_gatekeeper_check(alert, _get_cached_gex(alert["ticker"]))


def _run_auto_breakeven(positions: list[dict], cfg: dict):
    def _safe_log(msg: str):
        with _LOCK:
            _add_log(msg)
    run_auto_breakeven(positions, cfg, _BE_MOVED, _safe_log)


def _emit_signal(bot_id: str, sig: dict, cfg: dict, open_syms: set[str], equity: float, open_positions: list[dict] | None = None):
    global _SEQ
    bot_mode = _BOTS[bot_id]["mode"]
    if bot_mode == "PAUSED":
        return

    sym = sig["ticker"]
    corr_err = check_correlation_block(sym, sig["side"], open_positions or []) or check_macro_breadth_block(sym, sig["side"])
    if corr_err:
        with _LOCK:
            _add_log(f"[{_BOTS[bot_id]['name']}] SKIP {sym}: {corr_err}")
        return
    sig_key = f"{bot_id}_{sym}_{sig['side']}"
    now = time.time()
    with _LOCK:
        if (now - _SEEN_SIG.get(sig_key, 0.0)) < 1800.0:
            return
        _SEEN_SIG[sig_key] = now

    qty = _calc_qty(sig["spot"], sig["stop"], cfg["risk_pct"], equity)
    with _LOCK:
        _SEQ += 1
        alert = {
            "id": _SEQ,
            "ts": datetime.now().strftime("%H:%M:%S"),
            "bot_id": bot_id,
            "bot_name": _BOTS[bot_id]["name"],
            "ticker": sym,
            "tf": sig.get("tf", "5m"),
            "callout": sig["callout"],
            "direction": "BULLISH" if sig["side"] == "BUY" else "BEARISH",
            "side": sig["side"],
            "spot": round(float(sig["spot"]), 2),
            "tp_100": round(float(sig["tp_100"]), 2),
            "tp_161": round(float(sig.get("tp_161") or sig["tp_100"]), 2),
            "stop": round(float(sig["stop"]), 2),
            "rr": round(float(sig["rr"]), 2),
            "qty": qty,
            "ai_note": "",
        }
        _BOTS[bot_id]["signals"] += 1
        _BOTS[bot_id]["last_signal"] = f"{sym} {sig['side']} @ ${alert['spot']}"

    # Overlay A: AI Pre-Trade Gatekeeper
    if cfg.get("ai_gatekeeper"):
        approved, ai_note = _ai_gatekeeper_check(alert)
        alert["ai_note"] = ai_note
        if not approved:
            with _LOCK:
                _add_log(f"[{_BOTS[bot_id]['name']}] {ai_note} ({sym})")
            return

    if bot_mode == "FULL_AUTO":
        allow_scale = bot_id == "dip_hunter_scale"
        if sym in open_syms and not allow_scale:
            with _LOCK:
                _add_log(f"[{_BOTS[bot_id]['name']}] SKIP {sym} (already open)")
            return
        if sym not in open_syms and len(open_syms) >= int(cfg["max_positions"]):
            with _LOCK:
                _add_log(f"[{_BOTS[bot_id]['name']}] SKIP {sym} (max {cfg['max_positions']} open positions)")
            return
        res = route_order(cfg["broker"], sym, alert["side"], qty, order_type="market", take_profit=alert["tp_100"], stop_loss=alert["stop"])
        with _LOCK:
            if res.get("ok"):
                open_syms.add(sym)
                _BOTS[bot_id]["executed"] += 1
                _add_log(f"AUTO-RUN [{_BOTS[bot_id]['name']}] {alert['side']} {qty} {sym} | TP ${alert['tp_100']} / SL ${alert['stop']}")
            else:
                _add_log(f"AUTO-RUN ERR [{_BOTS[bot_id]['name']}] {sym}: {res.get('error', 'unknown')}")
    else:
        with _LOCK:
            _PENDING.insert(0, alert)
            if len(_PENDING) > 20:
                del _PENDING[20:]
            _add_log(f"APPROVAL NEEDED [{_BOTS[bot_id]['name']}] {alert['side']} {qty} {sym} @ ${alert['spot']} | TP ${alert['tp_100']} / SL ${alert['stop']}")

    if cfg.get("ntfy_topic"):
        try:
            send_ntfy_push(
                title=f"SutraFlow Bot [{_BOTS[bot_id]['name']}]: {alert['side']} {sym}",
                message=f"{alert['callout']} | {qty} sh @ ${alert['spot']} | TP ${alert['tp_100']} | SL ${alert['stop']} | R:R {alert['rr']}",
                topic=cfg["ntfy_topic"],
            )
        except Exception:
            pass


def _fleet_cycle(cycle_idx: int):
    with _LOCK:
        cfg = dict(_GLOBAL_CFG)
        active_bots = [bid for bid, b in _BOTS.items() if b["mode"] != "PAUSED"]

    if not active_bots and not cfg.get("auto_breakeven"):
        return

    if _RISK_CHECK_FN and _RISK_CHECK_FN():
        return

    # Shared account + positions fetch (ONCE per cycle)
    equity = 100000.0
    positions = []
    open_syms: set[str] = set()
    try:
        acc = get_alpaca_account()
        if acc.get("ok"):
            equity = float(acc["account"].get("equity") or 100000.0)
        pr = get_alpaca_positions()
        if pr.get("ok"):
            positions = pr.get("positions", [])
            open_syms = {p.get("symbol", "") for p in positions}
    except Exception:
        pass

    # Overlay B: Auto-Breakeven Trailing Stop
    _run_auto_breakeven(positions, cfg)

    if not active_bots:
        return

    tickers = cfg["tickers"]

    # BOT 1: Wave & Pattern Breakout (reuses 30s cached technical_scanner)
    if "wave_breakout" in active_bots:
        ta = scan_technical_patterns(tickers, profile=cfg["profile"], cache_ttl=30)
        if ta.get("ok"):
            for a in ta.get("alerts", []):
                if a.get("status") != "CONFIRMED":
                    continue
                spot_a = float(a["spot"])
                stop_a = float(a["stop"])
                tp_100 = float(a["tp_100"])
                tp_161 = float(a.get("tp_161") or tp_100)
                rr = float(a.get("rr") or 0)
                chosen_tp = tp_100
                # If 100% target is already close, evaluate 161.8% stretch target R:R
                if rr < float(cfg["min_rr"]) and tp_161 > 0:
                    risk_a = max(0.05, abs(spot_a - stop_a))
                    rr_161 = round(abs(tp_161 - spot_a) / risk_a, 2)
                    if rr_161 >= float(cfg["min_rr"]):
                        rr = rr_161
                        chosen_tp = tp_161
                if rr < float(cfg["min_rr"]):
                    continue
                _emit_signal("wave_breakout", {
                    "ticker": a["ticker"], "tf": a["tf"],
                    "side": "BUY" if a["direction"] == "BULLISH" else "SELL",
                    "spot": spot_a, "tp_100": chosen_tp, "tp_161": tp_161,
                    "stop": stop_a, "rr": rr, "callout": a["callout"],
                }, cfg, open_syms, equity, positions)

    # Stagger per-ticker Flow / GEX / Trend checks (2 tickers per 25s cycle -> zero bottlenecks!)
    need_flow_bots = any(b in active_bots for b in ("gex_wall_bounce", "flow_tilt_spike", "dip_hunter_scale", "ema_14_30_vwap"))
    if need_flow_bots and tickers:
        batch = [tickers[(cycle_idx * 2 + i) % len(tickers)] for i in range(min(2, len(tickers)))]
        live_snap = {}
        try:
            lt = fetch_live_tickers(batch)
            if lt.get("ok"):
                for item in lt.get("tickers", []):
                    live_snap[item["symbol"]] = float(item.get("price") or 0)
        except Exception:
            pass

        for sym in batch:
            tilt = _get_cached_tilt(sym)
            buy_pct = float(tilt.get("buy_pct", 50.0)) if tilt else 50.0
            sell_pct = float(tilt.get("sell_pct", 50.0)) if tilt else 50.0
            whales = (tilt.get("stock_whales") or []) if tilt else []
            bars_5m = fetch_chart_candles(sym, tf="5m")
            bars_15m = fetch_chart_candles(sym, tf="15m") if "ema_14_30_vwap" in active_bots else None
            tr = compute_intraday_trend_state(bars_5m, bars_15m)
            spot = live_snap.get(sym, 0.0) or (tr.get("spot", 0.0) if tr.get("ok") else 0.0)
            if spot <= 0 or not tr.get("ok"):
                continue
            above_vwap, above_ema20 = tr["above_vwap"], tr["above_ema20"]
            s_hi, s_lo = tr["session_high"], tr["session_low"]

            # BOT 2: GEX Wall Bounce (tightened 0.6% + >=60% Tilt + VWAP/EMA20 knife-catch gate)
            if "gex_wall_bounce" in active_bots:
                gex = _get_cached_gex(sym)
                pw, cw, zf = float(gex.get("put_wall") or 0), float(gex.get("call_wall") or 0), float(gex.get("zero_gamma_flip") or 0)
                if pw > 0 and abs(spot - pw) / spot <= 0.006 and buy_pct >= 60.0 and (above_vwap or above_ema20):
                    sl, tp = round(min(spot * 0.985, pw * 0.992), 2), round(max(spot * 1.03, zf if zf > spot * 1.015 else spot * 1.03), 2)
                    rr = round(abs(tp - spot) / max(0.05, abs(spot - sl)), 2)
                    if rr >= cfg["min_rr"]:
                        _emit_signal("gex_wall_bounce", {
                            "ticker": sym, "tf": "5m", "side": "BUY", "spot": spot, "tp_100": tp, "stop": sl, "rr": rr,
                            "callout": f"{sym} GEX PUT WALL BOUNCE (${pw:.0f} | VWAP ${tr['vwap']} | {buy_pct:.0f}% Buy)",
                        }, cfg, open_syms, equity, positions)
                elif cw > 0 and abs(spot - cw) / spot <= 0.006 and sell_pct >= 60.0 and (not above_vwap or not above_ema20):
                    sl, tp = round(max(spot * 1.015, cw * 1.008), 2), round(min(spot * 0.97, zf if 0 < zf < spot * 0.985 else spot * 0.97), 2)
                    rr = round(abs(spot - tp) / max(0.05, abs(sl - spot)), 2)
                    if rr >= cfg["min_rr"]:
                        _emit_signal("gex_wall_bounce", {
                            "ticker": sym, "tf": "5m", "side": "SELL", "spot": spot, "tp_100": tp, "stop": sl, "rr": rr,
                            "callout": f"{sym} GEX CALL WALL REJECT (${cw:.0f} | VWAP ${tr['vwap']} | {sell_pct:.0f}% Sell)",
                        }, cfg, open_syms, equity, positions)

            # BOT 3: Flow Tilt + Whale Spike (aligned with VWAP trend!)
            if "flow_tilt_spike" in active_bots and whales and float(whales[0].get("vol_mult") or 0) >= 2.2:
                mult = float(whales[0]["vol_mult"])
                if buy_pct >= 64.0 and above_vwap:
                    _emit_signal("flow_tilt_spike", {
                        "ticker": sym, "tf": "5m", "side": "BUY", "spot": spot,
                        "tp_100": round(spot * 1.035, 2), "stop": round(spot * 0.982, 2), "rr": 1.94,
                        "callout": f"{sym} WHALE BUY SPIKE ({mult:.1f}x | Above VWAP ${tr['vwap']} | {buy_pct:.0f}% Buy)",
                    }, cfg, open_syms, equity, positions)
                elif sell_pct >= 64.0 and not above_vwap:
                    _emit_signal("flow_tilt_spike", {
                        "ticker": sym, "tf": "5m", "side": "SELL", "spot": spot,
                        "tp_100": round(spot * 0.965, 2), "stop": round(spot * 1.018, 2), "rr": 1.94,
                        "callout": f"{sym} WHALE SELL SPIKE ({mult:.1f}x | Below VWAP ${tr['vwap']} | {sell_pct:.0f}% Sell)",
                    }, cfg, open_syms, equity, positions)

            # BOT 4: Session Dip-Hunter (ONLY on confirmed VWAP/EMA20 reclaim — zero knife-catching!)
            if "dip_hunter_scale" in active_bots and s_hi > 0 and s_lo > 0 and (s_hi - s_lo) / s_hi >= 0.012:
                bounce_pct = ((spot - s_lo) / s_lo) * 100.0
                if 0.60 <= bounce_pct <= 1.50 and buy_pct >= 58.0 and above_vwap and above_ema20:
                    sl, tp = round(min(s_lo * 0.992, spot * 0.98), 2), round(max(s_hi, spot * 1.04), 2)
                    rr = round(abs(tp - spot) / max(0.05, abs(spot - sl)), 2)
                    if rr >= cfg["min_rr"]:
                        _emit_signal("dip_hunter_scale", {
                            "ticker": sym, "tf": "5m", "side": "BUY", "spot": spot, "tp_100": tp, "stop": sl, "rr": rr,
                            "callout": f"{sym} VWAP RECLAIM DIP (+{bounce_pct:.2f}% off Low ${s_lo:.2f} | VWAP ${tr['vwap']})",
                        }, cfg, open_syms, equity, positions)

            # BOT 5: 15m EMA 14/30 Cross + VWAP Gate (1.5% SL / 3.0% TP)
            if "ema_14_30_vwap" in active_bots:
                if tr["ema14_cross_up"] and above_vwap:
                    _emit_signal("ema_14_30_vwap", {
                        "ticker": sym, "tf": "15m", "side": "BUY", "spot": spot,
                        "tp_100": round(spot * 1.03, 2), "stop": round(spot * 0.985, 2), "rr": 2.0,
                        "callout": f"{sym} [15m] EMA 14/30 BULL CROSS (Above VWAP ${tr['vwap']})",
                    }, cfg, open_syms, equity, positions)
                elif tr["ema14_cross_dn"] and not above_vwap:
                    _emit_signal("ema_14_30_vwap", {
                        "ticker": sym, "tf": "15m", "side": "SELL", "spot": spot,
                        "tp_100": round(spot * 0.97, 2), "stop": round(spot * 1.015, 2), "rr": 2.0,
                        "callout": f"{sym} [15m] EMA 14/30 BEAR CROSS (Below VWAP ${tr['vwap']})",
                    }, cfg, open_syms, equity, positions)
        with _LOCK:
            _add_log(f"SCAN #{cycle_idx + 1}: checked {', '.join(batch)} ({len(active_bots)} bots active)")


def _worker_loop():
    idx = 0
    while True:
        try:
            _fleet_cycle(idx)
        except Exception as e:
            with _LOCK:
                _add_log(f"Fleet worker error: {e}")
        idx += 1
        time.sleep(25)


def start_bot_fleet_worker():
    global _WORKER_STARTED
    with _LOCK:
        if _WORKER_STARTED:
            return
        _WORKER_STARTED = True
    threading.Thread(target=_worker_loop, name="SutraBotFleet", daemon=True).start()


def set_bot_mode(bot_id: str, mode: str) -> dict:
    start_bot_fleet_worker()
    m = str(mode).upper()
    if m not in ("PAUSED", "SEEK_APPROVAL", "FULL_AUTO"):
        return {"ok": False, "error": "mode must be PAUSED, SEEK_APPROVAL, or FULL_AUTO"}
    with _LOCK:
        if bot_id not in _BOTS:
            return {"ok": False, "error": f"Unknown bot_id: {bot_id}"}
        _BOTS[bot_id]["mode"] = m
        _add_log(f"BOT [{_BOTS[bot_id]['name']}] -> {m}")
    return get_bot_fleet_state()


def update_fleet_config(**kwargs) -> dict:
    start_bot_fleet_worker()
    with _LOCK:
        for k in ("broker", "profile", "ntfy_topic"):
            if k in kwargs and kwargs[k] is not None:
                _GLOBAL_CFG[k] = str(kwargs[k]).strip()
        for k in ("min_rr", "risk_pct", "breakeven_trigger_pct"):
            if k in kwargs and kwargs[k] is not None:
                _GLOBAL_CFG[k] = float(kwargs[k])
        if "max_positions" in kwargs and kwargs["max_positions"] is not None:
            _GLOBAL_CFG["max_positions"] = max(1, int(kwargs["max_positions"]))
        for k in ("ai_gatekeeper", "auto_breakeven"):
            if k in kwargs and kwargs[k] is not None:
                _GLOBAL_CFG[k] = bool(kwargs[k])
        _add_log(
            f"CONFIG UPDATED: {_GLOBAL_CFG['broker']} | Risk {_GLOBAL_CFG['risk_pct']}% | "
            f"AI Gate={'ON' if _GLOBAL_CFG['ai_gatekeeper'] else 'OFF'} | Auto-BE={'ON' if _GLOBAL_CFG['auto_breakeven'] else 'OFF'}"
        )
    return get_bot_fleet_state()


def approve_fleet_alert(alert_id: int) -> dict:
    if _RISK_CHECK_FN and _RISK_CHECK_FN():
        return {"ok": False, "error": "Blocked by active Session Risk Lockout / DLL"}
    target = None
    with _LOCK:
        for i, a in enumerate(_PENDING):
            if a["id"] == alert_id:
                target = _PENDING.pop(i)
                break
        broker = _GLOBAL_CFG["broker"]
    if not target:
        return {"ok": False, "error": "Alert not found or already handled"}
    res = route_order(broker, target["ticker"], target["side"], target["qty"], order_type="market", take_profit=target["tp_100"], stop_loss=target["stop"])
    with _LOCK:
        if res.get("ok"):
            if target["bot_id"] in _BOTS:
                _BOTS[target["bot_id"]]["executed"] += 1
            _add_log(f"APPROVED & EXECUTED [{target['bot_name']}]: {target['side']} {target['qty']} {target['ticker']} | TP ${target['tp_100']} / SL ${target['stop']}")
        else:
            _add_log(f"APPROVAL EXEC ERR {target['ticker']}: {res.get('error', 'unknown')}")
    return {"ok": res.get("ok", False), "order_result": res, "state": get_bot_fleet_state()}


def dismiss_fleet_alert(alert_id: int) -> dict:
    with _LOCK:
        _PENDING[:] = [a for a in _PENDING if a["id"] != alert_id]
    return get_bot_fleet_state()


def get_bot_fleet_state() -> dict:
    with _LOCK:
        return {
            "ok": True,
            "config": dict(_GLOBAL_CFG),
            "bots": [dict(b) for b in _BOTS.values()],
            "pending": list(_PENDING),
            "log": list(_LOG),
        }

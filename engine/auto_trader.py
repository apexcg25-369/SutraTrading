"""
SutraFlow Auto-Trader & Alert-to-Take-Position Engine (Alpaca Paper / Dry Run)
Modes:
  - ALERT_CONFIRM (default): Detects CONFIRMED ABC Waves / H&S / Double Top-Bottom setups meeting Min R:R,
                             auto-sizes shares by % Equity Risk, alerts UI + optional ntfy phone push,
                             and waits for 1-click "TAKE POSITION (OCO)" confirmation.
  - FULL_AUTO:               Autonomously executes native Alpaca Paper OCO Brackets with 4 hard safety rails:
                             (1) Session Lockout / DLL check, (2) Max Open Positions cap,
                             (3) No duplicate symbol, (4) 30-min signal deduplication.
"""

import threading
import time
from datetime import datetime

from alert_dispatcher import send_ntfy_push
from broker_bridge import get_alpaca_account, get_alpaca_positions, route_order
from technical_scanner import scan_technical_patterns

DEFAULT_AUTO_TICKERS = ["NVDA", "QQQ", "SPY", "TSLA", "AMD", "AVGO", "SITM", "AAPL"]

_LOCK = threading.Lock()
_SEQ = 0
_SEEN: dict[str, float] = {}
_PENDING: list[dict] = []
_LOG: list[str] = []
_CFG: dict = {
    "running": False,
    "mode": "ALERT_CONFIRM",  # ALERT_CONFIRM | FULL_AUTO
    "profile": "day",         # day | swing
    "min_rr": 1.3,
    "risk_pct": 1.0,
    "max_positions": 3,
    "broker": "ALPACA_PAPER",
    "tickers": list(DEFAULT_AUTO_TICKERS),
    "ntfy_topic": "",
    "status": "IDLE",
}
_RISK_CHECK_FN = None


def set_risk_check_fn(fn):
    global _RISK_CHECK_FN
    _RISK_CHECK_FN = fn


def _add_log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    _LOG.insert(0, f"[{ts}] {msg}")
    if len(_LOG) > 30:
        del _LOG[30:]


def _calc_risk_qty(spot: float, stop: float, risk_pct: float) -> int:
    equity = 100000.0
    try:
        acc = get_alpaca_account()
        if acc.get("ok"):
            equity = float(acc["account"].get("equity") or 100000.0)
    except Exception:
        pass
    risk_dollars = equity * (max(0.1, risk_pct) / 100.0)
    risk_per_sh = max(0.05, abs(spot - stop))
    return max(1, min(500, int(risk_dollars // risk_per_sh)))


def _execute_alert_order(alert: dict, broker: str) -> dict:
    if _RISK_CHECK_FN and _RISK_CHECK_FN():
        return {"ok": False, "error": "Blocked by active Session Risk Lockout / DLL"}

    sym = alert["ticker"]
    side = "BUY" if alert["direction"] == "BULLISH" else "SELL"
    qty = int(alert["qty"])
    tp = float(alert["tp_100"])
    sl = float(alert["stop"])

    return route_order(broker, sym, side, qty, order_type="market", take_profit=tp, stop_loss=sl)


def _scan_once():
    global _SEQ
    with _LOCK:
        if not _CFG["running"]:
            return
        cfg = dict(_CFG)

    if _RISK_CHECK_FN and _RISK_CHECK_FN():
        with _LOCK:
            _CFG["status"] = "PAUSED (Session Lockout Active)"
        return

    # Fetch current open positions to enforce max_positions & no duplicate symbol
    open_syms = set()
    try:
        pr = get_alpaca_positions()
        if pr.get("ok"):
            for p in pr.get("positions", []):
                open_syms.add(p.get("symbol", ""))
    except Exception:
        pass

    ta = scan_technical_patterns(cfg["tickers"], profile=cfg["profile"], cache_ttl=30)
    if not ta.get("ok"):
        return

    now_ts = time.time()
    for a in ta.get("alerts", []):
        if a.get("status") != "CONFIRMED":
            continue
        if float(a.get("rr") or 0) < float(cfg["min_rr"]):
            continue
        sym = a["ticker"]
        sig_key = f"{sym}_{a['tf']}_{a['pattern']}_{a['tp_100']}"

        with _LOCK:
            if (now_ts - _SEEN.get(sig_key, 0.0)) < 1800:
                continue
            _SEEN[sig_key] = now_ts

        qty = _calc_risk_qty(float(a["spot"]), float(a["stop"]), float(cfg["risk_pct"]))
        with _LOCK:
            _SEQ += 1
            alert_obj = {
                "id": _SEQ,
                "ts": datetime.now().strftime("%H:%M:%S"),
                "ticker": sym,
                "tf": a["tf"],
                "callout": a["callout"],
                "pattern": a["pattern"],
                "direction": a["direction"],
                "side": "BUY" if a["direction"] == "BULLISH" else "SELL",
                "spot": float(a["spot"]),
                "tp_100": float(a["tp_100"]),
                "tp_161": float(a["tp_161"]),
                "stop": float(a["stop"]),
                "rr": float(a["rr"]),
                "qty": qty,
                "pivots_text": a["pivots_text"],
                "already_open": sym in open_syms,
            }

        if cfg["mode"] == "FULL_AUTO":
            if sym in open_syms:
                with _LOCK:
                    _add_log(f"SKIP {sym} (already holding open position)")
                continue
            if len(open_syms) >= int(cfg["max_positions"]):
                with _LOCK:
                    _add_log(f"SKIP {sym} (max {cfg['max_positions']} open positions reached)")
                continue
            res = _execute_alert_order(alert_obj, cfg["broker"])
            with _LOCK:
                if res.get("ok"):
                    open_syms.add(sym)
                    _add_log(f"AUTO-EXECUTED {alert_obj['side']} {qty} {sym} | TP ${alert_obj['tp_100']} / SL ${alert_obj['stop']} (R:R {alert_obj['rr']})")
                else:
                    _add_log(f"AUTO-EXEC FAILED {sym}: {res.get('error', 'unknown')}")
        else:
            # ALERT_CONFIRM mode: queue for 1-click user confirmation
            with _LOCK:
                _PENDING.insert(0, alert_obj)
                if len(_PENDING) > 15:
                    del _PENDING[15:]
                _add_log(f"ALERT READY: {alert_obj['callout']} | {alert_obj['side']} {qty} sh | TP ${alert_obj['tp_100']} / SL ${alert_obj['stop']} (R:R {alert_obj['rr']})")

        if cfg.get("ntfy_topic"):
            try:
                send_ntfy_push(
                    title=f"SutraFlow Auto-Trader: {alert_obj['callout']}",
                    message=f"{alert_obj['side']} {qty} {sym} @ ${alert_obj['spot']} | TP ${alert_obj['tp_100']} | SL ${alert_obj['stop']} | R:R {alert_obj['rr']}",
                    topic=cfg["ntfy_topic"],
                )
            except Exception:
                pass


def _loop():
    while True:
        with _LOCK:
            if not _CFG["running"]:
                return
        try:
            _scan_once()
        except Exception as e:
            with _LOCK:
                _add_log(f"Scanner error: {e}")
        time.sleep(20)


def start_auto_trader(mode="ALERT_CONFIRM", profile="day", min_rr=1.3, risk_pct=1.0, max_positions=3, broker="ALPACA_PAPER", tickers=None, ntfy_topic="") -> dict:
    with _LOCK:
        was_running = _CFG["running"]
        _CFG.update({
            "running": True,
            "mode": "FULL_AUTO" if str(mode).upper() == "FULL_AUTO" else "ALERT_CONFIRM",
            "profile": "swing" if str(profile).lower() == "swing" else "day",
            "min_rr": max(0.5, float(min_rr)),
            "risk_pct": max(0.25, min(5.0, float(risk_pct))),
            "max_positions": max(1, int(max_positions)),
            "broker": str(broker).upper(),
            "tickers": [t.strip().upper() for t in tickers if t.strip()] if tickers else list(DEFAULT_AUTO_TICKERS),
            "ntfy_topic": str(ntfy_topic or "").strip(),
            "status": f"RUNNING ({'FULL AUTO' if str(mode).upper()=='FULL_AUTO' else 'ALERT & CONFIRM'})",
        })
        _add_log(f"STARTED Auto-Trader [{_CFG['mode']} | {_CFG['profile'].upper()} | Min R:R {_CFG['min_rr']} | Risk {_CFG['risk_pct']}%]")
    if not was_running:
        threading.Thread(target=_loop, name="SutraAutoTrader", daemon=True).start()
    return get_auto_trader_state()


def stop_auto_trader() -> dict:
    with _LOCK:
        _CFG["running"] = False
        _CFG["status"] = "STOPPED"
        _add_log("STOPPED Auto-Trader.")
    return get_auto_trader_state()


def take_pending_alert(alert_id: int) -> dict:
    target = None
    with _LOCK:
        for i, a in enumerate(_PENDING):
            if a["id"] == alert_id:
                target = _PENDING.pop(i)
                break
        broker = _CFG["broker"]
    if not target:
        return {"ok": False, "error": "Alert not found or already taken"}
    res = _execute_alert_order(target, broker)
    with _LOCK:
        if res.get("ok"):
            _add_log(f"CONFIRMED & EXECUTED: {target['side']} {target['qty']} {target['ticker']} | TP ${target['tp_100']} / SL ${target['stop']}")
        else:
            _add_log(f"EXECUTION ERROR {target['ticker']}: {res.get('error', 'unknown')}")
    return {"ok": res.get("ok", False), "order_result": res, "state": get_auto_trader_state()}


def dismiss_pending_alert(alert_id: int) -> dict:
    with _LOCK:
        _PENDING[:] = [a for a in _PENDING if a["id"] != alert_id]
    return get_auto_trader_state()


def get_auto_trader_state() -> dict:
    with _LOCK:
        return {
            "ok": True,
            "config": dict(_CFG),
            "pending": list(_PENDING),
            "log": list(_LOG),
        }

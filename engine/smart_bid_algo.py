"""
SutraFlow Smart Bid Execution Algo (Alpaca Paper / Dry Run)
Mode 1 (TRAILING_DIP): Tracks falling session low live on Alpaca IEX every 3s; fires Limit Buy + OCO Bracket
                       only when price stabilizes and bounces +bounce_pct% off the low.
Mode 2 (LADDER):       Drops 3 staggered Limit Buy + OCO Bracket orders below live bid (-0.5%, -1.5%, -3.0%).
"""

import json
import threading
import time
import urllib.request
from datetime import datetime

from broker_bridge import execute_alpaca_order
from sutra_market_engine import _get_alpaca_keys

_LOCK = threading.Lock()
_ALGO_STATE: dict = {
    "running": False,
    "mode": "TRAILING_DIP",
    "ticker": "",
    "qty": 10,
    "bounce_pct": 0.35,
    "sl_pct": 3.0,
    "tp_pct": 6.0,
    "broker": "ALPACA_PAPER",
    "low_water": None,
    "last_price": None,
    "trigger_price": None,
    "status": "IDLE",
    "log": [],
}


def _log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    _ALGO_STATE["log"].insert(0, f"[{ts}] {msg}")
    if len(_ALGO_STATE["log"]) > 25:
        del _ALGO_STATE["log"][25:]


def _fetch_live_bid_price(ticker: str) -> tuple[float, float]:
    key, secret = _get_alpaca_keys()
    if not key or not secret:
        return 0.0, 0.0
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    px, bid = 0.0, 0.0
    try:
        req = urllib.request.Request(f"https://data.alpaca.markets/v2/stocks/{ticker}/snapshot?feed=iex", headers=headers)
        with urllib.request.urlopen(req, timeout=6) as r:
            snap = json.loads(r.read().decode("utf-8"))
        px = float((snap.get("latestTrade") or {}).get("p") or 0)
        bid = float((snap.get("latestQuote") or {}).get("bp") or px)
    except Exception:
        pass
    return px, (bid if bid > 0 else px)


def _trailing_dip_loop():
    while True:
        with _LOCK:
            if not _ALGO_STATE["running"]:
                return
            tk = _ALGO_STATE["ticker"]
            qty = float(_ALGO_STATE["qty"])
            bounce_pct = float(_ALGO_STATE["bounce_pct"])
            sl_pct = float(_ALGO_STATE["sl_pct"])
            tp_pct = float(_ALGO_STATE["tp_pct"])
            broker = _ALGO_STATE["broker"]

        px, bid = _fetch_live_bid_price(tk)
        if px > 0:
            with _LOCK:
                if not _ALGO_STATE["running"]:
                    return
                _ALGO_STATE["last_price"] = round(px, 2)
                lw = _ALGO_STATE["low_water"]
                if lw is None or px < lw:
                    _ALGO_STATE["low_water"] = round(px, 2)
                    lw = _ALGO_STATE["low_water"]
                    _ALGO_STATE["trigger_price"] = round(lw * (1.0 + bounce_pct / 100.0), 2)
                    _ALGO_STATE["status"] = f"TRACKING LOW ${lw:.2f} -> Trigger @ ${_ALGO_STATE['trigger_price']:.2f}"
                trig = _ALGO_STATE["trigger_price"]
                if trig and px >= trig:
                    limit_px = round(bid if bid > 0 else px, 2)
                    tp = round(limit_px * (1.0 + tp_pct / 100.0), 2)
                    sl = round(limit_px * (1.0 - sl_pct / 100.0), 2)
                    _ALGO_STATE["running"] = False
                    if broker == "ALPACA_PAPER":
                        res = execute_alpaca_order(tk, "BUY", qty, order_type="limit", limit_price=limit_px, take_profit=tp, stop_loss=sl)
                        _ALGO_STATE["status"] = f"FIRED LIMIT BUY {int(qty)} {tk} @ ${limit_px} (TP ${tp} / SL ${sl})"
                        _log(f"BOUNCE TRIGGERED (+{bounce_pct}% off ${lw}) -> {res.get('ok')} {tk} Limit ${limit_px} | TP ${tp} / SL ${sl}")
                    else:
                        _ALGO_STATE["status"] = f"DRY_RUN TRIGGERED {int(qty)} {tk} @ ${limit_px}"
                        _log(f"DRY_RUN BOUNCE TRIGGERED -> {tk} Limit ${limit_px} | TP ${tp} / SL ${sl}")
                    return
        time.sleep(3)


def start_smart_bid(ticker: str, mode: str, qty: float, bounce_pct: float = 0.35, sl_pct: float = 3.0, tp_pct: float = 6.0, broker: str = "ALPACA_PAPER") -> dict:
    tk = ticker.split(":")[-1].strip().upper() or "NVDA"
    mode_u = mode.upper().strip()
    px, bid = _fetch_live_bid_price(tk)
    if px <= 0:
        return {"ok": False, "error": f"Could not fetch live quote for {tk}"}

    with _LOCK:
        _ALGO_STATE["running"] = False

    if mode_u == "LADDER":
        offsets = [0.005, 0.015, 0.030]
        each_qty = max(1, int(qty // 3))
        placed = []
        for off in offsets:
            lpx = round(bid * (1.0 - off), 2)
            tp = round(lpx * (1.0 + tp_pct / 100.0), 2)
            sl = round(lpx * (1.0 - sl_pct / 100.0), 2)
            if broker == "ALPACA_PAPER":
                res = execute_alpaca_order(tk, "BUY", each_qty, order_type="limit", limit_price=lpx, take_profit=tp, stop_loss=sl)
            else:
                res = {"ok": True, "broker": "DRY_RUN", "limit": lpx, "tp": tp, "sl": sl}
            placed.append({"limit": lpx, "qty": each_qty, "tp": tp, "sl": sl, "ok": res.get("ok")})
        with _LOCK:
            _ALGO_STATE.update({"mode": "LADDER", "ticker": tk, "qty": qty, "last_price": px, "status": f"LADDER PLACED: 3 Limit OCO bids on {tk}"})
            _log(f"LADDER {tk}: 3x {each_qty} sh @ {[p['limit'] for p in placed]}")
        return {"ok": True, "mode": "LADDER", "placed": placed, "state": get_smart_bid_state()}

    # TRAILING_DIP mode
    with _LOCK:
        _ALGO_STATE.update({
            "running": True,
            "mode": "TRAILING_DIP",
            "ticker": tk,
            "qty": qty,
            "bounce_pct": bounce_pct,
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "broker": broker,
            "low_water": round(px, 2),
            "last_price": round(px, 2),
            "trigger_price": round(px * (1.0 + bounce_pct / 100.0), 2),
            "status": f"TRACKING LOW ${px:.2f} -> Trigger @ ${px * (1.0 + bounce_pct / 100.0):.2f}",
        })
        _log(f"STARTED Trailing Dip-Hunter on {tk} (Qty {int(qty)}, Bounce +{bounce_pct}%, SL {sl_pct}%, TP {tp_pct}%)")
    threading.Thread(target=_trailing_dip_loop, name="SutraSmartBid", daemon=True).start()
    return {"ok": True, "state": get_smart_bid_state()}


def stop_smart_bid() -> dict:
    with _LOCK:
        _ALGO_STATE["running"] = False
        _ALGO_STATE["status"] = "STOPPED"
        _log("Smart Bid Algo stopped by user.")
    return {"ok": True, "state": get_smart_bid_state()}


def get_smart_bid_state() -> dict:
    with _LOCK:
        return {"ok": True, **dict(_ALGO_STATE), "log": list(_ALGO_STATE["log"])}

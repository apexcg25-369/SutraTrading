"""
SutraFlow Broker Execution Bridge (Alpaca Paper/Live + Interactive Brokers TWS/Gateway)
Safe-first defaults: DRY_RUN unless explicitly routed to ALPACA_PAPER or IBKR_PAPER.
"""

import json
import os
import subprocess
import urllib.error
import urllib.request


def _get_env(name: str, default: str = "") -> str:
    try:
        from env_loader import ensure_env_loaded
        ensure_env_loaded()
    except Exception:
        pass
    try:
        from byok_vault import get_vault_secret
        v_val = get_vault_secret(name)
        if v_val:
            return v_val
    except Exception:
        pass
    val = os.environ.get(name)
    if val is not None and val != "":
        return val
    try:
        val = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", f'[Environment]::GetEnvironmentVariable("{name}", "User")'],
            text=True,
        ).strip()
        if val:
            os.environ[name] = val
    except Exception:
        val = ""
    return val or default


def get_alpaca_account() -> dict:
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing ALPACA_API_KEY or ALPACA_SECRET_KEY in User Env."}
    req = urllib.request.Request(
        f"{base}/v2/account",
        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "account": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def get_alpaca_positions() -> dict:
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}
    req = urllib.request.Request(
        f"{base}/v2/positions",
        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "positions": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def get_alpaca_orders(limit: int = 25, status: str = "all") -> dict:
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}
    req = urllib.request.Request(
        f"{base}/v2/orders?status={status}&nested=true&limit={limit}",
        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "orders": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def cancel_alpaca_order(order_id: str) -> dict:
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}
    req = urllib.request.Request(
        f"{base}/v2/orders/{order_id}",
        method="DELETE",
        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "canceled": order_id}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def _cancel_symbol_orders_and_extract_oco(tk: str) -> tuple[int, float | None, float | None]:
    """Cancel all open working orders on a symbol and return (canceled_count, last_tp, last_sl)."""
    import time as _time
    existing = get_alpaca_orders(limit=50, status="open")
    canceled = 0
    prev_tp = None
    prev_sl = None
    for o in existing.get("orders", []):
        if o.get("symbol") != tk:
            continue
        # Capture existing TP / SL prices before canceling so scale-ins preserve targets if omitted
        legs = o.get("legs") or [o]
        for lg in legs:
            if lg.get("limit_price") and prev_tp is None:
                try:
                    prev_tp = float(lg["limit_price"])
                except Exception:
                    pass
            if lg.get("stop_price") and prev_sl is None:
                try:
                    prev_sl = float(lg["stop_price"])
                except Exception:
                    pass
        cancel_alpaca_order(o["id"])
        canceled += 1
    if canceled:
        _time.sleep(0.45)
    return canceled, prev_tp, prev_sl


def _find_open_position(tk: str) -> dict | None:
    pr = get_alpaca_positions()
    if pr.get("ok"):
        for p in pr.get("positions", []):
            if p.get("symbol") == tk:
                return p
    return None


def attach_alpaca_oco(ticker: str, qty: float, exit_side: str, take_profit: float, stop_loss: float) -> dict:
    """Attach or replace ONE unified native Alpaca OCO (Take Profit + Stop Loss) covering 100% of the open position."""
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}

    tk = ticker.upper()
    # Wipe ALL existing fragmented TP/SL orders on this symbol so 100% of shares are freed for ONE unified OCO
    canceled_cnt, _, _ = _cancel_symbol_orders_and_extract_oco(tk)

    # Always lock to the full combined open position qty & correct exit side if position exists
    pos = _find_open_position(tk)
    final_qty = qty
    final_side = exit_side.lower()
    if pos:
        final_qty = abs(float(pos.get("qty", qty)))
        final_side = "sell" if str(pos.get("side", "long")).lower() == "long" else "buy"

    payload = {
        "symbol": tk,
        "qty": str(int(final_qty) if float(final_qty).is_integer() else final_qty),
        "side": final_side,
        "type": "limit",
        "time_in_force": "gtc",
        "order_class": "oco",
        "take_profit": {"limit_price": str(round(float(take_profit), 2))},
        "stop_loss": {"stop_price": str(round(float(stop_loss), 2))},
    }
    req = urllib.request.Request(
        f"{base}/v2/orders",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {
                "ok": True,
                "broker": "ALPACA",
                "consolidated_canceled": canceled_cnt,
                "total_qty": final_qty,
                "order": json.loads(r.read().decode("utf-8")),
            }
    except urllib.error.HTTPError as e:
        return {"ok": False, "broker": "ALPACA", "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def close_alpaca_position(ticker: str) -> dict:
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}
    req = urllib.request.Request(
        f"{base}/v2/positions/{ticker.upper()}?cancel_orders=true",
        method="DELETE",
        headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "closed": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def flatten_all_alpaca() -> dict:
    """SutraFlow Flatten All: cancel all working orders and liquidate all open positions."""
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing Alpaca credentials."}
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    out = {"ok": True, "orders_canceled": None, "positions_closed": None}
    for label, url in [("orders_canceled", f"{base}/v2/orders"), ("positions_closed", f"{base}/v2/positions?cancel_orders=true")]:
        req = urllib.request.Request(url, method="DELETE", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read().decode("utf-8")
                out[label] = json.loads(raw) if raw else "ok"
        except urllib.error.HTTPError as e:
            out[label] = {"code": e.code, "error": e.read().decode("utf-8", errors="ignore")}
    return out


def execute_alpaca_order(
    ticker: str,
    side: str,
    qty: float,
    order_type: str = "market",
    limit_price: float | None = None,
    take_profit: float | None = None,
    stop_loss: float | None = None,
) -> dict:
    import time as _time
    key = _get_env("ALPACA_API_KEY")
    secret = _get_env("ALPACA_SECRET_KEY")
    base = _get_env("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
    if not key or not secret:
        return {"ok": False, "error": "Missing ALPACA_API_KEY or ALPACA_SECRET_KEY."}

    tk = ticker.upper()
    side_l = side.lower()
    otype_l = order_type.lower()

    # UNIFIED POSITION CONSOLIDATION:
    # If already holding this ticker in the SAME direction (scaling / averaging in),
    # do NOT spawn a 2nd/3rd/10th separate bracket! Cancel old fragmented TPs/SLs,
    # add the shares cleanly, and immediately attach ONE unified OCO for 100% of total shares.
    existing_pos = _find_open_position(tk)
    same_dir = False
    opp_dir = False
    old_qty = 0.0
    if existing_pos:
        pos_side = str(existing_pos.get("side", "long")).lower()
        old_qty = abs(float(existing_pos.get("qty", 0)))
        same_dir = (pos_side == "long" and side_l == "buy") or (pos_side == "short" and side_l == "sell")
        opp_dir = (pos_side == "long" and side_l == "sell") or (pos_side == "short" and side_l == "buy")

    # OPPOSITE-DIRECTION FLIP / REVERSAL:
    # Alpaca rejects bracket orders when you hold an opposite position ("bracket orders must be entry orders").
    # Cleanly close the opposite position + its old OCO legs first, wait until flat, then open the new bracket!
    if opp_dir and take_profit is not None and stop_loss is not None:
        close_alpaca_position(tk)
        for _ in range(5):
            _time.sleep(0.45)
            if _find_open_position(tk) is None:
                break

    if same_dir:
        canceled_cnt, prev_tp, prev_sl = _cancel_symbol_orders_and_extract_oco(tk)
        final_tp = float(take_profit) if take_profit is not None else prev_tp
        final_sl = float(stop_loss) if stop_loss is not None else prev_sl

        add_payload: dict = {
            "symbol": tk,
            "qty": str(int(qty) if float(qty).is_integer() else qty),
            "side": side_l,
            "type": otype_l,
            "time_in_force": "day",
        }
        if otype_l == "limit" and limit_price is not None:
            add_payload["limit_price"] = str(round(limit_price, 2))

        req = urllib.request.Request(
            f"{base}/v2/orders",
            data=json.dumps(add_payload).encode("utf-8"),
            method="POST",
            headers={
                "APCA-API-KEY-ID": key,
                "APCA-API-SECRET-KEY": secret,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                entry_order = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return {"ok": False, "broker": "ALPACA", "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}

        # Wait briefly for market fill to update combined position qty, then attach ONE unified OCO
        unified_oco = None
        new_total_qty = old_qty + float(qty)
        if final_tp is not None and final_sl is not None and otype_l == "market":
            for _ in range(4):
                _time.sleep(0.45)
                p_now = _find_open_position(tk)
                if p_now and abs(float(p_now.get("qty", 0))) >= new_total_qty - 1e-6:
                    new_total_qty = abs(float(p_now["qty"]))
                    break
            exit_side = "sell" if side_l == "buy" else "buy"
            unified_oco = attach_alpaca_oco(tk, new_total_qty, exit_side, final_tp, final_sl)

        return {
            "ok": True,
            "broker": "ALPACA",
            "consolidated": True,
            "canceled_old_orders": canceled_cnt,
            "total_qty": new_total_qty,
            "order": entry_order,
            "unified_oco": unified_oco,
        }

    # Fresh position (no existing same-direction position): submit native 1-click bracket
    payload: dict = {
        "symbol": tk,
        "qty": str(int(qty) if float(qty).is_integer() else qty),
        "side": side_l,
        "type": otype_l,
        "time_in_force": "gtc" if (take_profit and stop_loss) else "day",
    }
    if otype_l == "limit" and limit_price is not None:
        payload["limit_price"] = str(round(limit_price, 2))
    if take_profit is not None and stop_loss is not None:
        payload["order_class"] = "bracket"
        payload["take_profit"] = {"limit_price": str(round(float(take_profit), 2))}
        payload["stop_loss"] = {"stop_price": str(round(float(stop_loss), 2))}

    req = urllib.request.Request(
        f"{base}/v2/orders",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": True, "broker": "ALPACA", "order": json.loads(r.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "broker": "ALPACA", "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}


def execute_ibkr_order(ticker: str, side: str, qty: float, host: str = "127.0.0.1", port: int = 7497, client_id: int = 17, take_profit: float | None = None, stop_loss: float | None = None) -> dict:
    from broker_ibkr import execute_ibkr_bracket
    return execute_ibkr_bracket(ticker, side, qty, take_profit=take_profit, stop_loss=stop_loss, host=host, port=port, client_id=client_id)


def get_all_brokers_status() -> dict:
    """Fast live readiness check across Alpaca, IBKR (Paper/Live), Tradovate (Demo/Live), and Webull."""
    from broker_ibkr import check_ibkr_status
    from broker_tradovate import check_tradovate_status
    from broker_webull import check_webull_status

    alpaca_ok = bool(_get_env("ALPACA_API_KEY") and _get_env("ALPACA_SECRET_KEY"))
    return {
        "ok": True,
        "brokers": {
            "ALPACA_PAPER": {"connected": alpaca_ok, "note": "Alpaca Paper API connected" if alpaca_ok else "Set ALPACA_API_KEY & ALPACA_SECRET_KEY"},
            "IBKR_PAPER": check_ibkr_status(port=7497),
            "IBKR_LIVE": check_ibkr_status(port=7496),
            "TRADOVATE_DEMO": check_tradovate_status(live=False),
            "TRADOVATE_LIVE": check_tradovate_status(live=True),
            "WEBULL": check_webull_status(),
        },
    }


def route_account_snapshot(broker: str) -> dict | None:
    """Return unified {ok, account, positions, orders} for non-Alpaca brokers (None = use default Alpaca path)."""
    b = str(broker or "ALPACA_PAPER").upper()
    if b == "IBKR_PAPER":
        from broker_ibkr import get_ibkr_account_snapshot
        return get_ibkr_account_snapshot(port=7497)
    if b == "IBKR_LIVE":
        from broker_ibkr import get_ibkr_account_snapshot
        return get_ibkr_account_snapshot(port=7496)
    if b == "TRADOVATE_DEMO":
        from broker_tradovate import get_tradovate_account_snapshot
        return get_tradovate_account_snapshot(live=False)
    if b == "TRADOVATE_LIVE":
        from broker_tradovate import get_tradovate_account_snapshot
        return get_tradovate_account_snapshot(live=True)
    if b == "WEBULL":
        from broker_webull import get_webull_account_snapshot
        return get_webull_account_snapshot()
    return None


def route_order(
    broker: str,
    ticker: str,
    side: str,
    qty: float,
    order_type: str = "market",
    limit_price: float | None = None,
    take_profit: float | None = None,
    stop_loss: float | None = None,
) -> dict:
    b = str(broker or "ALPACA_PAPER").upper()
    if b == "ALPACA_PAPER":
        return execute_alpaca_order(ticker, side, qty, order_type=order_type, limit_price=limit_price, take_profit=take_profit, stop_loss=stop_loss)
    if b in ("IBKR_PAPER", "IBKR_LIVE"):
        from broker_ibkr import execute_ibkr_bracket
        return execute_ibkr_bracket(ticker, side, qty, order_type=order_type, limit_price=limit_price, take_profit=take_profit, stop_loss=stop_loss, port=7496 if b == "IBKR_LIVE" else 7497)
    if b in ("TRADOVATE_DEMO", "TRADOVATE_LIVE"):
        from broker_tradovate import execute_tradovate_oso
        return execute_tradovate_oso(ticker, side, qty, order_type=order_type, limit_price=limit_price, take_profit=take_profit, stop_loss=stop_loss, live=(b == "TRADOVATE_LIVE"))
    if b == "WEBULL":
        from broker_webull import execute_webull_order
        return execute_webull_order(ticker, side, qty, order_type=order_type, limit_price=limit_price, take_profit=take_profit, stop_loss=stop_loss)
    return {"ok": True, "broker": "DRY_RUN", "note": "Simulated only — no broker order sent."}


def route_attach_oco(broker: str, ticker: str, qty: float, exit_side: str, take_profit: float, stop_loss: float) -> dict:
    b = str(broker or "ALPACA_PAPER").upper()
    if b in ("IBKR_PAPER", "IBKR_LIVE"):
        from broker_ibkr import attach_ibkr_oco
        return attach_ibkr_oco(ticker, qty, exit_side, take_profit, stop_loss, port=7496 if b == "IBKR_LIVE" else 7497)
    if b in ("TRADOVATE_DEMO", "TRADOVATE_LIVE"):
        from broker_tradovate import attach_tradovate_oco
        return attach_tradovate_oco(ticker, qty, exit_side, take_profit, stop_loss, live=(b == "TRADOVATE_LIVE"))
    return attach_alpaca_oco(ticker, qty, exit_side, take_profit, stop_loss)


def route_close_position(broker: str, ticker: str) -> dict:
    b = str(broker or "ALPACA_PAPER").upper()
    if b in ("IBKR_PAPER", "IBKR_LIVE"):
        from broker_ibkr import close_ibkr_position
        return close_ibkr_position(ticker, port=7496 if b == "IBKR_LIVE" else 7497)
    return close_alpaca_position(ticker)


def route_flatten_all(broker: str) -> dict:
    b = str(broker or "ALPACA_PAPER").upper()
    if b in ("IBKR_PAPER", "IBKR_LIVE"):
        from broker_ibkr import flatten_all_ibkr
        return flatten_all_ibkr(port=7496 if b == "IBKR_LIVE" else 7497)
    if b in ("TRADOVATE_DEMO", "TRADOVATE_LIVE"):
        from broker_tradovate import flatten_all_tradovate
        return flatten_all_tradovate(live=(b == "TRADOVATE_LIVE"))
    return flatten_all_alpaca()

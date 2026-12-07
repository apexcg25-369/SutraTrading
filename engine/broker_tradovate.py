"""
SutraFlow Tradovate Futures Adapter — Demo & Live REST API
Supports:
  - TRADOVATE_DEMO (https://demo.tradovateapi.com/v1)
  - TRADOVATE_LIVE (https://live.tradovateapi.com/v1)
Credentials (Windows User Env):
  - TRADOVATE_USER
  - TRADOVATE_PASS
  - TRADOVATE_CID
  - TRADOVATE_SEC
  - Optional: TRADOVATE_APP_ID (default 'SutraFlow'), TRADOVATE_DEVICE_ID
Features:
  - Cached access token authentication (/auth/accesstokenrequest)
  - Native Futures OSO Bracket Orders (/order/placeOSO: Entry + TP Limit + SL Stop)
  - Unified Account / Positions / Open Orders snapshot matching SutraFlow Cockpit schema
  - Position consolidation on scale-in & Flatten All
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

_TOKEN_CACHE: dict[str, tuple[float, str, dict]] = {}


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _base_url(live: bool) -> str:
    return "https://live.tradovateapi.com/v1" if live else "https://demo.tradovateapi.com/v1"


def check_tradovate_status(live: bool = False) -> dict:
    missing = [k for k in ("TRADOVATE_USER", "TRADOVATE_PASS", "TRADOVATE_CID", "TRADOVATE_SEC") if not _env(k)]
    env_lbl = "LIVE" if live else "DEMO"
    if missing:
        return {
            "ok": True,
            "connected": False,
            "mode": env_lbl,
            "missing_env": missing,
            "note": f"Set Windows User Env: {', '.join(missing)}",
        }
    tok = _get_token(live=live)
    if tok.get("ok"):
        return {
            "ok": True,
            "connected": True,
            "mode": env_lbl,
            "account_spec": tok.get("account_spec", ""),
            "note": f"Tradovate {env_lbl} authenticated ({tok.get('account_spec', '')})",
        }
    return {"ok": True, "connected": False, "mode": env_lbl, "note": tok.get("error", "Auth failed")}


def _tv_req(url: str, token: str | None = None, payload: dict | None = None, method: str | None = None) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode("utf-8")
            return {"ok": True, "data": json.loads(raw) if raw else {}}
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": e.code, "error": e.read().decode("utf-8", errors="ignore")}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _get_token(live: bool = False) -> dict:
    cache_key = "LIVE" if live else "DEMO"
    now = time.time()
    if cache_key in _TOKEN_CACHE and _TOKEN_CACHE[cache_key][0] > now + 60:
        _, tok, meta = _TOKEN_CACHE[cache_key]
        return {"ok": True, "token": tok, **meta}

    user, pwd, cid, sec = _env("TRADOVATE_USER"), _env("TRADOVATE_PASS"), _env("TRADOVATE_CID"), _env("TRADOVATE_SEC")
    if not all((user, pwd, cid, sec)):
        return {"ok": False, "error": "Missing TRADOVATE_USER / TRADOVATE_PASS / TRADOVATE_CID / TRADOVATE_SEC in Windows User Env."}

    base = _base_url(live)
    body = {
        "name": user,
        "password": pwd,
        "appId": _env("TRADOVATE_APP_ID", "SutraFlow"),
        "appVersion": "2.5",
        "cid": int(cid) if cid.isdigit() else cid,
        "sec": sec,
        "deviceId": _env("TRADOVATE_DEVICE_ID", "sutraflow-cockpit-pc"),
    }
    res = _tv_req(f"{base}/auth/accesstokenrequest", payload=body)
    if not res.get("ok"):
        return res
    d = res["data"]
    tok = d.get("accessToken")
    if not tok:
        return {"ok": False, "error": d.get("errorText") or f"Tradovate auth failed: {d}"}

    # Fetch default trading account
    accs = _tv_req(f"{base}/account/list", token=tok)
    acct_id = None
    acct_spec = ""
    if accs.get("ok") and isinstance(accs["data"], list) and accs["data"]:
        acct_id = accs["data"][0].get("id")
        acct_spec = accs["data"][0].get("name", "")
    meta = {"account_id": acct_id, "account_spec": acct_spec}
    _TOKEN_CACHE[cache_key] = (now + 3000, tok, meta)
    return {"ok": True, "token": tok, **meta}


def get_tradovate_account_snapshot(live: bool = False) -> dict:
    auth = _get_token(live=live)
    if not auth.get("ok"):
        return {"ok": False, "broker": "TRADOVATE", "error": auth.get("error")}
    tok = auth["token"]
    acct_id = auth.get("account_id")
    base = _base_url(live)

    bal = _tv_req(f"{base}/cashBalance/getcashbalancesnapshot", token=tok, payload={"accountId": acct_id}) if acct_id else {}
    bd = bal.get("data", {}) if bal.get("ok") else {}
    equity = float(bd.get("totalCashValue") or bd.get("netLiq") or 0)
    open_pl = float(bd.get("openPnL") or 0)

    pos_r = _tv_req(f"{base}/position/list", token=tok)
    ord_r = _tv_req(f"{base}/order/list", token=tok)

    positions = []
    for p in (pos_r.get("data") or []) if pos_r.get("ok") else []:
        net = float(p.get("netPos") or 0)
        if net == 0:
            continue
        positions.append({
            "symbol": str(p.get("contractId", "")),
            "qty": str(int(net) if net.is_integer() else net),
            "side": "long" if net > 0 else "short",
            "avg_entry_price": str(p.get("netPrice") or 0),
            "current_price": str(p.get("netPrice") or 0),
            "unrealized_pl": "0.00",
            "unrealized_plpc": "0.00",
        })

    orders = []
    for o in (ord_r.get("data") or []) if ord_r.get("ok") else []:
        if o.get("ordStatus") not in ("Working", "Accepted", "PendingNew"):
            continue
        orders.append({
            "id": str(o.get("id")),
            "symbol": str(o.get("contractId", "")),
            "side": str(o.get("action", "")).lower(),
            "qty": str(o.get("orderQty") or 0),
            "type": str(o.get("ordType") or "").lower(),
            "status": str(o.get("ordStatus") or "").lower(),
            "limit_price": str(o.get("price")) if o.get("price") else None,
            "stop_price": str(o.get("stopPrice")) if o.get("stopPrice") else None,
            "created_at": str(o.get("timestamp") or ""),
        })

    return {
        "ok": True,
        "broker": "TRADOVATE_LIVE" if live else "TRADOVATE_DEMO",
        "account": {
            "equity": str(round(equity, 2)),
            "last_equity": str(round(equity - open_pl, 2)),
            "cash": str(round(equity, 2)),
            "buying_power": str(round(equity, 2)),
            "status": "ACTIVE",
        },
        "positions": positions,
        "orders": orders,
    }


def execute_tradovate_oso(
    symbol: str,
    side: str,
    qty: float,
    order_type: str = "Market",
    limit_price: float | None = None,
    take_profit: float | None = None,
    stop_loss: float | None = None,
    live: bool = False,
) -> dict:
    """Place a Futures order or native OSO Bracket (/order/placeOSO) on Tradovate."""
    auth = _get_token(live=live)
    if not auth.get("ok"):
        return {"ok": False, "broker": "TRADOVATE", "error": auth.get("error")}
    tok = auth["token"]
    base = _base_url(live)
    action = "Buy" if side.upper() == "BUY" else "Sell"
    exit_action = "Sell" if action == "Buy" else "Buy"
    otype = "Limit" if order_type.lower() == "limit" else "Market"

    if take_profit is not None and stop_loss is not None:
        payload = {
            "accountSpec": auth.get("account_spec", ""),
            "accountId": auth.get("account_id"),
            "action": action,
            "symbol": symbol.upper(),
            "orderQty": int(qty),
            "orderType": otype,
            "isAutomated": True,
            "bracket1": {
                "action": exit_action,
                "orderType": "Limit",
                "price": round(float(take_profit), 2),
                "timeInForce": "GTC",
            },
            "bracket2": {
                "action": exit_action,
                "orderType": "Stop",
                "stopPrice": round(float(stop_loss), 2),
                "timeInForce": "GTC",
            },
        }
        if otype == "Limit" and limit_price:
            payload["price"] = round(float(limit_price), 2)
        res = _tv_req(f"{base}/order/placeOSO", token=tok, payload=payload)
        return {"ok": res.get("ok", False), "broker": "TRADOVATE_LIVE" if live else "TRADOVATE_DEMO", "order": res.get("data"), "error": res.get("error")}

    payload = {
        "accountSpec": auth.get("account_spec", ""),
        "accountId": auth.get("account_id"),
        "action": action,
        "symbol": symbol.upper(),
        "orderQty": int(qty),
        "orderType": otype,
        "isAutomated": True,
    }
    if otype == "Limit" and limit_price:
        payload["price"] = round(float(limit_price), 2)
    res = _tv_req(f"{base}/order/placeorder", token=tok, payload=payload)
    return {"ok": res.get("ok", False), "broker": "TRADOVATE_LIVE" if live else "TRADOVATE_DEMO", "order": res.get("data"), "error": res.get("error")}


def attach_tradovate_oco(symbol: str, qty: float, exit_side: str, take_profit: float, stop_loss: float, live: bool = False) -> dict:
    auth = _get_token(live=live)
    if not auth.get("ok"):
        return {"ok": False, "broker": "TRADOVATE", "error": auth.get("error")}
    tok = auth["token"]
    base = _base_url(live)
    action = "Sell" if exit_side.lower() == "sell" else "Buy"
    payload = {
        "accountSpec": auth.get("account_spec", ""),
        "accountId": auth.get("account_id"),
        "action": action,
        "symbol": symbol.upper(),
        "orderQty": int(qty),
        "orderType": "Limit",
        "price": round(float(take_profit), 2),
        "timeInForce": "GTC",
        "isAutomated": True,
        "other": {
            "action": action,
            "orderType": "Stop",
            "stopPrice": round(float(stop_loss), 2),
            "timeInForce": "GTC",
        },
    }
    res = _tv_req(f"{base}/order/placeOCO", token=tok, payload=payload)
    return {"ok": res.get("ok", False), "broker": "TRADOVATE_LIVE" if live else "TRADOVATE_DEMO", "order": res.get("data"), "error": res.get("error")}


def flatten_all_tradovate(live: bool = False) -> dict:
    auth = _get_token(live=live)
    if not auth.get("ok"):
        return {"ok": False, "broker": "TRADOVATE", "error": auth.get("error")}
    tok = auth["token"]
    base = _base_url(live)
    acct_id = auth.get("account_id")
    pos_r = _tv_req(f"{base}/position/list", token=tok)
    closed = []
    for p in (pos_r.get("data") or []) if pos_r.get("ok") else []:
        if float(p.get("netPos") or 0) != 0:
            _tv_req(f"{base}/order/liquidateposition", token=tok, payload={"accountId": acct_id, "contractId": p["contractId"], "admin": False})
            closed.append(p["contractId"])
    return {"ok": True, "broker": "TRADOVATE_LIVE" if live else "TRADOVATE_DEMO", "liquidated": closed}

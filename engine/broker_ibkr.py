"""
SutraFlow Interactive Brokers (IBKR) Adapter — TWS / IB Gateway
Supports:
  - IBKR_PAPER (127.0.0.1:7497)
  - IBKR_LIVE  (127.0.0.1:7496)
Uses ib_async (Python 3.13 native) with automatic fallback to ib_insync.
Features:
  - Fast TCP socket probe (<150ms) so UI never hangs when TWS/Gateway is closed
  - Native IBKR Bracket Orders (Parent + linked OCA Take Profit + Stop Loss)
  - Single-Position OCO Consolidation (wipes fragmented legs on scale-in / OCO update)
  - Unified Account / Positions / Orders snapshot matching SutraFlow Cockpit schema
"""

from __future__ import annotations

import socket
import time


def _import_ib():
    try:
        import ib_async as ib_mod  # type: ignore
        return ib_mod
    except ImportError:
        try:
            import ib_insync as ib_mod  # type: ignore
            return ib_mod
        except ImportError:
            return None


def _tcp_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def check_ibkr_status(host: str = "127.0.0.1", port: int = 7497) -> dict:
    ib_mod = _import_ib()
    lib_ok = ib_mod is not None
    port_open = _tcp_open(host, port)
    if lib_ok and port_open:
        return {
            "ok": True,
            "connected": True,
            "lib": ib_mod.__name__,
            "endpoint": f"{host}:{port}",
            "note": f"TWS/Gateway socket OPEN on {host}:{port}",
        }
    reasons = []
    if not lib_ok:
        reasons.append("pip install ib_async required")
    if not port_open:
        reasons.append(f"Open IBKR TWS/Gateway & enable API socket on port {port}")
    return {
        "ok": True,
        "connected": False,
        "lib": ib_mod.__name__ if ib_mod else None,
        "endpoint": f"{host}:{port}",
        "note": "; ".join(reasons),
    }


def _connect(host: str, port: int, client_id: int):
    ib_mod = _import_ib()
    if ib_mod is None:
        return None, None, "ib_async / ib_insync not installed. Run: pip install ib_async"
    if not _tcp_open(host, port):
        return None, None, f"IBKR TWS/Gateway not listening on {host}:{port}. Open TWS -> Global Config -> API -> Enable ActiveX and Socket Clients."
    ib = ib_mod.IB()
    try:
        ib.connect(host, port, clientId=client_id, timeout=4)
        return ib_mod, ib, None
    except Exception as e:
        return None, None, f"IBKR connect failed on {host}:{port}: {e}"


def _cancel_open_orders_for_symbol(ib, symbol: str) -> tuple[int, float | None, float | None]:
    tk = symbol.upper()
    canceled = 0
    prev_tp = None
    prev_sl = None
    for tr in ib.openTrades():
        if tr.contract.symbol.upper() != tk:
            continue
        o = tr.order
        if o.orderType == "LMT" and o.lmtPrice and prev_tp is None:
            prev_tp = float(o.lmtPrice)
        if o.orderType in ("STP", "STP LMT") and o.auxPrice and prev_sl is None:
            prev_sl = float(o.auxPrice)
        ib.cancelOrder(o)
        canceled += 1
    if canceled:
        ib.sleep(0.4)
    return canceled, prev_tp, prev_sl


def get_ibkr_account_snapshot(host: str = "127.0.0.1", port: int = 7497, client_id: int = 21) -> dict:
    ib_mod, ib, err = _connect(host, port, client_id)
    if err:
        return {"ok": False, "broker": "IBKR", "error": err}
    try:
        summary = ib.accountSummary()
        vals = {s.tag: s.value for s in summary if s.currency in ("USD", "BASE", "")}
        equity = float(vals.get("NetLiquidation", 0) or 0)
        cash = float(vals.get("TotalCashValue", 0) or 0)
        bp = float(vals.get("BuyingPower", 0) or 0)

        positions = []
        for p in ib.portfolio():
            qty = float(p.position)
            if qty == 0:
                continue
            avg_cost = float(p.averageCost)
            mkt_px = float(p.marketPrice)
            upl = float(p.unrealizedPNL)
            cost_basis = abs(qty * avg_cost) or 1.0
            positions.append({
                "symbol": p.contract.symbol.upper(),
                "qty": str(int(qty) if qty.is_integer() else qty),
                "side": "long" if qty > 0 else "short",
                "avg_entry_price": str(round(avg_cost, 4)),
                "current_price": str(round(mkt_px, 4)),
                "unrealized_pl": str(round(upl, 2)),
                "unrealized_plpc": str(round(upl / cost_basis, 4)),
                "market_value": str(round(float(p.marketValue), 2)),
            })

        orders = []
        for tr in ib.openTrades():
            o = tr.order
            st = tr.orderStatus
            orders.append({
                "id": str(o.orderId),
                "symbol": tr.contract.symbol.upper(),
                "side": "buy" if o.action.upper() == "BUY" else "sell",
                "qty": str(o.totalQuantity),
                "type": o.orderType.lower(),
                "status": st.status.lower(),
                "limit_price": str(o.lmtPrice) if o.lmtPrice and o.lmtPrice < 1e9 else None,
                "stop_price": str(o.auxPrice) if o.auxPrice and o.auxPrice < 1e9 else None,
                "oca_group": o.ocaGroup or "",
                "created_at": "",
            })

        return {
            "ok": True,
            "broker": f"IBKR:{port}",
            "account": {
                "equity": str(round(equity, 2)),
                "last_equity": str(round(equity, 2)),
                "cash": str(round(cash, 2)),
                "buying_power": str(round(bp, 2)),
                "status": "ACTIVE",
            },
            "positions": positions,
            "orders": orders,
        }
    except Exception as e:
        return {"ok": False, "broker": "IBKR", "error": str(e)}
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass


def attach_ibkr_oco(
    ticker: str,
    qty: float,
    exit_side: str,
    take_profit: float,
    stop_loss: float,
    host: str = "127.0.0.1",
    port: int = 7497,
    client_id: int = 22,
) -> dict:
    """Cancel old open orders on ticker and attach ONE unified OCA TP + SL pair for 100% of open position."""
    ib_mod, ib, err = _connect(host, port, client_id)
    if err:
        return {"ok": False, "broker": "IBKR", "error": err}
    try:
        tk = ticker.upper()
        contract = ib_mod.Stock(tk, "SMART", "USD")
        ib.qualifyContracts(contract)

        canceled, _, _ = _cancel_open_orders_for_symbol(ib, tk)

        # Lock to full combined position qty if held
        final_qty = float(qty)
        final_action = exit_side.upper()
        for p in ib.positions():
            if p.contract.symbol.upper() == tk and float(p.position) != 0:
                final_qty = abs(float(p.position))
                final_action = "SELL" if float(p.position) > 0 else "BUY"
                break

        oca_group = f"SF_OCO_{tk}_{int(time.time())}"
        tp_ord = ib_mod.LimitOrder(final_action, final_qty, round(float(take_profit), 2), tif="GTC")
        tp_ord.ocaGroup = oca_group
        tp_ord.ocaType = 1  # Cancel remaining on fill
        tp_ord.transmit = False

        sl_ord = ib_mod.StopOrder(final_action, final_qty, round(float(stop_loss), 2), tif="GTC")
        sl_ord.ocaGroup = oca_group
        sl_ord.ocaType = 1
        sl_ord.transmit = True

        tr_tp = ib.placeOrder(contract, tp_ord)
        tr_sl = ib.placeOrder(contract, sl_ord)
        ib.sleep(0.6)
        return {
            "ok": True,
            "broker": f"IBKR:{port}",
            "oca_group": oca_group,
            "consolidated_canceled": canceled,
            "total_qty": final_qty,
            "tp_order_id": tr_tp.order.orderId,
            "sl_order_id": tr_sl.order.orderId,
        }
    except Exception as e:
        return {"ok": False, "broker": "IBKR", "error": str(e)}
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass


def execute_ibkr_bracket(
    ticker: str,
    side: str,
    qty: float,
    order_type: str = "market",
    limit_price: float | None = None,
    take_profit: float | None = None,
    stop_loss: float | None = None,
    host: str = "127.0.0.1",
    port: int = 7497,
    client_id: int = 17,
) -> dict:
    """Execute native IBKR Bracket Order (or consolidate into 1 unified OCA if scaling into an open position)."""
    ib_mod, ib, err = _connect(host, port, client_id)
    if err:
        return {"ok": False, "broker": "IBKR", "error": err}
    try:
        tk = ticker.upper()
        action = side.upper()
        exit_action = "SELL" if action == "BUY" else "BUY"
        contract = ib_mod.Stock(tk, "SMART", "USD")
        ib.qualifyContracts(contract)

        # Check for existing same-direction position -> consolidate into ONE unified OCO
        old_qty = 0.0
        same_dir = False
        for p in ib.positions():
            if p.contract.symbol.upper() == tk and float(p.position) != 0:
                pos_q = float(p.position)
                old_qty = abs(pos_q)
                same_dir = (pos_q > 0 and action == "BUY") or (pos_q < 0 and action == "SELL")
                break

        if same_dir:
            canceled, prev_tp, prev_sl = _cancel_open_orders_for_symbol(ib, tk)
            final_tp = float(take_profit) if take_profit is not None else prev_tp
            final_sl = float(stop_loss) if stop_loss is not None else prev_sl
            entry = (
                ib_mod.LimitOrder(action, qty, round(float(limit_price), 2))
                if order_type.lower() == "limit" and limit_price
                else ib_mod.MarketOrder(action, qty)
            )
            tr = ib.placeOrder(contract, entry)
            ib.sleep(0.8)
            total_qty = old_qty + float(qty)
            oca_res = None
            if final_tp and final_sl:
                oca_group = f"SF_OCO_{tk}_{int(time.time())}"
                tp_ord = ib_mod.LimitOrder(exit_action, total_qty, round(final_tp, 2), tif="GTC")
                tp_ord.ocaGroup = oca_group
                tp_ord.ocaType = 1
                tp_ord.transmit = False
                sl_ord = ib_mod.StopOrder(exit_action, total_qty, round(final_sl, 2), tif="GTC")
                sl_ord.ocaGroup = oca_group
                sl_ord.ocaType = 1
                sl_ord.transmit = True
                ib.placeOrder(contract, tp_ord)
                ib.placeOrder(contract, sl_ord)
                ib.sleep(0.5)
                oca_res = {"oca_group": oca_group, "tp": final_tp, "sl": final_sl, "total_qty": total_qty}
            return {
                "ok": True,
                "broker": f"IBKR:{port}",
                "consolidated": True,
                "canceled_old_orders": canceled,
                "order_id": tr.order.orderId,
                "status": tr.orderStatus.status,
                "unified_oco": oca_res,
            }

        # Fresh trade: native IBKR Bracket (Parent + linked TP + SL)
        if take_profit is not None and stop_loss is not None:
            parent_id = ib.client.getReqId()
            parent = (
                ib_mod.LimitOrder(action, qty, round(float(limit_price), 2), orderId=parent_id, transmit=False)
                if order_type.lower() == "limit" and limit_price
                else ib_mod.MarketOrder(action, qty, orderId=parent_id, transmit=False)
            )
            tp_ord = ib_mod.LimitOrder(
                exit_action, qty, round(float(take_profit), 2),
                orderId=ib.client.getReqId(), parentId=parent_id, tif="GTC", transmit=False,
            )
            sl_ord = ib_mod.StopOrder(
                exit_action, qty, round(float(stop_loss), 2),
                orderId=ib.client.getReqId(), parentId=parent_id, tif="GTC", transmit=True,
            )
            tr_p = ib.placeOrder(contract, parent)
            ib.placeOrder(contract, tp_ord)
            ib.placeOrder(contract, sl_ord)
            ib.sleep(0.8)
            return {
                "ok": True,
                "broker": f"IBKR:{port}",
                "order_class": "bracket",
                "order_id": tr_p.order.orderId,
                "status": tr_p.orderStatus.status,
                "tp": round(float(take_profit), 2),
                "sl": round(float(stop_loss), 2),
            }

        # Simple standalone order
        ord_obj = (
            ib_mod.LimitOrder(action, qty, round(float(limit_price), 2))
            if order_type.lower() == "limit" and limit_price
            else ib_mod.MarketOrder(action, qty)
        )
        tr = ib.placeOrder(contract, ord_obj)
        ib.sleep(0.8)
        return {"ok": True, "broker": f"IBKR:{port}", "order_id": tr.order.orderId, "status": tr.orderStatus.status}
    except Exception as e:
        return {"ok": False, "broker": "IBKR", "error": str(e)}
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass


def close_ibkr_position(ticker: str, host: str = "127.0.0.1", port: int = 7497, client_id: int = 23) -> dict:
    ib_mod, ib, err = _connect(host, port, client_id)
    if err:
        return {"ok": False, "broker": "IBKR", "error": err}
    try:
        tk = ticker.upper()
        _cancel_open_orders_for_symbol(ib, tk)
        for p in ib.positions():
            if p.contract.symbol.upper() == tk and float(p.position) != 0:
                q = float(p.position)
                act = "SELL" if q > 0 else "BUY"
                contract = ib_mod.Stock(tk, "SMART", "USD")
                ib.qualifyContracts(contract)
                tr = ib.placeOrder(contract, ib_mod.MarketOrder(act, abs(q)))
                ib.sleep(0.6)
                return {"ok": True, "broker": f"IBKR:{port}", "closed": tk, "order_id": tr.order.orderId}
        return {"ok": False, "broker": f"IBKR:{port}", "error": f"No open IBKR position for {tk}"}
    except Exception as e:
        return {"ok": False, "broker": "IBKR", "error": str(e)}
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass


def flatten_all_ibkr(host: str = "127.0.0.1", port: int = 7497, client_id: int = 24) -> dict:
    ib_mod, ib, err = _connect(host, port, client_id)
    if err:
        return {"ok": False, "broker": "IBKR", "error": err}
    try:
        ib.reqGlobalCancel()
        ib.sleep(0.5)
        closed = []
        for p in ib.positions():
            q = float(p.position)
            if q == 0:
                continue
            act = "SELL" if q > 0 else "BUY"
            c = ib_mod.Stock(p.contract.symbol.upper(), "SMART", "USD")
            ib.qualifyContracts(c)
            ib.placeOrder(c, ib_mod.MarketOrder(act, abs(q)))
            closed.append(p.contract.symbol.upper())
        ib.sleep(0.6)
        return {"ok": True, "broker": f"IBKR:{port}", "positions_closed": closed}
    except Exception as e:
        return {"ok": False, "broker": "IBKR", "error": str(e)}
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass

"""
SutraFlow Trade Journal & Performance Analytics Engine
Pairs filled Alpaca Paper executions (FIFO) into round-trip trades and computes:
Win Rate %, Realized P&L, Profit Factor, Avg Win, Avg Loss, Best/Worst Trade,
plus 1-click Markdown Report export to 01_TRADING/logs/.
"""

import os
from collections import defaultdict, deque
from datetime import datetime

from broker_bridge import get_alpaca_orders

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)


def compute_trade_journal(limit: int = 100) -> dict:
    res = get_alpaca_orders(limit=limit, status="closed")
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "Could not fetch Alpaca orders")}

    # Flatten filled parent & leg orders chronologically (oldest first for FIFO matching)
    fills = []
    for o in res.get("orders", []):
        if o.get("status") == "filled" and o.get("filled_avg_price"):
            fills.append(o)
        for leg in (o.get("legs") or []):
            if leg.get("status") == "filled" and leg.get("filled_avg_price"):
                fills.append(leg)

    # Deduplicate by order id and sort oldest -> newest
    seen = {}
    for f in fills:
        seen[f["id"]] = f
    ordered = sorted(seen.values(), key=lambda x: x.get("filled_at") or x.get("submitted_at") or "")

    # FIFO lot matching per symbol
    open_lots: dict[str, deque] = defaultdict(deque)
    closed_trades = []

    for f in ordered:
        sym = f.get("symbol", "")
        side = str(f.get("side", "")).lower()
        qty = float(f.get("filled_qty") or f.get("qty") or 0)
        px = float(f.get("filled_avg_price") or 0)
        ts = (f.get("filled_at") or f.get("submitted_at") or "")[:19].replace("T", " ")
        if not sym or qty <= 0 or px <= 0:
            continue

        lots = open_lots[sym]
        if side == "buy":
            # Close any open short lots first
            while qty > 0 and lots and lots[0]["side"] == "short":
                lot = lots[0]
                m = min(qty, lot["qty"])
                pnl = round((lot["price"] - px) * m, 2)
                closed_trades.append({
                    "symbol": sym, "dir": "SHORT", "qty": round(m, 4),
                    "entry": lot["price"], "exit": px, "pnl": pnl,
                    "ret_pct": round(((lot["price"] - px) / lot["price"]) * 100, 2),
                    "closed_at": ts,
                })
                lot["qty"] -= m
                qty -= m
                if lot["qty"] <= 1e-6:
                    lots.popleft()
            if qty > 0:
                lots.append({"side": "long", "qty": qty, "price": px, "opened_at": ts})
        elif side == "sell":
            # Close any open long lots first
            while qty > 0 and lots and lots[0]["side"] == "long":
                lot = lots[0]
                m = min(qty, lot["qty"])
                pnl = round((px - lot["price"]) * m, 2)
                closed_trades.append({
                    "symbol": sym, "dir": "LONG", "qty": round(m, 4),
                    "entry": lot["price"], "exit": px, "pnl": pnl,
                    "ret_pct": round(((px - lot["price"]) / lot["price"]) * 100, 2),
                    "closed_at": ts,
                })
                lot["qty"] -= m
                qty -= m
                if lot["qty"] <= 1e-6:
                    lots.popleft()
            if qty > 0:
                lots.append({"side": "short", "qty": qty, "price": px, "opened_at": ts})

    wins = [t for t in closed_trades if t["pnl"] > 0]
    losses = [t for t in closed_trades if t["pnl"] < 0]
    total = len(closed_trades)
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    net_pnl = round(sum(t["pnl"] for t in closed_trades), 2)
    win_rate = round((len(wins) / total) * 100, 1) if total > 0 else 0.0
    avg_win = round(gross_win / len(wins), 2) if wins else 0.0
    avg_loss = round(-gross_loss / len(losses), 2) if losses else 0.0
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)

    closed_trades.reverse()  # newest first for UI
    return {
        "ok": True,
        "total_fills": len(ordered),
        "closed_count": total,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": win_rate,
        "net_pnl": net_pnl,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "profit_factor": profit_factor,
        "trades": closed_trades[:30],
    }


def export_journal_markdown() -> dict:
    j = compute_trade_journal(limit=200)
    if not j.get("ok"):
        return j
    stamp = datetime.now().strftime("%m.%d.%Y_%H%M")
    path = os.path.join(LOGS_DIR, f"TRADE_JOURNAL_REPORT_{stamp}.md")
    lines = [
        f"# SutraFlow Trade Journal & Performance Report ({datetime.now().strftime('%Y-%m-%d %H:%M')})",
        "",
        "## Performance Summary",
        f"- **Closed Round-Trip Trades:** {j['closed_count']} ({j['wins']}W / {j['losses']}L)",
        f"- **Win Rate:** {j['win_rate_pct']}%",
        f"- **Net Realized P&L:** ${j['net_pnl']:,.2f}",
        f"- **Profit Factor:** {j['profit_factor']}",
        f"- **Avg Win / Avg Loss:** ${j['avg_win']:,.2f} / ${j['avg_loss']:,.2f}",
        "",
        "## Closed Trades (Newest First)",
        "| Closed At | Symbol | Side | Qty | Entry | Exit | P&L ($) | Return % |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for t in j["trades"]:
        lines.append(
            f"| {t['closed_at']} | {t['symbol']} | {t['dir']} | {t['qty']} | ${t['entry']:.2f} | ${t['exit']:.2f} | ${t['pnl']:+,.2f} | {t['ret_pct']:+.2f}% |"
        )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"ok": True, "path": path, "summary": j}

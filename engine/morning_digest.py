"""
SutraFlow v2.9 Morning Digest Dispatcher (06:00 PT)
Compiles yesterday's FIFO journal, overnight research loop summary, and
pre-market / prior-close breadth & GEX context; dispatches via alert_dispatcher.py
(ntfy.sh / Telegram) with SQLite deduplication.

Usage:
  python engine/morning_digest.py --dry-run
  python engine/morning_digest.py --hours 24
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime

from alert_dispatcher import _mark_alerted, _was_alerted, send_ntfy_push, send_telegram_alert
from research_store import get_overnight_summary

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHLIST_STATE_PATH = os.path.join(BASE_DIR, "cache", "watchlist_state.json")


def _get_journal_block() -> str:
    try:
        from trade_journal import compute_trade_journal  # type: ignore

        j = compute_trade_journal(limit=100)
        if not j.get("ok"):
            return f"Unavailable ({j.get('error', 'broker not connected')})"
        s = j.get("summary") or j
        return (
            f"Closed Trades: {s.get('closed_count', 0)} | Win Rate: {s.get('win_rate_pct', 0)}%\n"
            f"Net P&L: ${s.get('net_pnl', 0):,.2f} | Profit Factor: {s.get('profit_factor', 0)}\n"
            f"Avg Win: ${s.get('avg_win', 0):,.2f} | Avg Loss: ${s.get('avg_loss', 0):,.2f}"
        )
    except Exception as exc:
        return f"Unavailable ({exc})"


def _get_market_context_block() -> str:
    breadth_line = "Unavailable (pre-market / prior close)"
    gex_line = "Unavailable"
    try:
        from sector_breadth import get_sector_breadth  # type: ignore

        b = get_sector_breadth()
        if b.get("ok"):
            gc = b.get("green_count", 0)
            ts = b.get("total_sectors", 11)
            breadth_line = (
                f"{b.get('regime', 'N/A')} ({gc}/{ts} sectors green | "
                f"SPY {b.get('spy_pct', 0):+.2f}% / QQQ {b.get('qqq_pct', 0):+.2f}% / SMH {b.get('smh_pct', 0):+.2f}%) "
                f"[pre-market / prior close]"
            )
    except Exception:
        pass
    try:
        from gex_engine import get_gex_profile  # type: ignore

        spy = get_gex_profile("SPY")
        qqq = get_gex_profile("QQQ")
        sc = spy.get("call_wall", "N/A") if spy.get("ok") else "N/A"
        sp = spy.get("put_wall", "N/A") if spy.get("ok") else "N/A"
        qc = qqq.get("call_wall", "N/A") if qqq.get("ok") else "N/A"
        qp = qqq.get("put_wall", "N/A") if qqq.get("ok") else "N/A"
        gex_line = f"SPY {sc}/{sp} | QQQ {qc}/{qp} [prior close]"
    except Exception:
        pass
    return f"Sector Breadth: {breadth_line}\nKey GEX Walls: {gex_line}"


def _get_watchlist_gating_block() -> str:
    if not os.path.exists(WATCHLIST_STATE_PATH):
        return "Not generated yet (run engine/research_loop.py)"
    try:
        with open(WATCHLIST_STATE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        syms = data.get("symbols") or {}
        full_auto = [s for s, v in syms.items() if v.get("mode") == "FULL_AUTO"]
        approval = [s for s, v in syms.items() if v.get("mode") == "SEEK_APPROVAL"]
        paused = [s for s, v in syms.items() if v.get("mode") == "PAUSED"]
        return (
            f"FULL_AUTO: {', '.join(full_auto) if full_auto else 'None'}\n"
            f"SEEK_APPROVAL: {', '.join(approval) if approval else 'None'}\n"
            f"PAUSED: {', '.join(paused) if paused else 'None'}"
        )
    except Exception as exc:
        return f"Unavailable ({exc})"


def build_digest_text(hours: int = 24) -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    rs = get_overnight_summary(hours=hours)
    top = rs.get("top_candidate")
    if top:
        top_line = (
            f"{top['bot_or_hypothesis']} on {top['symbol']} ({top['timeframe']}) — "
            f"PF {top['oos_profit_factor']:.2f}, Exp {top['oos_expectancy']:+.3f}%, DD {top['oos_max_dd']:.1f}%"
        )
    else:
        top_line = "None (no ticker passed OOS PF >= 1.50 gate)"

    return (
        f"SUTRAFLOW DESK — MORNING DIGEST ({now_str})\n\n"
        f"[YESTERDAY'S JOURNAL — FIFO]\n"
        f"{_get_journal_block()}\n\n"
        f"[OVERNIGHT RESEARCH LOOP ({rs['backend']})]\n"
        f"Experiments Run: {rs['total']}\n"
        f"Rejected: {rs['rejected']} | Audit Flagged: {rs['flagged']}\n"
        f"New Candidates (OOS PF >= 1.5): {rs['candidates']}\n"
        f"Top Candidate: {top_line}\n\n"
        f"[TODAY'S WATCHLIST GATING]\n"
        f"{_get_watchlist_gating_block()}\n\n"
        f"[MARKET CONTEXT]\n"
        f"{_get_market_context_block()}"
    )


def dispatch_digest(hours: int = 24, dry_run: bool = False) -> dict:
    msg = build_digest_text(hours=hours)
    if dry_run:
        return {"ok": True, "dry_run": True, "message": msg}

    dedupe_key = f"morning_digest:{date.today().isoformat()}"
    if _was_alerted(dedupe_key):
        return {"ok": True, "skipped": True, "reason": "Digest already sent today."}

    title = f"SutraFlow Morning Digest ({date.today().isoformat()})"
    res = send_ntfy_push(title, msg, priority="default")
    if not res.get("ok"):
        res = send_telegram_alert(f"*{title}*\n```\n{msg}\n```")
    if res.get("ok"):
        _mark_alerted(dedupe_key)
    return {**res, "message": msg}


def main() -> None:
    parser = argparse.ArgumentParser(description="SutraFlow v2.9 Morning Digest")
    parser.add_argument("--hours", type=int, default=24, help="Lookback window for research summary")
    parser.add_argument("--dry-run", action="store_true", help="Print digest without sending push alert")
    args = parser.parse_args()

    out = dispatch_digest(hours=args.hours, dry_run=args.dry_run)
    print(out.get("message", ""))
    if not args.dry_run:
        print(f"\n[STATUS] { {k: v for k, v in out.items() if k != 'message'} }")


if __name__ == "__main__":
    main()

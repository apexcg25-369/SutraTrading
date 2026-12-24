"""
SutraFlow v2.9 Nightly Quantitative Research Loop (Air-Gapped)

ISOLATION GUARANTEE:
- Strictly READ-ONLY access to cache/market_cache.db (SQLite URI mode=ro).
- Writes ALL trials (CANDIDATE, REJECTED, AUDIT_FLAGGED) to research_store.py.
- NEVER imports broker_bridge, auto_trader, or live execution modules.
- Deterministic Python math handles VWAP, session filter, rolling walk-forward,
  parameter-cliff stability, friction, and 70/30 OOS splits.
- Emits cache/watchlist_state.json (FULL_AUTO | SEEK_APPROVAL | PAUSED) so the
  desk knows which symbols earned autonomy.

Usage:
  python engine/research_loop.py --dry-run
  python engine/research_loop.py --symbols NVDA,AMD,AVGO,MRVL,SITM,SPY,QQQ,META --bps 5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any

from research_store import get_backend_info, log_experiment, next_trial_number

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
MARKET_DB = os.path.join(CACHE_DIR, "market_cache.db")
WATCHLIST_STATE_PATH = os.path.join(CACHE_DIR, "watchlist_state.json")

DEFAULT_WATCHLIST = ["NVDA", "AMD", "AVGO", "MRVL", "SITM", "SPY", "QQQ", "META"]

# Validation Gate (Anti-Overfitting Criteria)
OOS_RATIO = 0.30
MIN_OOS_TRADES = 30
MIN_OOS_PF = 1.50
MAX_OOS_DD_PCT = 12.0


def load_bars_readonly(symbol: str, prefer_5m: bool = True) -> tuple[list[dict[str, Any]], str]:
    """Open cache/market_cache.db in strict read-only mode.

    Prefers intraday `ohlcv_5m` when >= 200 bars exist; otherwise falls back to daily `ohlcv`.
    """
    if not os.path.exists(MARKET_DB):
        return [], "none"
    uri = f"file:{MARKET_DB}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        if prefer_5m:
            has_5m = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ohlcv_5m'"
            ).fetchone()
            if has_5m:
                rows_5m = conn.execute(
                    """
                    SELECT ts, open, high, low, close, volume
                    FROM ohlcv_5m
                    WHERE UPPER(ticker) = ?
                    ORDER BY ts ASC
                    """,
                    (symbol.upper(),),
                ).fetchall()
                if len(rows_5m) >= 200:
                    return (
                        [
                            {
                                "ts": str(r[0]),
                                "date": str(r[0])[:10],
                                "open": float(r[1]),
                                "high": float(r[2]),
                                "low": float(r[3]),
                                "close": float(r[4]),
                                "volume": float(r[5] or 0.0),
                            }
                            for r in rows_5m
                            if r[4] is not None and float(r[4]) > 0
                        ],
                        "5m",
                    )

        rows = conn.execute(
            """
            SELECT trade_date, open, high, low, close, volume
            FROM ohlcv
            WHERE UPPER(ticker) = ?
            ORDER BY trade_date ASC
            """,
            (symbol.upper(),),
        ).fetchall()
        return (
            [
                {
                    "ts": str(r[0]),
                    "date": str(r[0]),
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": float(r[5] or 0.0),
                }
                for r in rows
                if r[4] is not None and float(r[4]) > 0
            ],
            "1D",
        )
    finally:
        conn.close()


def _ema_series(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _intraday_vwap_series(bars: list[dict[str, Any]]) -> list[float]:
    """Compute cumulative typical-price VWAP, resetting each trading day."""
    out: list[float] = []
    cur_date = ""
    cum_pv = 0.0
    cum_vol = 0.0
    for b in bars:
        if b["date"] != cur_date:
            cur_date = b["date"]
            cum_pv = 0.0
            cum_vol = 0.0
        typical = (b["high"] + b["low"] + b["close"]) / 3.0
        vol = max(0.0, b["volume"])
        cum_pv += typical * vol
        cum_vol += vol
        out.append(cum_pv / cum_vol if cum_vol > 0 else b["close"])
    return out


def _is_liquid_session_bar(ts: str, timeframe: str) -> bool:
    """For 5m UTC timestamps, skip opening 5m whipsaw and midday lunch chop (11:30–13:30 ET)."""
    if timeframe != "5m":
        return True
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
        mins = dt.hour * 60 + dt.minute
        # Approximate regular US session window in UTC (supports EST & EDT broadly)
        # Skip first 5m and midday dead zone (~16:30–18:30 UTC in EST / 15:30–17:30 UTC in EDT)
        if 16 * 60 + 30 <= mins < 18 * 60 + 30:
            return False
        if mins == 14 * 60 + 30 or mins == 13 * 60 + 30:
            return False
        return True
    except Exception:
        return True


def _compute_metrics(trades_pnl_pct: list[float]) -> dict[str, float]:
    n = len(trades_pnl_pct)
    if n == 0:
        return {"trades": 0, "profit_factor": 0.0, "win_rate": 0.0, "expectancy": 0.0, "max_dd": 0.0}
    wins = [p for p in trades_pnl_pct if p > 0]
    losses = [p for p in trades_pnl_pct if p < 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
    win_rate = (len(wins) / n) * 100.0
    expectancy = sum(trades_pnl_pct) / n

    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for p in trades_pnl_pct:
        equity *= max(0.01, 1.0 + p / 100.0)
        if equity > peak:
            peak = equity
        dd = ((peak - equity) / peak) * 100.0
        if dd > max_dd:
            max_dd = dd

    return {
        "trades": n,
        "profit_factor": round(pf, 3),
        "win_rate": round(win_rate, 2),
        "expectancy": round(expectancy, 4),
        "max_dd": round(max_dd, 2),
    }


def simulate_bot3_vwap_ema(
    bars: list[dict[str, Any]],
    timeframe: str = "5m",
    vol_mult: float = 2.2,
    ema_period: int = 20,
    hold_bars: int = 12,
    sl_pct: float = 1.0,
    tp_pct: float = 2.0,
    auto_be_pct: float = 0.75,
    fees_slippage_bps: float = 5.0,
    use_vwap_gate: bool = True,
    use_session_filter: bool = True,
) -> list[float]:
    """Deterministic Bot 3 simulation: Volume Spike + Intraday VWAP + 20-EMA + Auto-BE.

    Zero look-ahead: signal evaluated at completed bar i close; entry at bar i+1 open.
    """
    if len(bars) < max(ema_period, 22) + hold_bars + 2:
        return []
    closes = [b["close"] for b in bars]
    volumes = [b["volume"] for b in bars]
    ema = _ema_series(closes, ema_period)
    vwap = _intraday_vwap_series(bars) if (use_vwap_gate and timeframe == "5m") else ema
    friction_pct = fees_slippage_bps / 100.0

    trades: list[float] = []
    i = max(ema_period, 20)
    last_entry = len(bars) - hold_bars - 1

    while i < last_entry:
        if use_session_filter and not _is_liquid_session_bar(bars[i]["ts"], timeframe):
            i += 1
            continue
        avg_vol = sum(volumes[i - 20 : i]) / 20.0
        if avg_vol <= 0:
            i += 1
            continue
        is_spike = volumes[i] >= (avg_vol * vol_mult)
        above_ema = bars[i]["close"] > ema[i]
        above_vwap = (bars[i]["close"] >= vwap[i]) if (use_vwap_gate and timeframe == "5m") else True
        is_bull_bar = bars[i]["close"] > bars[i]["open"]
        if not (is_spike and above_ema and above_vwap and is_bull_bar):
            i += 1
            continue

        entry_px = bars[i + 1]["open"]
        if entry_px <= 0:
            i += 1
            continue

        stop_px = entry_px * (1.0 - sl_pct / 100.0)
        tp_px = entry_px * (1.0 + tp_pct / 100.0)
        be_trigger_px = entry_px * (1.0 + auto_be_pct / 100.0)
        exit_px = bars[i + hold_bars]["close"]
        exit_idx = i + hold_bars

        for j in range(i + 1, i + hold_bars + 1):
            b = bars[j]
            if b["low"] <= stop_px:
                exit_px = stop_px
                exit_idx = j
                break
            if b["high"] >= tp_px:
                exit_px = tp_px
                exit_idx = j
                break
            if b["high"] >= be_trigger_px and stop_px < entry_px:
                stop_px = entry_px

        gross_pct = ((exit_px - entry_px) / entry_px) * 100.0
        trades.append(gross_pct - friction_pct)
        i = exit_idx + 1

    return trades


def _walk_forward_score(bars: list[dict[str, Any]], timeframe: str, params: dict[str, Any], fees_slippage_bps: float) -> tuple[int, int]:
    """Rolling 3-slice validation: counts how many slices have positive expectancy (out of 3)."""
    n = len(bars)
    if n < 300:
        return 0, 0
    slice_len = n // 3
    passed = 0
    total = 0
    for w in range(3):
        seg = bars[w * slice_len : (w + 1) * slice_len if w < 2 else n]
        m = _compute_metrics(simulate_bot3_vwap_ema(seg, timeframe=timeframe, fees_slippage_bps=fees_slippage_bps, **params))
        if m["trades"] >= 5:
            total += 1
            if m["expectancy"] > 0 and m["profit_factor"] >= 1.0:
                passed += 1
    return passed, total


def _cliff_check_ok(oos_bars: list[dict[str, Any]], timeframe: str, params: dict[str, Any], fees_slippage_bps: float) -> bool:
    """Neighbor stability check: vol_mult * 0.9 and * 1.1 must not collapse negative."""
    base_vm = float(params["vol_mult"])
    for mult in (0.9, 1.1):
        p = {**params, "vol_mult": round(base_vm * mult, 2)}
        m = _compute_metrics(simulate_bot3_vwap_ema(oos_bars, timeframe=timeframe, fees_slippage_bps=fees_slippage_bps, **p))
        if m["trades"] >= 10 and m["expectancy"] <= -0.10:
            return False
    return True


def skeptical_llm_audit(record: dict[str, Any]) -> tuple[bool, str]:
    """Optional stateless adversarial audit via llm_router.py (only for CANDIDATE rows)."""
    try:
        from llm_router import chat_complete  # type: ignore
    except Exception:
        return True, "LLM audit skipped (llm_router unavailable)."

    prompt = (
        "You are a skeptical quantitative risk auditor. Inspect this backtest result for "
        "overfitting, look-ahead bias, parameter cliffs, earnings clustering, or weak sample size. "
        "Respond in <=3 concise sentences starting with PASS: or FLAG:.\n\n"
        f"{json.dumps(record, indent=2)}"
    )
    try:
        resp = chat_complete(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=220,
        )
        text = (resp.get("text") or resp.get("content") or str(resp)).strip()
        flagged = text.upper().startswith("FLAG:")
        return (not flagged), text[:500]
    except Exception as exc:
        return True, f"LLM audit unavailable ({exc})."


def evaluate_symbol(
    symbol: str,
    trial_number: int,
    fees_slippage_bps: float = 5.0,
    run_llm_audit: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    bars, timeframe = load_bars_readonly(symbol)
    params = (
        {
            "vol_mult": 2.2,
            "ema_period": 20,
            "hold_bars": 12,
            "sl_pct": 1.0,
            "tp_pct": 2.0,
            "auto_be_pct": 0.75,
            "use_vwap_gate": True,
            "use_session_filter": True,
        }
        if timeframe == "5m"
        else {
            "vol_mult": 1.6,
            "ema_period": 20,
            "hold_bars": 3,
            "sl_pct": 2.0,
            "tp_pct": 4.0,
            "auto_be_pct": 1.5,
            "use_vwap_gate": False,
            "use_session_filter": False,
        }
    )
    ts = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    exp_seed = f"bot3_vwap:{symbol}:{timeframe}:{ts}:{trial_number}"
    exp_id = hashlib.sha256(exp_seed.encode("utf-8")).hexdigest()[:16]

    if len(bars) < 60:
        rec = {
            "experiment_id": exp_id,
            "run_timestamp": ts,
            "trial_number": trial_number,
            "bot_or_hypothesis": "Bot3_WhaleSpike_VWAP_EMA_AutoBE",
            "symbol": symbol,
            "timeframe": timeframe,
            "params": params,
            "in_sample_start": bars[0]["date"] if bars else None,
            "in_sample_end": bars[-1]["date"] if bars else None,
            "oos_start": None,
            "oos_end": None,
            "is_trades": 0,
            "is_profit_factor": 0.0,
            "is_win_rate": 0.0,
            "is_max_dd": 0.0,
            "oos_trades": 0,
            "oos_profit_factor": 0.0,
            "oos_win_rate": 0.0,
            "oos_expectancy": 0.0,
            "oos_max_dd": 0.0,
            "fees_slippage_bps": fees_slippage_bps,
            "status": "REJECTED",
            "rejection_reason": f"Insufficient bars ({len(bars)} < 60).",
            "llm_audit_notes": "",
            "wf_passed": 0,
            "wf_total": 0,
            "cliff_ok": False,
            "recommended_mode": "PAUSED",
        }
        if not dry_run:
            log_experiment(rec)
        return rec

    split_idx = int(len(bars) * (1.0 - OOS_RATIO))
    is_bars = bars[:split_idx]
    oos_bars = bars[split_idx:]

    is_m = _compute_metrics(simulate_bot3_vwap_ema(is_bars, timeframe=timeframe, fees_slippage_bps=fees_slippage_bps, **params))
    oos_m = _compute_metrics(simulate_bot3_vwap_ema(oos_bars, timeframe=timeframe, fees_slippage_bps=fees_slippage_bps, **params))
    wf_passed, wf_total = _walk_forward_score(bars, timeframe, params, fees_slippage_bps)
    cliff_ok = _cliff_check_ok(oos_bars, timeframe, params, fees_slippage_bps)

    reasons: list[str] = []
    if oos_m["trades"] < MIN_OOS_TRADES:
        reasons.append(f"oos_trades {oos_m['trades']} < {MIN_OOS_TRADES}")
    if oos_m["profit_factor"] < MIN_OOS_PF:
        reasons.append(f"oos_pf {oos_m['profit_factor']:.2f} < {MIN_OOS_PF:.2f}")
    if oos_m["expectancy"] <= 0:
        reasons.append(f"oos_exp {oos_m['expectancy']:.3f}% <= 0")
    if oos_m["max_dd"] > MAX_OOS_DD_PCT:
        reasons.append(f"oos_dd {oos_m['max_dd']:.2f}% > {MAX_OOS_DD_PCT:.1f}%")
    if wf_total >= 2 and wf_passed < 2:
        reasons.append(f"wf {wf_passed}/{wf_total} < 2")
    if not cliff_ok:
        reasons.append("param_cliff_fail")

    status = "CANDIDATE" if not reasons else "REJECTED"
    if status == "CANDIDATE":
        rec_mode = "FULL_AUTO"
    elif oos_m["profit_factor"] >= 1.15 and oos_m["expectancy"] > 0 and oos_m["trades"] >= 15:
        rec_mode = "SEEK_APPROVAL"
    else:
        rec_mode = "PAUSED"

    rec = {
        "experiment_id": exp_id,
        "run_timestamp": ts,
        "trial_number": trial_number,
        "bot_or_hypothesis": "Bot3_WhaleSpike_VWAP_EMA_AutoBE",
        "symbol": symbol,
        "timeframe": timeframe,
        "params": params,
        "in_sample_start": is_bars[0]["date"],
        "in_sample_end": is_bars[-1]["date"],
        "oos_start": oos_bars[0]["date"],
        "oos_end": oos_bars[-1]["date"],
        "is_trades": is_m["trades"],
        "is_profit_factor": is_m["profit_factor"],
        "is_win_rate": is_m["win_rate"],
        "is_max_dd": is_m["max_dd"],
        "oos_trades": oos_m["trades"],
        "oos_profit_factor": oos_m["profit_factor"],
        "oos_win_rate": oos_m["win_rate"],
        "oos_expectancy": oos_m["expectancy"],
        "oos_max_dd": oos_m["max_dd"],
        "fees_slippage_bps": fees_slippage_bps,
        "status": status,
        "rejection_reason": "; ".join(reasons),
        "llm_audit_notes": "",
        "wf_passed": wf_passed,
        "wf_total": wf_total,
        "cliff_ok": cliff_ok,
        "recommended_mode": rec_mode,
    }

    if status == "CANDIDATE" and run_llm_audit:
        ok, notes = skeptical_llm_audit(rec)
        rec["llm_audit_notes"] = notes
        if not ok:
            rec["status"] = "AUDIT_FLAGGED"
            rec["recommended_mode"] = "SEEK_APPROVAL"

    if not dry_run:
        log_experiment(rec)
    return rec


def _write_watchlist_state(results: list[dict[str, Any]], fees_slippage_bps: float) -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "fees_slippage_bps": fees_slippage_bps,
        "gate": {
            "min_oos_trades": MIN_OOS_TRADES,
            "min_oos_pf": MIN_OOS_PF,
            "max_oos_dd_pct": MAX_OOS_DD_PCT,
        },
        "symbols": {
            r["symbol"]: {
                "mode": r["recommended_mode"],
                "timeframe": r["timeframe"],
                "status": r["status"],
                "oos_pf": r["oos_profit_factor"],
                "oos_trades": r["oos_trades"],
                "oos_expectancy_pct": r["oos_expectancy"],
                "oos_max_dd_pct": r["oos_max_dd"],
                "wf": f"{r['wf_passed']}/{r['wf_total']}",
            }
            for r in results
        },
    }
    with open(WATCHLIST_STATE_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)


def run_sweep(
    symbols: list[str],
    fees_slippage_bps: float = 5.0,
    run_llm_audit: bool = False,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    trial = next_trial_number() if not dry_run else 0
    results = [
        evaluate_symbol(
            sym.strip().upper(),
            trial_number=trial,
            fees_slippage_bps=fees_slippage_bps,
            run_llm_audit=run_llm_audit,
            dry_run=dry_run,
        )
        for sym in symbols
        if sym.strip()
    ]
    results.sort(key=lambda r: (float(r["oos_profit_factor"]), float(r["oos_expectancy"])), reverse=True)
    if not dry_run:
        _write_watchlist_state(results, fees_slippage_bps)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="SutraFlow v2.9 Nightly Research Loop (Air-Gapped)")
    parser.add_argument("--symbols", default=",".join(DEFAULT_WATCHLIST), help="Comma-separated tickers")
    parser.add_argument("--bps", type=float, default=5.0, help="Round-trip fees + slippage in bps")
    parser.add_argument("--llm-audit", action="store_true", help="Run skeptical LLM audit on CANDIDATE rows")
    parser.add_argument("--dry-run", action="store_true", help="Compute results without writing to store/state")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    info = get_backend_info()
    print(f"[INFO] Research Store: {info['backend']} ({info['path']})")
    print(f"[INFO] Bot 3 VWAP+EMA+Session Sweep | Watchlist: {symbols} | Friction: {args.bps} bps | Dry-Run: {args.dry_run}")

    results = run_sweep(symbols, fees_slippage_bps=args.bps, run_llm_audit=args.llm_audit, dry_run=args.dry_run)
    for r in results:
        print(
            f"  {r['symbol']:<5} [{r['timeframe']}] [{r['recommended_mode']:<13}] "
            f"WF={r['wf_passed']}/{r['wf_total']} Cliff={'OK' if r['cliff_ok'] else 'NO'} | "
            f"IS: n={r['is_trades']:<3} PF={r['is_profit_factor']:<5.2f} | "
            f"OOS: n={r['oos_trades']:<3} PF={r['oos_profit_factor']:<5.2f} "
            f"Exp={r['oos_expectancy']:+.3f}% DD={r['oos_max_dd']:.1f}%"
            + (f" | {r['rejection_reason']}" if r["rejection_reason"] else "")
        )
    if not args.dry_run:
        print(f"[OK] Updated watchlist gating state: {WATCHLIST_STATE_PATH}")


if __name__ == "__main__":
    main()

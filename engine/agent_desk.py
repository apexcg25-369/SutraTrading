"""
SutraFlow Multi-Agent Scout Desk (Event-Driven Swarm Architecture)
Rule 1, Rule 3 (<320 lines), Rule 7 & Rule 13 Compliant:
- Agent 1 (Scout): Deterministic Python math over 11 SPDR sectors + 20 liquid leaders ($0 LLM cost).
- Agents 2, 3, 4 (Spawned in Parallel): Volume/Flow Analyst, News/Catalyst Watcher, Structure/Risk Judge.
- Agent 5 (Desk Chief): Single concise LLM synthesis (Ollama 4090 / Groq / Gemini / OpenAI) with Neural Trace.
"""

import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from ai_chat_copilot import _call_openai_compat
from broker_bridge import _get_env, get_alpaca_positions
from gex_engine import compute_gex_profile
from news_and_catalysts import fetch_news_and_earnings
from order_blocks import analyze_order_blocks_and_inflow
from sector_breadth import get_sector_breadth
from sutra_market_engine import fetch_chart_candles, fetch_intraday_tilt_and_whales, fetch_live_tickers
from technical_scanner import scan_technical_patterns

SECTOR_ETFS = [
    ("XLK", "Tech"), ("SMH", "Semis"), ("XLF", "Finance"), ("XLE", "Energy"),
    ("XLV", "Health"), ("XLY", "Discret"), ("XLI", "Indust"), ("XLC", "Comm"),
    ("XLP", "Staples"), ("XLU", "Utils"), ("XLB", "Mater"), ("XLRE", "RealEst"),
]
SCOUT_UNIVERSE = [
    "NVDA", "AVGO", "AMD", "MRVL", "SITM", "AAPL", "MSFT", "META", "AMZN", "GOOGL",
    "TSLA", "PLTR", "COIN", "JPM", "XOM", "LLY", "SPY", "QQQ", "IWM", "GLD",
]

_LOCK = threading.RLock()
_STATE = {
    "enabled": True,
    "running": False,
    "last_scan_ts": 0.0,
    "last_scan_str": "",
    "heatmap": {"indices": [], "sectors": [], "movers": [], "rotation_summary": "Scanning..."},
    "alerts": [],  # newest first, max 20
    "seen_cooldown": {},  # ticker -> ts
    "seq": 0,
    "worker_started": False,
}


def build_money_flow_heatmap() -> dict:
    """Agent 1 (Scout): Build live sector rotation & capital-flow heat map."""
    indices, sectors = [], []
    try:
        br = get_sector_breadth()
        if br and br.get("ok"):
            def _norm_item(item: dict) -> dict:
                sym = item.get("symbol") or item.get("etf") or item.get("sym") or item.get("ticker") or ""
                return {**item, "symbol": sym, "chg_pct": float(item.get("chg_pct") or 0.0)}
            indices = [_norm_item(x) for x in (br.get("indices") or []) if (x.get("symbol") or x.get("etf") or x.get("sym") or x.get("ticker"))]
            sectors = [_norm_item(x) for x in (br.get("sectors") or []) if (x.get("symbol") or x.get("etf") or x.get("sym") or x.get("ticker"))]
            if not indices:
                idx_syms = ["SPY", "QQQ", "IWM", "DIA", "SMH"]
                snap_idx = fetch_live_tickers(idx_syms)
                by_idx = {r["symbol"]: r for r in (snap_idx.get("tickers") or [])}
                indices = [{"symbol": s, "price": by_idx[s]["price"], "chg_pct": by_idx[s]["chg_pct"]} for s in idx_syms if s in by_idx]
    except Exception:
        pass

    # Fallback if Alpaca breadth unavailable -> Yahoo live quotes for indices + sectors
    if not sectors:
        idx_syms = ["SPY", "QQQ", "IWM", "DIA", "SMH"]
        sec_syms = [s[0] for s in SECTOR_ETFS]
        sec_name_map = dict(SECTOR_ETFS)
        snap = fetch_live_tickers(idx_syms + sec_syms)
        by_sym = {r["symbol"]: r for r in (snap.get("tickers") or [])}
        indices = [{"symbol": s, "price": by_sym[s]["price"], "chg_pct": by_sym[s]["chg_pct"]} for s in idx_syms if s in by_sym]
        sectors = [{"symbol": s, "name": sec_name_map.get(s, s), "price": by_sym[s]["price"], "chg_pct": by_sym[s]["chg_pct"]} for s in sec_syms if s in by_sym]

    movers_snap = fetch_live_tickers(SCOUT_UNIVERSE)
    movers = sorted(movers_snap.get("tickers") or [], key=lambda x: abs(float(x.get("chg_pct") or 0)), reverse=True)

    sec_sorted = sorted(sectors, key=lambda x: float(x.get("chg_pct") or 0), reverse=True)
    leaders = ", ".join(f"{s['symbol']} ({s['chg_pct']:+.2f}%)" for s in sec_sorted[:3]) if sec_sorted else "--"
    laggards = ", ".join(f"{s['symbol']} ({s['chg_pct']:+.2f}%)" for s in sec_sorted[-2:]) if len(sec_sorted) >= 2 else "--"
    adv = sum(1 for s in sectors if float(s.get("chg_pct") or 0) > 0)
    dec = len(sectors) - adv
    regime = "RISK-ON ROTATION" if adv >= max(1, int(len(sectors) * 0.65)) else ("RISK-OFF DEFENSIVE" if dec >= max(1, int(len(sectors) * 0.65)) else "MIXED / SELECTIVE")

    hm = {
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "regime": regime,
        "advancing": adv,
        "declining": dec,
        "rotation_summary": f"{regime} | Leaders: {leaders} | Laggards: {laggards}",
        "indices": indices,
        "sectors": sec_sorted,
        "movers": movers[:12],
    }
    with _LOCK:
        _STATE["heatmap"] = hm
    return hm


def _synthesize_with_desk_chief(ticker: str, trace: dict) -> tuple[str, str]:
    """Agent 5 (Desk Chief): Synthesize 4-agent reports into a crisp actionable briefing."""
    sys_prompt = (
        "You are the SutraFlow Desk Chief synthesizing reports from 4 specialist trading agents "
        "(Scout, Volume/Flow Analyst, News Watcher, and Structure/Risk Judge). "
        "Output 3-4 ultra-crisp bullet points: (1) Why money is flowing here, (2) Key exact $ levels (Price, GEX Put/Call Walls, Order Blocks), "
        "(3) Catalyst/News risk, and (4) Tactical bias (LONG / SHORT / WAIT) with suggested invalidation. Cite ONLY verified numbers."
    )
    user_prompt = f"Ticker: {ticker}\nMulti-Agent Dossier:\n{json.dumps(trace, indent=2)}"
    messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}]

    from llm_router import call_llm
    out, provider = call_llm(messages, temperature=0.25, max_tokens=900, timeout=18)
    if out:
        return out, provider

    # Deterministic Quant Synthesis Fallback
    s = trace.get("scout", {})
    f = trace.get("flow_analyst", {})
    n = trace.get("news_watcher", {})
    gex = f.get("gex") or {}
    return (
        f"• **Scout Signal:** `{ticker}` at **${s.get('price', '--')}** (`{s.get('chg_pct', 0):+.2f}%`) | `{s.get('rotation', '')}`\n"
        f"• **Flow & GEX:** Call Wall `${gex.get('call_wall', '--')}` | Put Wall `${gex.get('put_wall', '--')}` | Zero-Gamma `${gex.get('zero_gamma_flip', '--')}`\n"
        f"• **Catalyst Watch:** {n.get('top_headline') or 'No breaking headline — pure technical/flow move.'}"
    ), "Quant Desk Chief"


def spawn_specialist_swarm(ticker: str, mover_info: dict, rotation_summary: str) -> dict:
    """Spawn Agents 2, 3, and 4 in parallel on a Scout-flagged ticker, then synthesize via Agent 5."""
    tk = ticker.upper()
    t0 = time.time()

    with ThreadPoolExecutor(max_workers=4) as ex:
        f_gex = ex.submit(compute_gex_profile, tk)
        f_tilt = ex.submit(fetch_intraday_tilt_and_whales, tk)
        f_news = ex.submit(fetch_news_and_earnings, tk)
        f_ob = ex.submit(analyze_order_blocks_and_inflow, tk, False)
        f_ta = ex.submit(scan_technical_patterns, [tk], "day")
        f_bars = ex.submit(fetch_chart_candles, tk, "5m")

        gex = f_gex.result(timeout=8) if True else {}
        try: tilt = f_tilt.result(timeout=6)
        except Exception: tilt = {}
        try: news = f_news.result(timeout=6)
        except Exception: news = {}
        try: ob = f_ob.result(timeout=6)
        except Exception: ob = {}
        try: ta = f_ta.result(timeout=6)
        except Exception: ta = {}
        try: bars = f_bars.result(timeout=6) or []
        except Exception: bars = []

    last_px = round(float(bars[-1]["close"]), 2) if bars else float(mover_info.get("price") or 0)
    chg_pct = float(mover_info.get("chg_pct") or 0)
    headlines = (news.get("headlines") or []) if isinstance(news, dict) else []
    top_hl = headlines[0].get("headline", "") if headlines else ""
    setups = (ta.get("setups") or []) if isinstance(ta, dict) else []

    trace = {
        "scout": {"ticker": tk, "price": last_px, "chg_pct": chg_pct, "vol": mover_info.get("vol", 0), "rotation": rotation_summary},
        "flow_analyst": {
            "gex": {"call_wall": gex.get("call_wall"), "put_wall": gex.get("put_wall"), "zero_gamma_flip": gex.get("zero_gamma_flip"), "regime": gex.get("regime")} if isinstance(gex, dict) else {},
            "tilt": {"buy_pct": tilt.get("buy_pct"), "sell_pct": tilt.get("sell_pct"), "net_delta_usd": tilt.get("net_delta_usd")} if isinstance(tilt, dict) and tilt.get("ok") else {},
            "order_blocks": (ob.get("order_blocks") or [])[:2] if isinstance(ob, dict) else [],
        },
        "news_watcher": {
            "earnings_warning": news.get("earnings_warning") if isinstance(news, dict) else None,
            "top_headline": top_hl,
            "headline_count": len(headlines),
        },
        "structure_judge": {
            "active_setups": [{"pattern": s.get("pattern"), "direction": s.get("direction"), "rr": s.get("rr")} for s in setups[:2]],
        },
    }

    summary, provider = _synthesize_with_desk_chief(tk, trace)
    direction = "BULLISH" if chg_pct >= 0.75 else ("BEARISH" if chg_pct <= -0.75 else "WATCH")
    conviction = "HIGH" if abs(chg_pct) >= 2.5 or len(setups) > 0 else "MEDIUM"

    with _LOCK:
        _STATE["seq"] += 1
        card = {
            "id": _STATE["seq"],
            "ts": datetime.now().strftime("%H:%M:%S"),
            "ticker": tk,
            "price": last_px,
            "chg_pct": chg_pct,
            "direction": direction,
            "conviction": conviction,
            "provider": provider,
            "ms": int((time.time() - t0) * 1000),
            "summary": summary,
            "trace": trace,
        }
        _STATE["alerts"].insert(0, card)
        if len(_STATE["alerts"]) > 20:
            del _STATE["alerts"][20:]
        _STATE["seen_cooldown"][tk] = time.time()
    return card


def run_scout_mission(force_ticker: str | None = None) -> dict:
    """Execute one full Scout sweep and spawn specialist agents on the top forming setup."""
    with _LOCK:
        if _STATE["running"]:
            return {"ok": True, "status": "already_running", "snapshot": get_agent_desk_state()}
        _STATE["running"] = True
    try:
        hm = build_money_flow_heatmap()
        now = time.time()
        target_mover = None

        if force_ticker:
            tk = force_ticker.split(":")[-1].upper()
            target_mover = next((m for m in hm.get("movers", []) if m["symbol"] == tk), {"symbol": tk, "price": 0, "chg_pct": 0, "vol": 0})
        else:
            for m in hm.get("movers", []):
                sym = m["symbol"]
                last_seen = _STATE["seen_cooldown"].get(sym, 0.0)
                if (now - last_seen) < 900:
                    continue
                if abs(float(m.get("chg_pct") or 0)) >= 1.2:
                    target_mover = m
                    break
            if not target_mover and hm.get("movers"):
                target_mover = hm["movers"][0]

        card = spawn_specialist_swarm(target_mover["symbol"], target_mover, hm["rotation_summary"]) if target_mover else None
        with _LOCK:
            _STATE["last_scan_ts"] = time.time()
            _STATE["last_scan_str"] = datetime.now().strftime("%H:%M:%S")
        return {"ok": True, "card": card, "snapshot": get_agent_desk_state()}
    finally:
        with _LOCK:
            _STATE["running"] = False


def set_agent_desk_enabled(enabled: bool) -> dict:
    with _LOCK:
        _STATE["enabled"] = bool(enabled)
        return get_agent_desk_state()


def get_agent_desk_state() -> dict:
    with _LOCK:
        return {
            "ok": True,
            "enabled": _STATE["enabled"],
            "running": _STATE["running"],
            "last_scan": _STATE["last_scan_str"],
            "heatmap": _STATE["heatmap"],
            "alerts": list(_STATE["alerts"]),
        }


def start_agent_desk_worker():
    with _LOCK:
        if _STATE["worker_started"]:
            return
        _STATE["worker_started"] = True

    def _loop():
        time.sleep(4)
        while True:
            try:
                if _STATE["enabled"]:
                    run_scout_mission()
            except Exception:
                pass
            time.sleep(120)

    threading.Thread(target=_loop, daemon=True, name="SutraAgentDesk").start()

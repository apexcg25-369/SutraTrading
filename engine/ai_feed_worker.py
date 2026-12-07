"""
SutraFlow Event-Driven Live AI Co-Pilot Feed Worker
Runs ONE lightweight background thread with threading.Lock() and 15-minute event deduplication.
Reads from shared cached engines (zero duplicate API spam, <1ms /api/ai-feed reads).
"""

import threading
import time
from datetime import datetime

from broker_bridge import get_alpaca_orders, get_alpaca_positions
from sutra_market_engine import fetch_live_tickers
from technical_scanner import scan_technical_patterns

WATCH_SYMBOLS = ["NVDA", "QQQ", "SPY", "TSLA", "AMD", "AVGO", "SITM", "AAPL"]

_LOCK = threading.Lock()
_FEED_RING: list[dict] = []
_SEEN_COOLDOWN: dict[str, float] = {}
_WORKER_STARTED = False
_EVENT_SEQ = 0


def _emit(event_key: str, category: str, severity: str, ticker: str, title: str, body: str, action: dict | None = None, cooldown_sec: int = 900):
    global _EVENT_SEQ
    now_ts = time.time()
    with _LOCK:
        last_ts = _SEEN_COOLDOWN.get(event_key, 0.0)
        if (now_ts - last_ts) < cooldown_sec:
            return
        _SEEN_COOLDOWN[event_key] = now_ts
        _EVENT_SEQ += 1
        item = {
            "id": _EVENT_SEQ,
            "ts": datetime.now().strftime("%H:%M:%S"),
            "category": category,     # PATTERN | RISK | MOMENTUM | POSITION
            "severity": severity,     # BULL | BEAR | WARN | INFO
            "ticker": ticker,
            "title": title,
            "body": body,
            "action": action,
        }
        _FEED_RING.insert(0, item)
        if len(_FEED_RING) > 40:
            del _FEED_RING[40:]


def run_ai_feed_cycle():
    # 1. Check live Alpaca positions & open orders (Risk Coach)
    try:
        pos_res = get_alpaca_positions()
        open_res = get_alpaca_orders(limit=50, status="open")
        positions = pos_res.get("positions", []) if pos_res.get("ok") else []
        open_orders = open_res.get("orders", []) if open_res.get("ok") else []

        # Map active stop-loss per symbol
        has_sl_by_sym: dict[str, bool] = {}
        for o in open_orders:
            sym = o.get("symbol", "")
            if o.get("stop_price"):
                has_sl_by_sym[sym] = True
            for leg in (o.get("legs") or []):
                if leg.get("stop_price") and leg.get("status") not in ("filled", "canceled", "expired"):
                    has_sl_by_sym[sym] = True

        for p in positions:
            sym = p.get("symbol", "")
            qty = p.get("qty", 0)
            side = str(p.get("side", "long")).upper()
            upl = float(p.get("unrealized_pl") or 0)
            entry = float(p.get("avg_entry_price") or 0)
            now_px = float(p.get("current_price") or 0)
            if not has_sl_by_sym.get(sym):
                _emit(
                    f"RISK_NOSL_{sym}",
                    "RISK",
                    "WARN",
                    sym,
                    f"{sym} {side} x{qty} — NO STOP LOSS ACTIVE",
                    f"Entry ${entry:.2f} | Now ${now_px:.2f} | Open P&L ${upl:+.2f}. Drag the red SL line on Bracket Chart & click Apply Live OCO.",
                    {"type": "CHART", "ticker": sym},
                    cooldown_sec=600,
                )
            elif abs(upl) >= 200:
                sev = "BULL" if upl > 0 else "BEAR"
                _emit(
                    f"POS_PNL_{sym}_{int(upl // 200)}",
                    "POSITION",
                    sev,
                    sym,
                    f"{sym} Open P&L Milestone: ${upl:+.2f}",
                    f"Position {side} x{qty} @ ${entry:.2f} (Now ${now_px:.2f}). Consider trailing your stop-loss up on Bracket Chart to lock gains.",
                    {"type": "CHART", "ticker": sym},
                    cooldown_sec=900,
                )
    except Exception:
        pass

    # 2. Live real-time momentum movers (1 single Alpaca Snapshot batch call)
    try:
        lt = fetch_live_tickers(WATCH_SYMBOLS)
        if lt.get("ok"):
            for r in lt.get("tickers", []):
                sym = r["symbol"]
                pct = float(r.get("chg_pct") or 0)
                px = float(r.get("price") or 0)
                if pct >= 2.5:
                    _emit(
                        f"MOM_UP_{sym}_{int(pct)}",
                        "MOMENTUM",
                        "BULL",
                        sym,
                        f"{sym} Strong Rally +{pct:.2f}% (${px:.2f})",
                        f"Relative strength leader on live tape. Avoid chasing extended candles — watch for 5m Wave B pullback to VWAP/support.",
                        {"type": "CHART", "ticker": sym},
                        cooldown_sec=1200,
                    )
                elif pct <= -2.5:
                    _emit(
                        f"MOM_DN_{sym}_{int(abs(pct))}",
                        "MOMENTUM",
                        "BEAR",
                        sym,
                        f"{sym} Heavy Selloff {pct:.2f}% (${px:.2f})",
                        f"Active distribution on live tape. Do not catch falling knife without confirmed bounce + OCO stop-loss.",
                        {"type": "CHART", "ticker": sym},
                        cooldown_sec=1200,
                    )
    except Exception:
        pass

    # 3. Confirmed ABC Wave & Measured-Move Patterns (uses shared 30s cache)
    try:
        ta = scan_technical_patterns(WATCH_SYMBOLS, profile="day", cache_ttl=45)
        if ta.get("ok"):
            for a in ta.get("alerts", []):
                if a.get("status") != "CONFIRMED" or float(a.get("rr") or 0) < 1.1:
                    continue
                sym = a["ticker"]
                sev = "BULL" if a["direction"] == "BULLISH" else "BEAR"
                _emit(
                    f"PAT_{sym}_{a['tf']}_{a['pattern']}_{a['tp_100']}",
                    "PATTERN",
                    sev,
                    sym,
                    a["callout"],
                    f"{a['pivots_text']} | 100% Equal-Leg TP: ${a['tp_100']:.2f} | Stop: ${a['stop']:.2f} | R:R {a['rr']}",
                    {
                        "type": "PATTERN",
                        "ticker": sym,
                        "direction": a["direction"],
                        "spot": a["spot"],
                        "tp_100": a["tp_100"],
                        "tp_161": a["tp_161"],
                        "stop": a["stop"],
                        "callout": a["callout"],
                    },
                    cooldown_sec=900,
                )
    except Exception:
        pass


def _worker_loop():
    # Small initial stagger so server binds instantly
    time.sleep(1.5)
    while True:
        try:
            run_ai_feed_cycle()
        except Exception:
            pass
        time.sleep(25)


def start_ai_feed_worker():
    global _WORKER_STARTED
    with _LOCK:
        if _WORKER_STARTED:
            return
        _WORKER_STARTED = True
    t = threading.Thread(target=_worker_loop, name="SutraAIFeedWorker", daemon=True)
    t.start()


def get_ai_feed_snapshot() -> dict:
    with _LOCK:
        return {
            "ok": True,
            "count": len(_FEED_RING),
            "updated_at": datetime.now().strftime("%H:%M:%S"),
            "events": list(_FEED_RING),
        }

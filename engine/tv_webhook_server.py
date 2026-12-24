"""
SutraFlow TradingView HUD Server & Webhook Listener (Port 8787)
Serves tradingview_hud.html on GET / and exposes local API endpoints for:
- GET  /api/account   -> Alpaca Paper Account, Positions & Orders
- POST /api/scan      -> Cached Massive OHLCV + RSI/MACD/SMA + yfinance Options Flow
- POST /api/backtest  -> 2-Year RSI Mean-Reversion Backtester
- POST /api/test-order -> Safe DRY_RUN / ALPACA_PAPER / IBKR_PAPER test order
- GET  /api/alerts    -> Recent logged webhook/test alerts
- POST /tv-webhook    -> External TradingView Alert Webhook
"""

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env_loader import load_dotenv_file
load_dotenv_file()
from ai_analyst import generate_ai_market_brief, generate_deep_written_analysis, save_written_report
from ai_chat_copilot import chat_with_copilot
from llm_router import get_available_models, set_active_model
from supabase_sync import get_supabase_status, push_vault_envelope, sign_in_or_up
from agent_desk import (
    get_agent_desk_state,
    run_scout_mission,
    set_agent_desk_enabled,
    start_agent_desk_worker,
)
from ai_feed_worker import get_ai_feed_snapshot, start_ai_feed_worker
from auto_trader import (
    dismiss_pending_alert,
    get_auto_trader_state,
    set_risk_check_fn,
    start_auto_trader,
    stop_auto_trader,
    take_pending_alert,
)
from bot_fleet import (
    approve_fleet_alert,
    dismiss_fleet_alert,
    get_bot_fleet_state,
    set_bot_mode,
    set_fleet_risk_check_fn,
    start_bot_fleet_worker,
    update_fleet_config,
)
from news_and_catalysts import fetch_news_and_earnings
from smart_bid_algo import get_smart_bid_state, start_smart_bid, stop_smart_bid
from technical_scanner import scan_technical_patterns
from trade_journal import compute_trade_journal, export_journal_markdown
from broker_bridge import (
    _get_env,
    attach_alpaca_oco,
    cancel_alpaca_order,
    close_alpaca_position,
    execute_alpaca_order,
    execute_ibkr_order,
    flatten_all_alpaca,
    get_all_brokers_status,
    get_alpaca_account,
    get_alpaca_orders,
    get_alpaca_positions,
    route_account_snapshot,
    route_attach_oco,
    route_close_position,
    route_flatten_all,
    route_order,
)
from gex_engine import compute_gex_profile
from order_blocks import analyze_order_blocks_and_inflow
from seasonality import compute_seasonal_tendencies
from sector_breadth import get_sector_breadth
from alert_dispatcher import dispatch_flow_alerts, send_ntfy_push
from byok_vault import (
    export_encrypted_vault,
    get_auth_status,
    get_vault_snapshot,
    import_system_env_to_vault,
    lock_vault,
    save_vault_keys,
    setup_vault,
    test_provider_connection,
    unlock_vault,
    validate_session,
    wipe_vault,
)
from master_auth import (
    get_tenant_stats,
    get_vault_path_for_email,
    is_master_email,
    mint_commercial_license,
)
from sutra_market_engine import (
    _calc_rsi_series,
    backtest_rsi_mean_reversion,
    fetch_chart_candles,
    fetch_intraday_tilt_and_whales,
    fetch_live_stream_prints,
    fetch_live_tickers,
    fetch_marketwide_order_flow_tape,
    fetch_options_flow,
    fetch_unusual_options_flow,
    get_ohlcv_cached,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUD_PATH = os.path.join(BASE_DIR, "tradingview_hud.html")
FLOW_TAPE_PATH = os.path.join(BASE_DIR, "sutra_order_flow_tape.html")
AI_REPORT_PATH = os.path.join(BASE_DIR, "sutra_ai_briefing.html")
LOG_PATH = os.path.join(BASE_DIR, "logs", "tv_alerts.jsonl")
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

WEBHOOK_SECRET = _get_env("TV_WEBHOOK_SECRET", "SUTRAFLOW_TV_LOCAL")
RISK_DB = os.path.join(BASE_DIR, "cache", "market_cache.db")
os.makedirs(os.path.dirname(RISK_DB), exist_ok=True)


def _load_risk_state() -> dict:
    st = {"lockout_until": 0.0, "lockout_reason": "", "daily_loss_limit": 0.0}
    try:
        conn = sqlite3.connect(RISK_DB)
        conn.execute("CREATE TABLE IF NOT EXISTS risk_state (k TEXT PRIMARY KEY, v TEXT)")
        for k, v in conn.execute("SELECT k, v FROM risk_state").fetchall():
            if k in ("lockout_until", "daily_loss_limit"):
                st[k] = float(v)
            elif k == "lockout_reason":
                st[k] = str(v)
        conn.close()
    except Exception:
        pass
    return st


def _save_risk_state():
    try:
        conn = sqlite3.connect(RISK_DB)
        conn.execute("CREATE TABLE IF NOT EXISTS risk_state (k TEXT PRIMARY KEY, v TEXT)")
        for k, v in RISK_STATE.items():
            conn.execute("INSERT OR REPLACE INTO risk_state (k, v) VALUES (?, ?)", (k, str(v)))
        conn.commit()
        conn.close()
    except Exception:
        pass


RISK_STATE = _load_risk_state()
_GEX_CACHE: dict[str, tuple[float, dict]] = {}
_FLOW_CACHE: dict[str, tuple[float, dict]] = {}
_ACCOUNT_CACHE: dict = {"ts": 0.0, "data": None}


def _log_alert(entry: dict):
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _calc_macd_last(closes: list[float]) -> float:
    def ema(vals, span):
        k = 2.0 / (span + 1)
        out = [vals[0]]
        for v in vals[1:]:
            out.append(v * k + out[-1] * (1 - k))
        return out
    e12, e26 = ema(closes, 12), ema(closes, 26)
    macd_line = [a - b for a, b in zip(e12, e26)]
    sig = ema(macd_line, 9)
    return round(macd_line[-1] - sig[-1], 2)


class TradingHandler(BaseHTTPRequestHandler):
    def _get_session_token(self) -> str:
        hdr = (self.headers.get("X-Sutra-Session") or "").strip()
        if hdr:
            return hdr
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sutra_session":
                return v.strip()
        return ""

    def _require_vault_session(self) -> bool:
        if validate_session(self._get_session_token()):
            return True
        self._send_json(401, {"ok": False, "error": "Vault locked or session expired. Please unlock."})
        return False

    def _send_json(self, code: int, obj: dict, set_cookie: str | None = None):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Sutra-Session")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        if set_cookie is not None:
            self.send_header("Set-Cookie", set_cookie)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="ignore")
        return json.loads(raw) if raw else {}

    def do_OPTIONS(self):
        self._send_json(200, {"ok": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path in ("/", "/hud", "/tradingview_hud.html"):
            with open(HUD_PATH, "rb") as f:
                html_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
        elif path in ("/flow-tape", "/sutra_order_flow_tape.html"):
            with open(FLOW_TAPE_PATH, "rb") as f:
                html_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
        elif path in ("/ai-report", "/sutra_ai_briefing.html"):
            with open(AI_REPORT_PATH, "rb") as f:
                html_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
        elif path == "/assets/sutra-logo.png":
            logo_path = os.path.join(BASE_DIR, "assets", "sutra-logo.png")
            with open(logo_path, "rb") as f:
                img_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(img_bytes)))
            self.end_headers()
            self.wfile.write(img_bytes)
        elif path == "/assets/sutra_theme.css":
            css_path = os.path.join(BASE_DIR, "assets", "sutra_theme.css")
            with open(css_path, "rb") as f:
                css_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(css_bytes)))
            self.end_headers()
            self.wfile.write(css_bytes)
        elif path in ("/assets/gearbox.css", "/assets/gearbox.js", "/assets/ai_chat_panel.css", "/assets/ai_chat_panel.js", "/manifest.json"):
            rel = "assets/manifest.json" if path == "/manifest.json" else path.lstrip("/")
            fpath = os.path.join(BASE_DIR, rel.replace("/", os.sep))
            if not os.path.exists(fpath):
                self._send_json(404, {"error": "Asset not found"})
                return
            ctype = "text/css; charset=utf-8" if path.endswith(".css") else (
                "application/javascript; charset=utf-8" if path.endswith(".js") else "application/manifest+json"
            )
            with open(fpath, "rb") as f:
                raw_bytes = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.end_headers()
            self.wfile.write(raw_bytes)
        elif path == "/api/auth/status":
            st = get_auth_status(self._get_session_token())
            st["is_master"] = is_master_email(st.get("email", ""))
            self._send_json(200, st)
        elif path == "/api/master/stats":
            if self._require_vault_session():
                st = get_auth_status(self._get_session_token())
                if not is_master_email(st.get("email", "")):
                    self._send_json(403, {"ok": False, "error": "Master account required."})
                    return
                self._send_json(200, get_tenant_stats())
        elif path == "/api/vault":
            if self._require_vault_session():
                self._send_json(200, get_vault_snapshot())
        elif path == "/api/vault/export":
            if self._require_vault_session():
                self._send_json(200, export_encrypted_vault())
        elif path == "/api/market-flow":
            raw_tks = qs.get("tickers", [""])[0].strip()
            tks = [x.strip().upper() for x in raw_tks.split(",") if x.strip()] if raw_tks else None
            force = qs.get("force", ["0"])[0] == "1"
            ttl = 0 if force else int(qs.get("ttl", ["15"])[0])
            ntfy_topic = qs.get("ntfy", [""])[0].strip()
            try:
                res = fetch_marketwide_order_flow_tape(tks, cache_ttl=ttl)
                if res.get("ok"):
                    res["alerts_sent"] = len(dispatch_flow_alerts(res.get("tape", []), topic=ntfy_topic))
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/gex":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            try:
                now_ts = time.time()
                if tk in _GEX_CACHE and (now_ts - _GEX_CACHE[tk][0]) < 30.0:
                    res = _GEX_CACHE[tk][1]
                else:
                    res = compute_gex_profile(tk)
                    _GEX_CACHE[tk] = (now_ts, res)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/ai-brief":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            q = str(qs.get("q", [""])[0])
            try:
                self._send_json(200, generate_ai_market_brief(tk, q))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/ai-feed":
            self._send_json(200, get_ai_feed_snapshot())
        elif path == "/api/agent-desk":
            self._send_json(200, get_agent_desk_state())
        elif path == "/api/ta-feed":
            raw_tks = qs.get("tickers", [""])[0].strip()
            tks = [x.strip().upper() for x in raw_tks.split(",") if x.strip()] if raw_tks else None
            prof = str(qs.get("profile", ["swing"])[0]).strip().lower()
            try:
                self._send_json(200, scan_technical_patterns(tks, profile=prof))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/live-tickers":
            raw_tks = qs.get("tickers", [""])[0].strip()
            tks = [x.strip().upper() for x in raw_tks.split(",") if x.strip()] if raw_tks else None
            self._send_json(200, fetch_live_tickers(tks))
        elif path == "/api/journal":
            self._send_json(200, compute_trade_journal(limit=100))
        elif path == "/api/news":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            self._send_json(200, fetch_news_and_earnings(tk))
        elif path == "/api/smart-bid":
            self._send_json(200, get_smart_bid_state())
        elif path == "/api/order-blocks":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            use_ai = str(qs.get("ai", ["1"])[0]) != "0"
            self._send_json(200, analyze_order_blocks_and_inflow(tk, use_ai=use_ai))
        elif path == "/api/seasonality":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            self._send_json(200, compute_seasonal_tendencies(tk, years=5))
        elif path == "/api/breadth":
            self._send_json(200, get_sector_breadth())
        elif path == "/api/live-tape":
            raw_tks = qs.get("tickers", [""])[0].strip()
            tks = [x.strip().upper() for x in raw_tks.split(",") if x.strip()] if raw_tks else None
            stock_only = str(qs.get("stock_only", ["0"])[0]) == "1"
            try:
                self._send_json(200, fetch_live_stream_prints(tks, stock_only=stock_only))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/health":
            self._send_json(200, {"status": "ok", "service": "SutraFlow Trading HUD & Webhook Server"})
        elif path == "/api/candles":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            tf = str(qs.get("tf", ["5m"])[0]).strip().lower()
            try:
                candles = fetch_chart_candles(tk, tf=tf)
                self._send_json(200, {"ok": True, "ticker": tk, "tf": tf, "candles": candles})
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/brokers":
            self._send_json(200, get_all_brokers_status())
        elif path == "/api/account":
            broker = str(qs.get("broker", ["ALPACA_PAPER"])[0]).upper()
            now_ts = time.time()
            alt = route_account_snapshot(broker)
            if alt is not None:
                self._send_json(200, {
                    "account": {"ok": alt.get("ok"), "account": alt.get("account", {}), "error": alt.get("error")},
                    "positions": {"ok": alt.get("ok"), "positions": alt.get("positions", [])},
                    "orders": {"ok": alt.get("ok"), "orders": alt.get("orders", [])},
                    "broker": broker,
                    "risk": {
                        "locked": RISK_STATE["lockout_until"] > now_ts,
                        "remaining_sec": max(0, int(RISK_STATE["lockout_until"] - now_ts)),
                        "reason": RISK_STATE["lockout_reason"],
                        "daily_loss_limit": RISK_STATE["daily_loss_limit"],
                    },
                })
                return
            if _ACCOUNT_CACHE["data"] and (now_ts - _ACCOUNT_CACHE["ts"]) < 3.0:
                self._send_json(200, _ACCOUNT_CACHE["data"])
                return
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4) as ex:
                f_acc = ex.submit(get_alpaca_account)
                f_pos = ex.submit(get_alpaca_positions)
                f_all = ex.submit(get_alpaca_orders, 25, "all")
                f_opn = ex.submit(get_alpaca_orders, 25, "open")
                acc, pos_r, ord_all, ord_opn = f_acc.result(), f_pos.result(), f_all.result(), f_opn.result()
            # Auto-enforce Personal Daily Loss Limit (DLL) if configured
            dll = float(RISK_STATE.get("daily_loss_limit") or 0)
            if dll > 0 and acc.get("ok") and RISK_STATE["lockout_until"] <= now_ts:
                a = acc["account"]
                day_pl = float(a.get("equity", 0)) - float(a.get("last_equity", a.get("equity", 0)))
                if day_pl <= -abs(dll):
                    flatten_all_alpaca()
                    RISK_STATE["lockout_until"] = now_ts + 8 * 3600
                    RISK_STATE["lockout_reason"] = f"Daily Loss Limit hit (${day_pl:.2f} <= -${abs(dll):.2f})"
            snap_out = {
                "account": acc,
                "positions": pos_r,
                "orders": ord_all,
                "open_orders": ord_opn,
                "risk": {
                    "locked": RISK_STATE["lockout_until"] > now_ts,
                    "remaining_sec": max(0, int(RISK_STATE["lockout_until"] - now_ts)),
                    "reason": RISK_STATE["lockout_reason"],
                    "daily_loss_limit": RISK_STATE["daily_loss_limit"],
                },
            }
            _ACCOUNT_CACHE["ts"] = now_ts
            _ACCOUNT_CACHE["data"] = snap_out
            self._send_json(200, snap_out)
        elif path == "/api/flow":
            tk = str(qs.get("ticker", ["NVDA"])[0]).split(":")[-1].upper()
            try:
                now_ts = time.time()
                if tk in _FLOW_CACHE and (now_ts - _FLOW_CACHE[tk][0]) < 20.0:
                    res = _FLOW_CACHE[tk][1]
                else:
                    tilt = fetch_intraday_tilt_and_whales(tk)
                    opt_flow = fetch_unusual_options_flow(tk)
                    res = {"ok": True, "ticker": tk, "tilt": tilt, "options_flow": opt_flow}
                    _FLOW_CACHE[tk] = (now_ts, res)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif path == "/api/auto-trader":
            self._send_json(200, get_auto_trader_state())
        elif path == "/api/bots":
            self._send_json(200, get_bot_fleet_state())
        elif path == "/api/ai/models":
            self._send_json(200, get_available_models())
        elif path == "/api/supabase/status":
            self._send_json(200, get_supabase_status())
        elif path == "/api/alerts":
            items = []
            if os.path.exists(LOG_PATH):
                with open(LOG_PATH, "r", encoding="utf-8") as f:
                    lines = f.read().strip().splitlines()[-20:]
                items = [json.loads(line) for line in reversed(lines) if line.strip()]
            self._send_json(200, {"alerts": items})
        elif self.path == "/api/auth/setup":
            email = str(data.get("email", "")).strip().lower()
            if email:
                import byok_vault
                byok_vault.VAULT_PATH = get_vault_path_for_email(email)
            res = setup_vault(
                email=email,
                passphrase=str(data.get("passphrase", "")),
                license_key=str(data.get("license_key", "")),
                accepted_disclaimer=bool(data.get("accepted_disclaimer", False)),
            )
            if res.get("ok"):
                tok = res["token"]
                res["is_master"] = is_master_email(email)
                self._send_json(200, res, set_cookie=f"sutra_session={tok}; Path=/; HttpOnly; SameSite=Strict")
            else:
                self._send_json(400, res)
        elif self.path == "/api/auth/unlock":
            email = str(data.get("email", "")).strip().lower()
            if email:
                import byok_vault
                byok_vault.VAULT_PATH = get_vault_path_for_email(email)
            res = unlock_vault(str(data.get("passphrase", "")))
            if res.get("ok"):
                tok = res["token"]
                res["is_master"] = is_master_email(res.get("email", ""))
                self._send_json(200, res, set_cookie=f"sutra_session={tok}; Path=/; HttpOnly; SameSite=Strict")
            else:
                self._send_json(401, res)
        elif self.path == "/api/master/mint-license":
            if self._require_vault_session():
                st = get_auth_status(self._get_session_token())
                if not is_master_email(st.get("email", "")):
                    self._send_json(403, {"ok": False, "error": "Master account required."})
                    return
                self._send_json(200, mint_commercial_license(str(data.get("tier", "PRO"))))
        elif self.path == "/api/auth/lock":
            res = lock_vault()
            self._send_json(200, res, set_cookie="sutra_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
        elif self.path == "/api/vault/save":
            if self._require_vault_session():
                res = save_vault_keys(
                    updates=data.get("keys") or {},
                    license_key=data.get("license_key"),
                    risk_defaults=data.get("risk_defaults"),
                )
                self._send_json(200 if res.get("ok") else 400, res)
        elif self.path == "/api/vault/import-env":
            if self._require_vault_session():
                self._send_json(200, import_system_env_to_vault())
        elif self.path == "/api/vault/test":
            if self._require_vault_session():
                self._send_json(200, test_provider_connection(str(data.get("provider", ""))))
        elif self.path == "/api/vault/wipe":
            if self._require_vault_session():
                res = wipe_vault()
                self._send_json(200, res, set_cookie="sutra_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        try:
            data = self._read_json()
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        if self.path == "/api/scan":
            tk = str(data.get("ticker", "NVDA")).split(":")[-1].upper()
            bars = get_ohlcv_cached(tk, days=365)
            closes = [b["c"] for b in bars]
            vols = [b["v"] for b in bars]
            rsis = _calc_rsi_series(closes, 14)
            sma20 = round(sum(closes[-20:]) / min(20, len(closes)), 2)
            sma50 = round(sum(closes[-50:]) / min(50, len(closes)), 2)
            sma200 = round(sum(closes[-200:]) / min(200, len(closes)), 2)
            avg_v20 = sum(vols[-20:]) / min(20, len(vols))
            opt = fetch_options_flow(tk)
            self._send_json(200, {
                "ticker": tk,
                "close": round(closes[-1], 2),
                "sma20": sma20,
                "sma50": sma50,
                "sma200": sma200,
                "rsi14": round(rsis[-1], 2) if rsis[-1] is not None else None,
                "macd_hist": _calc_macd_last(closes),
                "vol_ratio": round(vols[-1] / avg_v20, 2) if avg_v20 else None,
                "options": opt,
            })
        elif self.path == "/api/backtest":
            tk = str(data.get("ticker", "NVDA")).split(":")[-1].upper()
            rsi_entry = float(data.get("rsi_entry", 35))
            rsi_exit = float(data.get("rsi_exit", 55))
            stop_pct = float(data.get("stop_loss_pct", 8)) / 100.0
            res = backtest_rsi_mean_reversion(tk, rsi_entry=rsi_entry, rsi_exit=rsi_exit, stop_loss_pct=stop_pct)
            self._send_json(200, res)
        elif self.path in ("/api/test-order", "/tv-webhook"):
            if RISK_STATE["lockout_until"] > time.time():
                rem = int(RISK_STATE["lockout_until"] - time.time())
                self._send_json(423, {"ok": False, "error": f"LOCKED OUT ({rem}s remaining): {RISK_STATE['lockout_reason']}"})
                return
            active_secret = _get_env("TV_WEBHOOK_SECRET", WEBHOOK_SECRET)
            if self.path == "/tv-webhook" and data.get("secret") != active_secret:
                self._send_json(403, {"error": "Invalid webhook secret"})
                return
            ticker = str(data.get("ticker", "")).split(":")[-1].upper()
            action = str(data.get("action", "")).upper()
            qty = float(data.get("qty", 1))
            broker = str(data.get("broker", "ALPACA_PAPER")).upper()
            signal = str(data.get("signal", "HUD_TEST" if self.path == "/api/test-order" else "TV_ALERT"))
            price = data.get("price")
            if not ticker or action not in ("BUY", "SELL") or qty <= 0:
                self._send_json(400, {"error": "Required: ticker, action (BUY/SELL), qty > 0"})
                return
            take_profit = data.get("take_profit")
            stop_loss = data.get("stop_loss")
            exec_res = route_order(
                broker,
                ticker,
                action,
                qty,
                take_profit=float(take_profit) if take_profit else None,
                stop_loss=float(stop_loss) if stop_loss else None,
            )
            record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "ticker": ticker,
                "action": action,
                "qty": qty,
                "price": price,
                "signal": signal,
                "broker": broker,
                "result": exec_res,
            }
            _log_alert(record)
            self._send_json(200, record)
        elif self.path == "/api/close-position":
            tk = str(data.get("ticker", "")).split(":")[-1].upper()
            broker = str(data.get("broker", "ALPACA_PAPER")).upper()
            if not tk:
                self._send_json(400, {"error": "ticker required"})
                return
            self._send_json(200, route_close_position(broker, tk))
        elif self.path == "/api/alert-test":
            topic = str(data.get("topic", "")).strip()
            try:
                res = send_ntfy_push("SutraFlow Test Alert", "Phone alerts connected! Ready for MEGA BLOCK & GEX alerts.", topic=topic)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif self.path == "/api/cancel-order":
            oid = str(data.get("order_id", "")).strip()
            if not oid:
                self._send_json(400, {"error": "order_id required"})
                return
            self._send_json(200, cancel_alpaca_order(oid))
        elif self.path == "/api/attach-oco":
            tk = str(data.get("ticker", "")).split(":")[-1].upper()
            qty = float(data.get("qty", 0))
            exit_side = str(data.get("exit_side", "sell")).lower()
            tp = float(data.get("take_profit", 0))
            sl = float(data.get("stop_loss", 0))
            broker = str(data.get("broker", "ALPACA_PAPER")).upper()
            if not tk or qty <= 0 or tp <= 0 or sl <= 0:
                self._send_json(400, {"error": "Required: ticker, qty, take_profit, stop_loss"})
                return
            self._send_json(200, route_attach_oco(broker, tk, qty, exit_side, tp, sl))
        elif self.path == "/api/flatten-all":
            broker = str(data.get("broker", "ALPACA_PAPER")).upper()
            self._send_json(200, route_flatten_all(broker))
        elif self.path == "/api/lockout":
            mins = float(data.get("minutes", 15))
            reason = str(data.get("reason", f"Manual {int(mins)}m Session Risk Lockout"))
            flat_res = flatten_all_alpaca()
            RISK_STATE["lockout_until"] = time.time() + mins * 60
            RISK_STATE["lockout_reason"] = reason
            _save_risk_state()
            self._send_json(200, {"ok": True, "locked_minutes": mins, "reason": reason, "flattened": flat_res})
        elif self.path == "/api/unlock":
            RISK_STATE["lockout_until"] = 0.0
            RISK_STATE["lockout_reason"] = ""
            RISK_STATE["daily_loss_limit"] = 0.0
            _save_risk_state()
            self._send_json(200, {"ok": True, "unlocked": True})
        elif self.path == "/api/journal-export":
            self._send_json(200, export_journal_markdown())
        elif self.path == "/api/set-dll":
            RISK_STATE["daily_loss_limit"] = max(0.0, float(data.get("daily_loss_limit", 0)))
            _save_risk_state()
            self._send_json(200, {"ok": True, "daily_loss_limit": RISK_STATE["daily_loss_limit"]})
        elif self.path == "/api/smart-bid/start":
            self._send_json(200, start_smart_bid(
                ticker=str(data.get("ticker", "NVDA")),
                mode=str(data.get("mode", "TRAILING_DIP")),
                qty=float(data.get("qty", 10)),
                bounce_pct=float(data.get("bounce_pct", 0.35)),
                sl_pct=float(data.get("sl_pct", 3.0)),
                tp_pct=float(data.get("tp_pct", 6.0)),
                broker=str(data.get("broker", "ALPACA_PAPER")),
            ))
        elif self.path == "/api/smart-bid/stop":
            self._send_json(200, stop_smart_bid())
        elif self.path == "/api/auto-trader/start":
            self._send_json(200, start_auto_trader(
                mode=str(data.get("mode", "ALERT_CONFIRM")),
                profile=str(data.get("profile", "day")),
                min_rr=float(data.get("min_rr", 1.3)),
                risk_pct=float(data.get("risk_pct", 1.0)),
                max_positions=int(data.get("max_positions", 3)),
                broker=str(data.get("broker", "ALPACA_PAPER")),
                tickers=data.get("tickers"),
                ntfy_topic=str(data.get("ntfy_topic", "")),
            ))
        elif self.path == "/api/auto-trader/stop":
            self._send_json(200, stop_auto_trader())
        elif self.path == "/api/auto-trader/take":
            aid = int(data.get("alert_id", 0))
            if aid <= 0:
                self._send_json(400, {"ok": False, "error": "alert_id required"})
                return
            self._send_json(200, take_pending_alert(aid))
        elif self.path == "/api/auto-trader/dismiss":
            aid = int(data.get("alert_id", 0))
            if aid <= 0:
                self._send_json(400, {"ok": False, "error": "alert_id required"})
                return
            self._send_json(200, dismiss_pending_alert(aid))
        elif self.path == "/api/bots/mode":
            self._send_json(200, set_bot_mode(str(data.get("bot_id", "")), str(data.get("mode", "PAUSED"))))
        elif self.path == "/api/bots/config":
            self._send_json(200, update_fleet_config(**data))
        elif self.path == "/api/bots/approve":
            aid = int(data.get("alert_id", 0))
            if aid <= 0:
                self._send_json(400, {"ok": False, "error": "alert_id required"})
                return
            self._send_json(200, approve_fleet_alert(aid))
        elif self.path == "/api/bots/dismiss":
            aid = int(data.get("alert_id", 0))
            if aid <= 0:
                self._send_json(400, {"ok": False, "error": "alert_id required"})
                return
            self._send_json(200, dismiss_fleet_alert(aid))
        elif self.path == "/api/agent-desk/run":
            try:
                tk = str(data.get("ticker", "")).strip() or None
                self._send_json(200, run_scout_mission(force_ticker=tk))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif self.path == "/api/agent-desk/toggle":
            self._send_json(200, set_agent_desk_enabled(bool(data.get("enabled", True))))
        elif self.path == "/api/ai/model":
            res = set_active_model(str(data.get("model", "auto")))
            self._send_json(200 if res.get("ok") else 400, res)
        elif self.path == "/api/supabase/auth":
            res = sign_in_or_up(str(data.get("email", "")).strip().lower(), str(data.get("password", "")))
            self._send_json(200 if res.get("ok") else 400, res)
        elif self.path == "/api/supabase/sync":
            import byok_vault
            env = byok_vault._read_envelope()
            if not env:
                self._send_json(400, {"ok": False, "error": "No local vault envelope found in cache/."})
            else:
                res = push_vault_envelope(env)
                self._send_json(200 if res.get("ok") else 400, res)
        elif self.path == "/api/ai-chat":
            try:
                self._send_json(200, chat_with_copilot(
                    message=str(data.get("message", "")),
                    ticker=str(data.get("ticker", "NVDA")),
                    history=data.get("history") if isinstance(data.get("history"), list) else [],
                    include_live_context=bool(data.get("include_live_context", True)),
                    model_id=str(data.get("model") or "").strip() or None,
                ))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif self.path == "/api/ai-brief":
            tk = str(data.get("ticker", "NVDA")).split(":")[-1].upper()
            q = str(data.get("question", "")).strip()
            try:
                self._send_json(200, generate_ai_market_brief(tk, q))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif self.path == "/api/ai-report":
            tk = str(data.get("ticker", "NVDA")).split(":")[-1].upper()
            q = str(data.get("question", "")).strip()
            try:
                self._send_json(200, generate_deep_written_analysis(tk, q))
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
        elif self.path == "/api/ai-report-save":
            tk = str(data.get("ticker", "NVDA")).split(":")[-1].upper()
            md = str(data.get("markdown", ""))
            self._send_json(200, save_written_report(tk, md))
        elif self.path == "/api/auth/setup":
            email = str(data.get("email", "")).strip().lower()
            if email:
                import byok_vault
                byok_vault.VAULT_PATH = get_vault_path_for_email(email)
            res = setup_vault(
                email=email,
                passphrase=str(data.get("passphrase", "")),
                license_key=str(data.get("license_key", "")),
                accepted_disclaimer=bool(data.get("accepted_disclaimer", False)),
            )
            if res.get("ok"):
                tok = res["token"]
                res["is_master"] = is_master_email(email)
                self._send_json(200, res, set_cookie=f"sutra_session={tok}; Path=/; HttpOnly; SameSite=Strict")
            else:
                self._send_json(400, res)
        elif self.path == "/api/auth/unlock":
            email = str(data.get("email", "")).strip().lower()
            if email:
                import byok_vault
                byok_vault.VAULT_PATH = get_vault_path_for_email(email)
            res = unlock_vault(str(data.get("passphrase", "")))
            if res.get("ok"):
                tok = res["token"]
                res["is_master"] = is_master_email(res.get("email", ""))
                self._send_json(200, res, set_cookie=f"sutra_session={tok}; Path=/; HttpOnly; SameSite=Strict")
            else:
                self._send_json(401, res)
        elif self.path == "/api/master/mint-license":
            if self._require_vault_session():
                st = get_auth_status(self._get_session_token())
                if not is_master_email(st.get("email", "")):
                    self._send_json(403, {"ok": False, "error": "Master account required."})
                    return
                self._send_json(200, mint_commercial_license(str(data.get("tier", "PRO"))))
        elif self.path == "/api/auth/lock":
            res = lock_vault()
            self._send_json(200, res, set_cookie="sutra_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
        elif self.path == "/api/vault/save":
            if self._require_vault_session():
                res = save_vault_keys(
                    updates=data.get("keys") or {},
                    license_key=data.get("license_key"),
                    risk_defaults=data.get("risk_defaults"),
                )
                self._send_json(200 if res.get("ok") else 400, res)
        elif self.path == "/api/vault/import-env":
            if self._require_vault_session():
                self._send_json(200, import_system_env_to_vault())
        elif self.path == "/api/vault/test":
            if self._require_vault_session():
                self._send_json(200, test_provider_connection(str(data.get("provider", ""))))
        elif self.path == "/api/vault/wipe":
            if self._require_vault_session():
                res = wipe_vault()
                self._send_json(200, res, set_cookie="sutra_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
        else:
            self._send_json(404, {"error": "Not found"})


if __name__ == "__main__":
    host, port = "127.0.0.1", 8787
    _is_locked = lambda: RISK_STATE["lockout_until"] > time.time()
    set_risk_check_fn(_is_locked)
    set_fleet_risk_check_fn(_is_locked)
    start_ai_feed_worker()
    start_bot_fleet_worker()
    start_agent_desk_worker()
    print(f"SutraFlow Trading Cockpit v2.6 (Multi-Broker + Bot Fleet + AI Feed) -> http://{host}:{port}/")
    print(f"TradingView Webhook Endpoint -> http://{host}:{port}/tv-webhook")
    ThreadingHTTPServer((host, port), TradingHandler).serve_forever()

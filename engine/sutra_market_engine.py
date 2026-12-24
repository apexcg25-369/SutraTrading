"""
SutraFlow Market Intelligence Engine (Pinnacle Drive Edition)
Implements 5 upgrades:
1. Options Flow, Put/Call OI, IV, Max Pain & Unusual Vol/OI Scanner (yfinance)
2. Rate-Limit-Safe SQLite OHLCV Cache (Massive API)
3. Free SEC EDGAR XBRL CompanyFacts Financials (10-Q / 10-K)
4. RSI Mean-Reversion Backtester (Win Rate, Max Drawdown, Sharpe)
5. Portfolio Correlation Matrix & Non-Correlated Hedges (SPY, TLT, GLD)
"""

import json
import math
import os
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DB = os.path.join(BASE_DIR, "cache", "market_cache.db")
os.makedirs(os.path.dirname(CACHE_DB), exist_ok=True)

MASSIVE_BASE = "https://api.massive.com"
_CONTACT_EMAIL = os.environ.get("SUTRA_CONTACT_EMAIL", "support@sutraflow.app").strip()
SEC_HEADERS = {"User-Agent": f"SutraFlowResearch/1.0 ({_CONTACT_EMAIL})"}


def _get_massive_key() -> str:
    key = os.environ.get("MASSIVE_API_KEY")
    if not key:
        key = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", '[Environment]::GetEnvironmentVariable("MASSIVE_API_KEY", "User")'],
            text=True,
        ).strip()
        if key:
            os.environ["MASSIVE_API_KEY"] = key
    return key


def _init_db():
    conn = sqlite3.connect(CACHE_DB)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS ohlcv (
            ticker TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            fetched_on TEXT NOT NULL,
            PRIMARY KEY (ticker, trade_date)
        )"""
    )
    conn.commit()
    return conn


# ==============================================================================
# UPGRADE 2: RATE-LIMIT-SAFE SQLITE OHLCV CACHE (MASSIVE API)
# ==============================================================================
def get_ohlcv_cached(ticker: str, days: int = 730, force_refresh: bool = False) -> list[dict]:
    """Fetch OHLCV bars from local SQLite cache if fresh today, else pull from Massive API."""
    tk = ticker.upper()
    today_str = date.today().isoformat()
    conn = _init_db()
    if not force_refresh:
        cur = conn.execute(
            "SELECT trade_date, open, high, low, close, volume, fetched_on FROM ohlcv WHERE ticker=? ORDER BY trade_date ASC",
            (tk,),
        )
        rows = cur.fetchall()
        if rows and rows[-1][6] == today_str and len(rows) >= min(200, int(days * 0.55)):
            conn.close()
            return [
                {"date": r[0], "o": r[1], "h": r[2], "l": r[3], "c": r[4], "v": r[5]}
                for r in rows
            ]

    key = _get_massive_key()
    start_d = (date.today() - timedelta(days=days)).isoformat()
    url = f"{MASSIVE_BASE}/v2/aggs/ticker/{tk}/range/1/day/{start_d}/{today_str}?adjusted=true&sort=asc&limit=5000"

    for attempt in range(3):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            bars = data.get("results", [])
            for b in bars:
                dt = datetime.utcfromtimestamp(b["t"] / 1000.0).strftime("%Y-%m-%d")
                conn.execute(
                    "INSERT OR REPLACE INTO ohlcv (ticker, trade_date, open, high, low, close, volume, fetched_on) VALUES (?,?,?,?,?,?,?,?)",
                    (tk, dt, b["o"], b["h"], b["l"], b["c"], b["v"], today_str),
                )
            conn.commit()
            conn.close()
            return [
                {
                    "date": datetime.utcfromtimestamp(b["t"] / 1000.0).strftime("%Y-%m-%d"),
                    "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"],
                }
                for b in bars
            ]
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(25)
                continue
            conn.close()
            raise RuntimeError(f"Massive API error for {tk}: {e.code} {e.reason}")
    conn.close()
    return []


# ==============================================================================
# UPGRADE 1: OPTIONS FLOW, PUT/CALL OI, IV, MAX PAIN & UNUSUAL VOL/OI (YFINANCE)
# ==============================================================================
_YAHOO_CRUMB_CACHE: dict = {"opener": None, "crumb": "", "ts": 0.0}


def _yahoo_options_raw(ticker: str, date_ts: int | None = None) -> dict:
    """Fetch Yahoo Finance optionChain JSON using Python's native Windows SSL urllib (bypasses curl_cffi cert bug)."""
    import http.cookiejar
    import urllib.parse

    now = time.time()
    if not _YAHOO_CRUMB_CACHE["opener"] or (now - _YAHOO_CRUMB_CACHE["ts"]) > 1800:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        opener.addheaders = [("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")]
        try:
            opener.open("https://fc.yahoo.com", timeout=6).read()
        except Exception:
            pass
        crumb = opener.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=6).read().decode("utf-8")
        _YAHOO_CRUMB_CACHE.update({"opener": opener, "crumb": crumb, "ts": now})

    opener = _YAHOO_CRUMB_CACHE["opener"]
    crumb = urllib.parse.quote(_YAHOO_CRUMB_CACHE["crumb"])
    dt_q = f"&date={date_ts}" if date_ts else ""
    url = f"https://query2.finance.yahoo.com/v7/finance/options/{ticker.upper()}?crumb={crumb}{dt_q}"
    raw = opener.open(url, timeout=8).read().decode("utf-8")
    res = json.loads(raw).get("optionChain", {}).get("result") or []
    return res[0] if res else {}


def fetch_options_flow(ticker: str, vol_oi_threshold: float = 1.25, min_vol: int = 100) -> dict:
    """Pull nearest expiration option chain via native urllib and flag unusual Vol/OI contracts."""
    from datetime import timezone
    tk = ticker.upper()
    try:
        res = _yahoo_options_raw(tk)
    except Exception as e:
        return {"ticker": tk, "error": str(e)}
    opts = res.get("options") or []
    if not opts:
        return {"ticker": tk, "error": "No options available"}

    exp_ts = opts[0].get("expirationDate", 0)
    exp = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%d") if exp_ts else ""
    calls = opts[0].get("calls") or []
    puts = opts[0].get("puts") or []

    call_vol = sum(int(c.get("volume") or 0) for c in calls)
    put_vol = sum(int(p.get("volume") or 0) for p in puts)
    call_oi = sum(int(c.get("openInterest") or 0) for c in calls)
    put_oi = sum(int(p.get("openInterest") or 0) for p in puts)

    pc_vol_ratio = round(put_vol / call_vol, 2) if call_vol > 0 else None
    pc_oi_ratio = round(put_oi / call_oi, 2) if call_oi > 0 else None

    c_ivs = [float(c["impliedVolatility"]) for c in calls if c.get("impliedVolatility") is not None]
    p_ivs = [float(p["impliedVolatility"]) for p in puts if p.get("impliedVolatility") is not None]
    avg_call_iv = round(sum(c_ivs) / len(c_ivs) * 100, 1) if c_ivs else None
    avg_put_iv = round(sum(p_ivs) / len(p_ivs) * 100, 1) if p_ivs else None

    strikes = sorted({float(c["strike"]) for c in calls} | {float(p["strike"]) for p in puts})
    max_pain_strike = None
    min_pain_val = float("inf")
    for s in strikes:
        c_pain = sum(max(0.0, s - float(c["strike"])) * (c.get("openInterest") or 0) for c in calls)
        p_pain = sum(max(0.0, float(p["strike"]) - s) * (p.get("openInterest") or 0) for p in puts)
        total_pain = c_pain + p_pain
        if total_pain < min_pain_val:
            min_pain_val = total_pain
            max_pain_strike = s

    unusual = []
    for side, rows in [("CALL", calls), ("PUT", puts)]:
        for row in rows:
            vol = int(row.get("volume") or 0)
            oi = int(row.get("openInterest") or 0)
            if vol >= min_vol and oi > 0 and (vol / oi) >= vol_oi_threshold:
                unusual.append({
                    "side": side,
                    "strike": float(row["strike"]),
                    "last": round(float(row.get("lastPrice") or 0), 2),
                    "vol": vol,
                    "oi": oi,
                    "vol_oi": round(vol / oi, 2),
                    "iv_pct": round(float(row.get("impliedVolatility") or 0) * 100, 1),
                })
    unusual.sort(key=lambda x: x["vol_oi"], reverse=True)

    return {
        "ticker": tk,
        "expiration": exp,
        "call_vol": call_vol,
        "put_vol": put_vol,
        "pc_vol_ratio": pc_vol_ratio,
        "call_oi": call_oi,
        "put_oi": put_oi,
        "pc_oi_ratio": pc_oi_ratio,
        "avg_call_iv_pct": avg_call_iv,
        "avg_put_iv_pct": avg_put_iv,
        "max_pain": max_pain_strike,
        "unusual_count": len(unusual),
        "top_unusual": unusual[:5],
    }


def fetch_intraday_tilt_and_whales(ticker: str) -> dict:
    """Compute Intraday Buy/Sell Order-Flow Tilt % and flag Big Stock / Whale volume spikes via Alpaca IEX."""
    from datetime import timezone
    tk = ticker.upper()
    key, sec = _get_alpaca_keys()
    bars = []
    timeframe = "1m"
    if key and sec:
        end = datetime.now(timezone.utc)
        for tf_api, days_back, tf_lbl in [("1Min", 2, "1m"), ("5Min", 5, "5m")]:
            start = end - timedelta(days=days_back)
            url = (
                f"https://data.alpaca.markets/v2/stocks/{tk}/bars"
                f"?timeframe={tf_api}&start={start.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                f"&end={end.strftime('%Y-%m-%dT%H:%M:%SZ')}&limit=500&feed=iex&adjustment=raw"
            )
            req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
            try:
                with urllib.request.urlopen(req, timeout=8) as r:
                    raw_bars = json.loads(r.read().decode("utf-8")).get("bars") or []
                if len(raw_bars) >= 5:
                    bars = raw_bars[-120:]
                    timeframe = tf_lbl
                    break
            except Exception:
                continue

    if not bars:
        return {"ok": False, "ticker": tk, "error": "No Alpaca intraday bars available"}

    buy_vol, sell_vol = 0.0, 0.0
    buy_dollars, sell_dollars = 0.0, 0.0
    vols = [float(b.get("v") or 0) for b in bars]
    avg_vol = sum(vols) / max(1, len(vols))

    whales = []
    for b in bars:
        o, c, v = float(b["o"]), float(b["c"]), float(b.get("v") or 0)
        if v <= 0:
            continue
        is_buy = c >= o
        notional = v * c
        if is_buy:
            buy_vol += v
            buy_dollars += notional
        else:
            sell_vol += v
            sell_dollars += notional

        mult = v / avg_vol if avg_vol > 0 else 1.0
        if mult >= 1.8 or notional >= 2_000_000:
            t_str = str(b.get("t", ""))[11:16]
            whales.append({
                "time": t_str,
                "side": "BUY INFLOW" if is_buy else "SELL OUTFLOW",
                "price": round(c, 2),
                "shares": int(v),
                "notional": round(notional, 0),
                "vol_mult": round(mult, 2),
                "tier": "WHALE" if (mult >= 3.0 or notional >= 5_000_000) else "BLOCK",
            })

    total_vol = buy_vol + sell_vol
    buy_pct = round((buy_vol / total_vol) * 100, 1) if total_vol > 0 else 50.0
    sell_pct = round(100.0 - buy_pct, 1)
    whales.sort(key=lambda x: x["notional"], reverse=True)

    return {
        "ok": True,
        "ticker": tk,
        "timeframe": timeframe,
        "bars": len(bars),
        "buy_pct": buy_pct,
        "sell_pct": sell_pct,
        "buy_dollars": round(buy_dollars, 0),
        "sell_dollars": round(sell_dollars, 0),
        "net_delta_dollars": round(buy_dollars - sell_dollars, 0),
        "stock_whales": whales[:15],
    }


def fetch_unusual_options_flow(ticker: str, max_exps: int = 2) -> dict:
    """SutraFlow Unusual Options Flow ranked by estimated dollar premium across nearest expirations."""
    from datetime import timezone
    tk = ticker.upper()
    try:
        res0 = _yahoo_options_raw(tk)
    except Exception as e:
        return {"ok": False, "ticker": tk, "error": str(e), "contracts": []}
    exp_dates = (res0.get("expirationDates") or [])[:max_exps]
    if not exp_dates:
        return {"ok": False, "ticker": tk, "error": "No options chain available", "contracts": []}

    contracts = []
    call_prem_total = 0.0
    put_prem_total = 0.0
    exp_labels = []

    for idx, exp_ts in enumerate(exp_dates):
        exp = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%d")
        exp_labels.append(exp)
        try:
            r_exp = res0 if idx == 0 else _yahoo_options_raw(tk, date_ts=exp_ts)
            opts = (r_exp.get("options") or [{}])[0]
        except Exception:
            continue
        for side, rows in [("CALL", opts.get("calls") or []), ("PUT", opts.get("puts") or [])]:
            for row in rows:
                vol = int(row.get("volume") or 0)
                oi = int(row.get("openInterest") or 0)
                last = float(row.get("lastPrice") or 0)
                if vol < 25 or last <= 0:
                    continue
                prem = vol * last * 100.0
                if side == "CALL":
                    call_prem_total += prem
                else:
                    put_prem_total += prem
                vol_oi = round(vol / oi, 2) if oi > 0 else float(vol)
                tier = "WHALE" if prem >= 100_000 else ("UNUSUAL" if vol_oi >= 1.5 else "ACTIVE")
                contracts.append({
                    "exp": exp,
                    "side": side,
                    "strike": float(row["strike"]),
                    "last": round(last, 2),
                    "vol": vol,
                    "oi": oi,
                    "vol_oi": vol_oi,
                    "iv_pct": round(float(row.get("impliedVolatility") or 0) * 100, 1),
                    "premium": round(prem, 0),
                    "tier": tier,
                })

    contracts.sort(key=lambda x: x["premium"], reverse=True)
    tot_prem = call_prem_total + put_prem_total
    call_pct = round((call_prem_total / tot_prem) * 100, 1) if tot_prem > 0 else 50.0
    return {
        "ok": True,
        "ticker": tk,
        "expirations": exp_labels,
        "call_premium": round(call_prem_total, 0),
        "put_premium": round(put_prem_total, 0),
        "call_pct": call_pct,
        "put_pct": round(100.0 - call_pct, 1),
        "contracts": contracts[:15],
    }


DEFAULT_FLOW_UNIVERSE = [
    "NVDA", "SPY", "QQQ", "TSLA", "AAPL", "AMD", "META", "MSFT",
    "AMZN", "AVGO", "PLTR", "MRVL", "SITM", "COIN", "MU", "NFLX",
]
_MARKET_FLOW_CACHE: dict = {"key": "", "ts": 0.0, "data": None}


def fetch_marketwide_order_flow_tape(tickers: list[str] | None = None, cache_ttl: int = 12) -> dict:
    """Scan a multi-stock universe in parallel and return a unified SutraFlow Order Flow Tape of Options + Stock Whales."""
    from concurrent.futures import ThreadPoolExecutor

    syms = [s.strip().upper() for s in (tickers or DEFAULT_FLOW_UNIVERSE) if s.strip()]
    cache_key = ",".join(syms)
    now_ts = time.time()
    if _MARKET_FLOW_CACHE["key"] == cache_key and (now_ts - _MARKET_FLOW_CACHE["ts"]) < cache_ttl and _MARKET_FLOW_CACHE["data"]:
        return _MARKET_FLOW_CACHE["data"]

    def _scan_one(sym: str) -> dict:
        opt = {}
        stk = {}
        try:
            opt = fetch_unusual_options_flow(sym, max_exps=1)
        except Exception:
            opt = {"ok": False}
        try:
            stk = fetch_intraday_tilt_and_whales(sym)
        except Exception:
            stk = {"ok": False}
        return {"ticker": sym, "opt": opt, "stk": stk}

    tape = []
    tot_call_prem = 0.0
    tot_put_prem = 0.0
    per_ticker_net = {}

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_scan_one, syms))

    for item in results:
        sym = item["ticker"]
        opt = item["opt"]
        stk = item["stk"]
        net_bull = 0.0
        if opt.get("ok"):
            cp = float(opt.get("call_premium", 0))
            pp = float(opt.get("put_premium", 0))
            tot_call_prem += cp
            tot_put_prem += pp
            net_bull += (cp - pp)
            for c in opt.get("contracts", [])[:8]:
                prem = float(c["premium"])
                tier = "MEGA WHALE" if prem >= 1_000_000 else c["tier"]
                tape.append({
                    "ticker": sym,
                    "kind": "OPT",
                    "side": c["side"],
                    "sentiment": "BULLISH" if c["side"] == "CALL" else "BEARISH",
                    "exp_or_time": c["exp"],
                    "strike_or_px": f"${c['strike']:.2f} @ ${c['last']:.2f}",
                    "size": c["vol"],
                    "oi_or_mult": f"OI {c['oi']:,}",
                    "vol_oi": c["vol_oi"],
                    "notional": prem,
                    "iv_pct": c["iv_pct"],
                    "tier": tier,
                })
        if stk.get("ok"):
            for w in stk.get("stock_whales", [])[:4]:
                is_buy = "BUY" in w["side"]
                notional = float(w["notional"])
                net_bull += notional if is_buy else -notional
                tape.append({
                    "ticker": sym,
                    "kind": "STOCK",
                    "side": "BUY" if is_buy else "SELL",
                    "sentiment": "BULLISH" if is_buy else "BEARISH",
                    "exp_or_time": w["time"],
                    "strike_or_px": f"${w['price']:.2f}",
                    "size": w["shares"],
                    "oi_or_mult": f"{w['vol_mult']}x vol",
                    "vol_oi": w["vol_mult"],
                    "notional": notional,
                    "iv_pct": None,
                    "tier": "MEGA WHALE" if notional >= 25_000_000 else w["tier"],
                })
        per_ticker_net[sym] = round(net_bull, 0)

    tape.sort(key=lambda x: x["notional"], reverse=True)
    tot_prem = tot_call_prem + tot_put_prem
    call_pct = round((tot_call_prem / tot_prem) * 100, 1) if tot_prem > 0 else 50.0
    ranked_syms = sorted(per_ticker_net.items(), key=lambda kv: kv[1], reverse=True)

    payload = {
        "ok": True,
        "scanned_count": len(syms),
        "tickers": syms,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
        "call_premium": round(tot_call_prem, 0),
        "put_premium": round(tot_put_prem, 0),
        "call_pct": call_pct,
        "put_pct": round(100.0 - call_pct, 1),
        "top_bullish": ranked_syms[0] if ranked_syms else None,
        "top_bearish": ranked_syms[-1] if ranked_syms else None,
        "tape": tape[:120],
    }
    _MARKET_FLOW_CACHE.update({"key": cache_key, "ts": now_ts, "data": payload})
    return payload


_LIVE_STATE: dict = {
    "last_trade_id": {},
    "prev_opt_vol": {},
    "last_opt_scan": 0.0,
    "ring": [],
}


def _get_alpaca_keys() -> tuple[str, str]:
    k = os.environ.get("ALPACA_API_KEY", "")
    s = os.environ.get("ALPACA_SECRET_KEY", "")
    if not k or not s:
        try:
            k = subprocess.check_output(["powershell", "-NoProfile", "-Command", '[Environment]::GetEnvironmentVariable("ALPACA_API_KEY", "User")'], text=True).strip()
            s = subprocess.check_output(["powershell", "-NoProfile", "-Command", '[Environment]::GetEnvironmentVariable("ALPACA_SECRET_KEY", "User")'], text=True).strip()
            if k:
                os.environ["ALPACA_API_KEY"] = k
            if s:
                os.environ["ALPACA_SECRET_KEY"] = s
        except Exception:
            pass
    return k, s


BROAD_MARKET_UNIVERSE = [
    "SPY", "QQQ", "IWM", "DIA", "NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL",
    "TSLA", "AVGO", "AMD", "NFLX", "PLTR", "COIN", "MU", "MRVL", "SITM", "SMCI",
    "ARM", "CRM", "ORCL", "ADBE", "JPM", "BAC", "GS", "V", "MA", "UNH",
    "LLY", "XOM", "CVX", "CAT", "BA", "DIS", "COST", "WMT", "HD", "LOW",
    "UBER", "ABNB", "SHOP", "SNOW", "CRWD", "PANW", "GLD", "SLV", "TLT", "XLF",
]


def fetch_live_stream_prints(tickers: list[str] | None = None, stock_only: bool = False) -> dict:
    """
    Pseudo-Live Streaming Tape Converter ($0/mo):
    1. Polls Alpaca real-time IEX snapshots in ONE single batch call (~200ms) for both
       latestTrade + latestQuote across up to 60 market-wide tickers.
    2. When stock_only=False, diffs options contract volume every 18s (delta_vol > 0).
    """
    syms = [s.strip().upper() for s in (tickers or BROAD_MARKET_UNIVERSE) if s.strip()][:60]
    sym_csv = ",".join(syms)
    now_str = datetime.now().strftime("%H:%M:%S")
    new_prints = []

    # 1. Single-call Alpaca snapshots (latestTrade + latestQuote in ONE HTTP round-trip!)
    key, secret = _get_alpaca_keys()
    if key and secret and syms:
        headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
        snaps = {}
        try:
            req_s = urllib.request.Request(f"https://data.alpaca.markets/v2/stocks/snapshots?symbols={sym_csv}&feed=iex", headers=headers)
            with urllib.request.urlopen(req_s, timeout=6) as r:
                snaps = json.loads(r.read().decode("utf-8"))
        except Exception:
            pass

        for sym, snap in snaps.items():
            tr = snap.get("latestTrade") or {}
            q = snap.get("latestQuote") or {}
            tid = f"{tr.get('i','')}_{tr.get('t','')}"
            if not tid or _LIVE_STATE["last_trade_id"].get(sym) == tid:
                continue
            _LIVE_STATE["last_trade_id"][sym] = tid
            px = float(tr.get("p") or 0)
            sz = int(tr.get("s") or 0)
            if px <= 0 or sz <= 0:
                continue
            bp = float(q.get("bp") or 0)
            ap = float(q.get("ap") or 0)
            mid = (bp + ap) / 2.0 if (bp > 0 and ap > 0) else px
            if ap > 0 and px >= ap:
                side, tag = "BUY", "AT ASK"
            elif bp > 0 and px <= bp:
                side, tag = "SELL", "AT BID"
            else:
                side, tag = ("BUY", "ABOVE MID") if px >= mid else ("SELL", "BELOW MID")
            notional = round(px * sz, 2)
            tier = "MEGA WHALE" if notional >= 250_000 else ("WHALE" if notional >= 50_000 else ("BLOCK" if notional >= 10_000 else "LIVE PRINT"))
            new_prints.append({
                "id": f"STK_{sym}_{tid}",
                "ticker": sym,
                "kind": "STOCK",
                "side": side,
                "sentiment": "BULLISH" if side == "BUY" else "BEARISH",
                "exp_or_time": now_str,
                "strike_or_px": f"${px:.2f} ({tag})",
                "size": sz,
                "oi_or_mult": "IEX LIVE",
                "vol_oi": 1.0,
                "notional": notional,
                "iv_pct": None,
                "tier": tier,
                "is_new": True,
            })

    # 2. Delta-Volume Options Print Converter (every 18s, skipped on 1s/3s stock_only sidebar ticks)
    now_ts = time.time()
    if not stock_only and (now_ts - _LIVE_STATE["last_opt_scan"]) >= 18.0:
        _LIVE_STATE["last_opt_scan"] = now_ts
        from concurrent.futures import ThreadPoolExecutor

        def _opt_only(sym: str):
            try:
                return sym, fetch_unusual_options_flow(sym, max_exps=1)
            except Exception:
                return sym, {"ok": False}

        with ThreadPoolExecutor(max_workers=8) as ex:
            opt_results = list(ex.map(_opt_only, syms[:10]))

        for sym, opt in opt_results:
            if not opt.get("ok"):
                continue
            for c in opt.get("contracts", [])[:12]:
                ckey = f"{sym}_{c['exp']}_{c['side']}_{c['strike']}"
                cur_vol = int(c["vol"])
                prev_vol = _LIVE_STATE["prev_opt_vol"].get(ckey)
                _LIVE_STATE["prev_opt_vol"][ckey] = cur_vol
                if prev_vol is not None and cur_vol > prev_vol:
                    dvol = cur_vol - prev_vol
                    dprem = round(dvol * float(c["last"]) * 100.0, 0)
                    if dprem >= 2_500:
                        tier = "MEGA WHALE" if dprem >= 250_000 else ("WHALE" if dprem >= 50_000 else "⚡ NEW PRINT")
                        new_prints.append({
                            "id": f"OPT_{ckey}_{cur_vol}",
                            "ticker": sym,
                            "kind": "OPT",
                            "side": c["side"],
                            "sentiment": "BULLISH" if c["side"] == "CALL" else "BEARISH",
                            "exp_or_time": f"{now_str} ({c['exp'][5:]})",
                            "strike_or_px": f"${c['strike']:.2f} @ ${c['last']:.2f}",
                            "size": dvol,
                            "oi_or_mult": f"OI {c['oi']:,}",
                            "vol_oi": c["vol_oi"],
                            "notional": dprem,
                            "iv_pct": c["iv_pct"],
                            "tier": tier,
                            "is_new": True,
                        })

    # Prepend new prints to rolling ring (newest first)
    if new_prints:
        new_prints.sort(key=lambda x: x["notional"], reverse=True)
        for old in _LIVE_STATE["ring"]:
            old["is_new"] = False
        _LIVE_STATE["ring"] = (new_prints + _LIVE_STATE["ring"])[:150]

    return {
        "ok": True,
        "updated_at": now_str,
        "new_count": len(new_prints),
        "stream": _LIVE_STATE["ring"],
    }


def fetch_live_tickers(tickers: list[str] | None = None) -> dict:
    """Pull real-time Alpaca IEX Snapshots (price, % change, volume) in 1 single batch call (~150ms)."""
    syms = [s.strip().upper() for s in (tickers or ["NVDA", "SITM", "AVGO", "AMD", "MRVL", "SPY", "QQQ", "TSLA", "TLT", "GLD"]) if s.strip()][:20]
    key, secret = _get_alpaca_keys()
    if not key or not secret:
        # Zero-key fallback: parallel Yahoo v8 chart meta (~300ms) so live tickers & chart always tick
        from concurrent.futures import ThreadPoolExecutor
        def _yf_one(sym: str) -> dict:
            try:
                u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1m&includePrePost=true"
                rq = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(rq, timeout=5) as r:
                    meta = (json.loads(r.read().decode("utf-8")).get("chart") or {}).get("result", [{}])[0].get("meta") or {}
                px = float(meta.get("regularMarketPrice") or 0)
                prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or px)
                chg = round(px - prev, 2) if (px and prev) else 0.0
                chg_pct = round(((px - prev) / prev) * 100, 2) if (px and prev) else 0.0
                vol = int(meta.get("regularMarketVolume") or 0)
                return {"symbol": sym, "price": round(px, 2), "chg": chg, "chg_pct": chg_pct, "vol": vol}
            except Exception:
                return {"symbol": sym, "price": 0.0, "chg": 0.0, "chg_pct": 0.0, "vol": 0}
        with ThreadPoolExecutor(max_workers=8) as ex:
            rows = [r for r in ex.map(_yf_one, syms) if r["price"] > 0]
        return {"ok": True, "source": "yahoo_live", "updated_at": datetime.now().strftime("%H:%M:%S"), "tickers": rows}
    url = f"https://data.alpaca.markets/v2/stocks/snapshots?symbols={','.join(syms)}&feed=iex"
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            snaps = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}

    rows = []
    for sym in syms:
        s = snaps.get(sym) or {}
        lt = s.get("latestTrade") or {}
        db = s.get("dailyBar") or {}
        pb = s.get("prevDailyBar") or {}
        px = float(lt.get("p") or db.get("c") or 0)
        prev = float(pb.get("c") or db.get("o") or px)
        chg = round(px - prev, 2) if (px and prev) else 0.0
        chg_pct = round(((px - prev) / prev) * 100, 2) if (px and prev) else 0.0
        vol = int(db.get("v") or 0)
        rows.append({"symbol": sym, "price": round(px, 2), "chg": chg, "chg_pct": chg_pct, "vol": vol})
    return {"ok": True, "updated_at": datetime.now().strftime("%H:%M:%S"), "tickers": rows}


def fetch_chart_candles(ticker: str, tf: str = "5m") -> list[dict]:
    """
    Fetch real-time intraday (1m, 5m, 15m, 1h) or daily (1d) candlesticks for Lightweight Charts.
    Uses Alpaca IEX real-time bars first (no 15m delay!), falling back to yfinance/Massive cache.
    """
    tk = ticker.upper()
    tf_norm = tf.lower().strip()
    if tf_norm in ("1d", "d", "daily"):
        bars = get_ohlcv_cached(tk, days=180)
        return [{"time": b["date"], "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"], "volume": float(b.get("v") or 0)} for b in bars]

    alpaca_tf_map = {
        "1m": ("1Min", 2),
        "5m": ("5Min", 5),
        "15m": ("15Min", 10),
        "1h": ("1Hour", 30),
    }
    atf, lookback_days = alpaca_tf_map.get(tf_norm, ("5Min", 5))
    key, secret = _get_alpaca_keys()
    alpaca_out: list[dict] = []
    if key and secret:
        start_iso = (date.today() - timedelta(days=lookback_days)).isoformat() + "T00:00:00Z"
        url = f"https://data.alpaca.markets/v2/stocks/{tk}/bars?timeframe={atf}&start={start_iso}&limit=500&feed=iex"
        req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                bars = json.loads(r.read().decode("utf-8")).get("bars") or []
            if bars:
                for b in bars:
                    ts = int(datetime.fromisoformat(b["t"].replace("Z", "+00:00")).timestamp())
                    alpaca_out.append({"time": ts, "open": float(b["o"]), "high": float(b["h"]), "low": float(b["l"]), "close": float(b["c"]), "volume": float(b.get("v") or 0)})
                # During Regular Trading Hours, Alpaca IEX is fresh (<10m old) -> return immediately
                if alpaca_out and (time.time() - alpaca_out[-1]["time"]) < 600:
                    return alpaca_out
        except Exception:
            pass

    # Extended Hours (Pre-Market 4:00 AM - 9:30 AM ET & After-Hours 4:00 PM - 8:00 PM ET) + Zero-Dep Fallback
    tf_sec_map = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
    tf_sec = tf_sec_map.get(tf_norm, 300)
    try:
        yf_range = "1d" if tf_norm == "1m" else ("5d" if tf_norm in ("5m", "15m") else "1mo")
        yf_iv = tf_norm if tf_norm in ("1m", "5m", "15m", "1h", "1d") else "5m"
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{tk}?range={yf_range}&interval={yf_iv}&includePrePost=true"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
        res = (data.get("chart") or {}).get("result") or []
        if res:
            r0 = res[0]
            ts_list = r0.get("timestamp") or []
            q = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
            opens, highs, lows, closes, vols = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or [], q.get("volume") or []
            out = []
            for i, t in enumerate(ts_list):
                o = opens[i] if i < len(opens) else None
                h = highs[i] if i < len(highs) else None
                l = lows[i] if i < len(lows) else None
                c = closes[i] if i < len(closes) else None
                v = vols[i] if i < len(vols) else 0
                if None in (o, h, l, c):
                    continue
                bucket_ts = (int(t) // tf_sec) * tf_sec
                fo, fh, fl, fc, fv = float(o), float(h), float(l), float(c), float(v or 0)
                if out and out[-1]["time"] == bucket_ts:
                    # Merge live in-progress tick into the active timeframe candle (no separated dashes)
                    cur = out[-1]
                    cur["high"] = max(cur["high"], fh, fc)
                    cur["low"] = min(cur["low"], fl, fc)
                    cur["close"] = fc
                    cur["volume"] = max(cur["volume"], fv)
                else:
                    out.append({"time": bucket_ts, "open": fo, "high": fh, "low": fl, "close": fc, "volume": fv})
            if out:
                return out
    except Exception:
        pass

    return alpaca_out


# ==============================================================================
# UPGRADE 3: FREE SEC EDGAR XBRL COMPANYFACTS (10-Q / 10-K)
# ==============================================================================
def fetch_sec_edgar_financials(ticker: str) -> dict:
    """Fetch latest Revenue and Net Income facts from SEC EDGAR XBRL API."""
    tk = ticker.upper()
    req_map = urllib.request.Request("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS)
    with urllib.request.urlopen(req_map, timeout=15) as r:
        cmap = json.loads(r.read().decode("utf-8"))

    cik = None
    for entry in cmap.values():
        if entry.get("ticker") == tk:
            cik = str(entry["cik_str"]).zfill(10)
            break
    if not cik:
        return {"ticker": tk, "error": "CIK not found"}

    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    req_facts = urllib.request.Request(url, headers=SEC_HEADERS)
    with urllib.request.urlopen(req_facts, timeout=20) as r:
        facts = json.loads(r.read().decode("utf-8"))

    us_gaap = facts.get("facts", {}).get("us-gaap", {})

    def latest_quarterly(tags):
        for tag in tags:
            units = us_gaap.get(tag, {}).get("units", {}).get("USD", [])
            q_items = [u for u in units if u.get("form") in ("10-Q", "10-K") and u.get("frame", "").endswith(("Q1", "Q2", "Q3", "Q4"))]
            if q_items:
                q_items.sort(key=lambda x: x.get("end", ""), reverse=True)
                top = q_items[0]
                return {"tag": tag, "val_m": round(top["val"] / 1e6, 2), "end": top.get("end"), "frame": top.get("frame"), "filed": top.get("filed")}
        return None

    rev = latest_quarterly(["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"])
    ni = latest_quarterly(["NetIncomeLoss"])
    return {"ticker": tk, "cik": cik, "latest_revenue": rev, "latest_net_income": ni}


# ==============================================================================
# UPGRADE 4: RSI MEAN-REVERSION BACKTESTER (2-YEAR MASSIVE BARS)
# ==============================================================================
def _calc_rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    avg_g = sum(max(d, 0.0) for d in deltas[:period]) / period
    avg_l = sum(max(-d, 0.0) for d in deltas[:period]) / period
    out[period] = 100.0 if avg_l == 0 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    for i in range(period + 1, len(closes)):
        d = deltas[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if avg_l == 0 else 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    return out


def backtest_rsi_mean_reversion(ticker: str, rsi_entry: float = 35.0, rsi_exit: float = 55.0, stop_loss_pct: float = 0.08, max_hold_days: int = 20) -> dict:
    """Backtest RSI mean-reversion on cached 2-year daily bars."""
    bars = get_ohlcv_cached(ticker, days=730)
    closes = [b["c"] for b in bars]
    rsis = _calc_rsi_series(closes, 14)

    trades = []
    in_pos = False
    entry_price = 0.0
    entry_idx = 0

    for i in range(15, len(closes)):
        c = closes[i]
        r = rsis[i]
        if r is None:
            continue
        if not in_pos:
            if r < rsi_entry:
                in_pos = True
                entry_price = c
                entry_idx = i
        else:
            ret = (c / entry_price) - 1.0
            held = i - entry_idx
            if r > rsi_exit or ret <= -stop_loss_pct or held >= max_hold_days:
                trades.append(round(ret * 100, 2))
                in_pos = False

    if not trades:
        return {"ticker": ticker.upper(), "trades": 0, "win_rate_pct": 0.0, "avg_ret_pct": 0.0, "max_dd_pct": 0.0, "sharpe": 0.0}

    wins = sum(1 for t in trades if t > 0)
    avg_r = sum(trades) / len(trades)
    std_r = math.sqrt(sum((t - avg_r) ** 2 for t in trades) / len(trades)) or 1e-6
    sharpe = round((avg_r / std_r) * math.sqrt(12), 2)  # approx annualized trade Sharpe
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    for t in trades:
        equity *= (1.0 + t / 100.0)
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)

    return {
        "ticker": ticker.upper(),
        "bars": len(closes),
        "trades": len(trades),
        "win_rate_pct": round(wins / len(trades) * 100, 1),
        "avg_ret_pct": round(avg_r, 2),
        "total_compounded_pct": round((equity - 1.0) * 100, 1),
        "max_dd_pct": round(max_dd * 100, 1),
        "sharpe": sharpe,
    }


# ==============================================================================
# UPGRADE 5: CORRELATION MATRIX & NON-CORRELATED HEDGES (SPY, TLT, GLD)
# ==============================================================================
def compute_correlation_matrix(tickers: list[str], days: int = 365) -> dict:
    """Compute pairwise Pearson correlation of daily returns across tickers + hedges."""
    ret_map = {}
    for tk in tickers:
        bars = get_ohlcv_cached(tk, days=days)
        rets = {}
        for i in range(1, len(bars)):
            rets[bars[i]["date"]] = (bars[i]["c"] / bars[i - 1]["c"]) - 1.0
        ret_map[tk.upper()] = rets

    matrix = {}
    for t1 in tickers:
        u1 = t1.upper()
        matrix[u1] = {}
        for t2 in tickers:
            u2 = t2.upper()
            common = sorted(set(ret_map[u1].keys()) & set(ret_map[u2].keys()))
            if len(common) < 20:
                matrix[u1][u2] = None
                continue
            x = [ret_map[u1][d] for d in common]
            y = [ret_map[u2][d] for d in common]
            mx, my = sum(x) / len(x), sum(y) / len(y)
            cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
            sx = math.sqrt(sum((a - mx) ** 2 for a in x))
            sy = math.sqrt(sum((b - my) ** 2 for b in y))
            matrix[u1][u2] = round(cov / (sx * sy), 2) if (sx > 0 and sy > 0) else 0.0
    return matrix

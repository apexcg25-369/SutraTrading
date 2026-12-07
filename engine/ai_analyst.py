"""
SutraFlow AI Market Guide & Institutional Tape-Reader
Layer 1: Zero-latency parallel quant synthesis (Technicals + Dealer GEX + Intraday Tilt + Options Flow + Live Position).
Layer 2: Auto-upgrades with local Ollama (RTX 4090) or cloud LLM (GEMINI_API_KEY / NEBIUS_API_KEY / OPENAI_API_KEY) when available.
"""

import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from broker_bridge import _get_env, get_alpaca_orders, get_alpaca_positions
from gex_engine import compute_gex_profile
from sutra_market_engine import (
    _calc_rsi_series,
    fetch_intraday_tilt_and_whales,
    fetch_unusual_options_flow,
    get_ohlcv_cached,
)

_BRIEF_CACHE: dict[str, tuple[float, dict]] = {}


def _fmt_usd(v: float) -> str:
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e9:
        return f"{sign}${a/1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a/1e6:.2f}M"
    if a >= 1e3:
        return f"{sign}${a/1e3:.1f}K"
    return f"{sign}${a:.0f}"


def _try_llm_answer(ticker: str, snapshot: dict, question: str) -> tuple[str | None, str]:
    """Optional Layer 2 LLM synthesis (Groq ultra-fast -> Ollama local -> Gemini -> OpenAI/Nebius)."""
    sys_prompt = (
        "You are SutraFlow's concise institutional trading desk analyst. "
        "Use ONLY the verified live metrics provided. Give sharp, actionable, no-fluff guidance in 4-6 bullet points. "
        "ALWAYS state the exact dollar price for every Put Wall, Call Wall, Zero-Gamma Flip, Order Block, and Open Position Entry you mention — never reference a level without its exact $ price. "
        "Never fabricate prices or levels."
    )
    user_prompt = f"Ticker: {ticker}\nLive Metrics:\n{json.dumps(snapshot, indent=2)}\n\nTrader Question: {question or 'Give me a sharp tactical briefing on what is happening right now and key levels to watch.'}"

    # 1. Try Groq (sub-second LPU inference) if GROQ_API_KEY is set
    groq_key = _get_env("GROQ_API_KEY")
    if groq_key:
        for groq_model in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
            try:
                body = json.dumps({
                    "model": groq_model,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.2,
                    "max_tokens": 1200,
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {groq_key}",
                        "User-Agent": "SutraFlow/2.5",
                    },
                )
                with urllib.request.urlopen(req, timeout=12) as r:
                    txt = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
                if txt:
                    return txt, f"Groq ({groq_model})"
            except Exception:
                continue

    # 2. Try local Ollama on 127.0.0.1:11434 (fast 1.2s probe)
    try:
        req_tags = urllib.request.Request("http://127.0.0.1:11434/api/tags")
        with urllib.request.urlopen(req_tags, timeout=1.2) as r:
            models = json.loads(r.read().decode("utf-8")).get("models", [])
        if models:
            model_name = models[0]["name"]
            body = json.dumps({
                "model": model_name,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
            }).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                txt = json.loads(r.read().decode("utf-8")).get("message", {}).get("content", "").strip()
            if txt:
                return txt, f"Ollama ({model_name})"
    except Exception:
        pass

    # 2. Try Gemini API if key is present
    gem_key = _get_env("GEMINI_API_KEY") or _get_env("GOOGLE_API_KEY")
    if gem_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gem_key}"
            body = json.dumps({"contents": [{"parts": [{"text": f"{sys_prompt}\n\n{user_prompt}"}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
                txt = d["candidates"][0]["content"]["parts"][0]["text"].strip()
            if txt:
                return txt, "Gemini 2.5 Flash"
        except Exception:
            pass

    # 3. Try OpenAI / Nebius compatible endpoint if key is present
    oai_key = _get_env("OPENAI_API_KEY") or _get_env("NEBIUS_API_KEY")
    if oai_key:
        is_nebius = bool(_get_env("NEBIUS_API_KEY")) and not bool(_get_env("OPENAI_API_KEY"))
        url = "https://api.studio.nebius.com/v1/chat/completions" if is_nebius else "https://api.openai.com/v1/chat/completions"
        model = "meta-llama/Llama-3.3-70B-Instruct" if is_nebius else "gpt-4o-mini"
        try:
            body = json.dumps({
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {oai_key}"})
            with urllib.request.urlopen(req, timeout=20) as r:
                txt = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
            if txt:
                return txt, f"{'Nebius' if is_nebius else 'OpenAI'} ({model})"
        except Exception:
            pass

    return None, "SutraFlow Quant Engine (Deterministic)"


def generate_ai_market_brief(ticker: str, question: str = "", cache_ttl: int = 20) -> dict:
    tk = ticker.split(":")[-1].strip().upper() or "NVDA"
    cache_key = f"{tk}::{question.strip().lower()}"
    now_ts = time.time()
    if cache_key in _BRIEF_CACHE and (now_ts - _BRIEF_CACHE[cache_key][0]) < cache_ttl:
        return _BRIEF_CACHE[cache_key][1]

    # Parallel fan-out so all 5 live feeds load simultaneously (~2s total instead of ~8s)
    def _get_tech():
        try:
            bars = get_ohlcv_cached(tk, days=260)
            if not bars:
                return {}
            closes = [b["c"] for b in bars]
            vols = [b["v"] for b in bars]
            rsis = _calc_rsi_series(closes, 14)
            sma20 = round(sum(closes[-20:]) / min(20, len(closes)), 2)
            sma50 = round(sum(closes[-50:]) / min(50, len(closes)), 2)
            sma200 = round(sum(closes[-200:]) / min(200, len(closes)), 2)
            avg_v20 = sum(vols[-20:]) / min(20, len(vols))
            return {
                "close": round(closes[-1], 2),
                "rsi14": round(rsis[-1], 2) if rsis[-1] is not None else None,
                "sma20": sma20,
                "sma50": sma50,
                "sma200": sma200,
                "vol_ratio": round(vols[-1] / avg_v20, 2) if avg_v20 else None,
            }
        except Exception:
            return {}

    def _get_gex():
        try:
            return compute_gex_profile(tk)
        except Exception:
            return {"ok": False}

    def _get_tilt():
        try:
            return fetch_intraday_tilt_and_whales(tk)
        except Exception:
            return {"ok": False}

    def _get_opt():
        try:
            return fetch_unusual_options_flow(tk, max_exps=1)
        except Exception:
            return {"ok": False}

    def _get_pos():
        try:
            ps = get_alpaca_positions().get("positions", [])
            pos = next((p for p in ps if p.get("symbol") == tk), None)
            ords = get_alpaca_orders(25, status="open").get("orders", [])
            has_oco = any(o.get("symbol") == tk for o in ords)
            return {"position": pos, "has_open_orders": has_oco}
        except Exception:
            return {"position": None, "has_open_orders": False}

    with ThreadPoolExecutor(max_workers=5) as ex:
        f_tech = ex.submit(_get_tech)
        f_gex = ex.submit(_get_gex)
        f_tilt = ex.submit(_get_tilt)
        f_opt = ex.submit(_get_opt)
        f_pos = ex.submit(_get_pos)
        tech, gex, tilt, opt, pos_info = f_tech.result(), f_gex.result(), f_tilt.result(), f_opt.result(), f_pos.result()

    spot = gex.get("spot") or tech.get("close") or 0.0
    score = 0
    bullets = []
    tips = []

    # 1. Technicals & RSI
    rsi = tech.get("rsi14")
    if rsi is not None:
        if rsi < 30:
            score += 1
            bullets.append(f"Oversold Momentum: RSI(14) is {rsi} (deeply oversold — high bounce/mean-reversion potential, watch for Wyckoff Spring reclaim).")
        elif rsi > 70:
            score -= 1
            bullets.append(f"Overbought Stretch: RSI(14) is {rsi} (extended — tighten trailing stops or scale out into strength).")
        else:
            bullets.append(f"Momentum Neutral: RSI(14) is {rsi} | Spot ${spot:.2f} vs SMA20 ${tech.get('sma20')} / SMA50 ${tech.get('sma50')}.")
    if spot and tech.get("sma20"):
        score += 1 if spot >= tech["sma20"] else -1

    # 2. Dealer GEX Regime
    if gex.get("ok"):
        net_gex = float(gex.get("net_gex_m", 0))
        cw, pw, zgf = gex.get("call_wall"), gex.get("put_wall"), gex.get("zero_gamma_flip")
        if net_gex < 0:
            bullets.append(f"Dealer SHORT GAMMA ({net_gex:+.1f}M): Volatility is amplified — breakouts & selloffs travel further. Zero-Gamma Flip sits at ${zgf}.")
            tips.append(f"Short-Gamma Rule: Avoid averaging down blindly below ${zgf}; use hard OCO stop-losses.")
        else:
            bullets.append(f"Dealer LONG GAMMA ({net_gex:+.1f}M): Dealers are dampening volatility and pinning price between Put Wall ${pw} and Call Wall ${cw}.")
            tips.append(f"Long-Gamma Rule: Fade extremes near Put Wall (${pw}) and take profits approaching Call Wall (${cw}).")

    # 3. Intraday Tilt & Whale Divergence
    if tilt.get("ok"):
        bp = float(tilt.get("buy_pct", 50))
        sp = float(tilt.get("sell_pct", 50))
        if bp >= 58:
            score += 1
            bullets.append(f"Intraday Buying Tilt: {bp}% BUY vs {sp}% SELL (Net {_fmt_usd(tilt.get('net_delta_dollars', 0))}) — buyers controlling tape.")
        elif sp >= 58:
            score -= 1
            bullets.append(f"Intraday Selling Tilt: {sp}% SELL vs {bp}% BUY (Net {_fmt_usd(tilt.get('net_delta_dollars', 0))}) — distribution pressure active.")
        else:
            bullets.append(f"Balanced Intraday Tilt: {bp}% BUY / {sp}% SELL — choppy two-way auction.")

    # 4. Options Flow Sentiment & Divergence
    if opt.get("ok"):
        cpct = float(opt.get("call_pct", 50))
        ppct = float(opt.get("put_pct", 50))
        if cpct >= 60:
            score += 1
            bullets.append(f"Bullish Options Flow: {cpct}% Call Premium ({_fmt_usd(opt.get('call_premium', 0))}) vs {ppct}% Puts.")
        elif ppct >= 60:
            score -= 1
            bullets.append(f"Bearish/Hedged Options Flow: {ppct}% Put Premium ({_fmt_usd(opt.get('put_premium', 0))}) vs {cpct}% Calls.")
        if tilt.get("ok") and tilt.get("buy_pct", 50) >= 60 and ppct >= 65:
            tips.append("Divergence Alert: Stock buyers are pushing up while options flow is heavy Puts — watch for resistance/fade at the Call Wall.")
        elif tilt.get("ok") and tilt.get("sell_pct", 50) >= 60 and cpct >= 65:
            tips.append("Divergence Alert: Stock is dipping while Calls dominate options flow — potential institutional accumulation into weakness.")

    # 5. Open Position & Risk Guard
    pos = pos_info.get("position")
    if pos:
        upl = float(pos.get("unrealized_pl", 0))
        qty = pos.get("qty")
        entry = float(pos.get("avg_entry_price", 0))
        tips.append(f"Active Position ({pos.get('side','').upper()} {qty} @ ${entry:.2f}, P&L {_fmt_usd(upl)}): " +
                    ("Protective open orders detected." if pos_info.get("has_open_orders") else "WARNING — NO active OCO bracket! Click 'Protect OCO' in Positions tab."))
    else:
        tips.append(f"No open {tk} position. Wait for confirmation near Put Wall (${gex.get('put_wall', '--')}) or above Zero-Gamma Flip (${gex.get('zero_gamma_flip', '--')}) with OCO bracket.")

    bias = "BULLISH" if score >= 2 else ("BEARISH" if score <= -2 else "NEUTRAL / MIXED")
    snapshot = {
        "spot": spot,
        "bias": bias,
        "tech": tech,
        "gex": {k: gex.get(k) for k in ("call_wall", "put_wall", "zero_gamma_flip", "net_gex_m", "regime")} if gex.get("ok") else {},
        "tilt": {k: tilt.get(k) for k in ("buy_pct", "sell_pct", "net_delta_dollars")} if tilt.get("ok") else {},
        "options": {k: opt.get(k) for k in ("call_pct", "put_pct", "call_premium", "put_premium")} if opt.get("ok") else {},
    }

    # Enrich AI snapshot with Sector Breadth, 5-Yr Seasonality, 5m Order Blocks & Portfolio Exposure (all TTL-cached)
    try:
        from order_blocks import analyze_order_blocks_and_inflow
        from seasonality import compute_seasonal_tendencies
        from sector_breadth import get_sector_breadth
        ob = analyze_order_blocks_and_inflow(tk, use_ai=False)
        se = compute_seasonal_tendencies(tk, years=5)
        br = get_sector_breadth()
        if ob.get("ok"):
            snapshot["order_blocks_5m"] = {"demand_ob": ob.get("top_bull_ob"), "supply_ob": ob.get("top_bear_ob"), "net_inflow_m": ob.get("net_inflow_m")}
        if se.get("ok"):
            snapshot["seasonality_5yr"] = {"month": se.get("current_month"), "avg_ret_pct": se.get("current_month_avg_ret"), "win_pct": se.get("current_month_win_pct")}
        if br.get("ok"):
            snapshot["sector_breadth"] = {"regime": br.get("regime"), "green_sectors": f"{br.get('green_count')}/{br.get('total_sectors')}", "spy_pct": br.get("spy_pct"), "smh_pct": br.get("smh_pct")}
        all_ps = get_alpaca_positions().get("positions", [])
        if all_ps:
            snapshot["portfolio_open_positions"] = [
                {"sym": p.get("symbol"), "side": p.get("side"), "qty": p.get("qty"), "entry": p.get("avg_entry_price"), "upl": p.get("unrealized_pl")}
                for p in all_ps[:6]
            ]
    except Exception:
        pass

    llm_text, engine_used = _try_llm_answer(tk, snapshot, question)

    result = {
        "ok": True,
        "ticker": tk,
        "spot": spot,
        "bias": bias,
        "score": score,
        "engine": engine_used,
        "bullets": bullets,
        "tips": tips,
        "levels": {
            "put_wall": gex.get("put_wall"),
            "zero_gamma_flip": gex.get("zero_gamma_flip"),
            "call_wall": gex.get("call_wall"),
            "sma20": tech.get("sma20"),
            "sma50": tech.get("sma50"),
        },
        "llm_response": llm_text,
    }
    _BRIEF_CACHE[cache_key] = (now_ts, result)
    return result


def _load_vault_md_context(ticker: str) -> tuple[str, list[str]]:
    """Load guiding .md frameworks (Wyckoff, Valuation) + any ticker-specific equity research .md from the Master Vault."""
    trading_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vault_root = os.path.dirname(trading_dir)
    candidates = [
        os.path.join(trading_dir, "WEB_SOURCES", "Wyckoff_Method_Framework.md"),
        os.path.join(vault_root, "02_INVESTING", "FRAMEWORKS", "Stock_Analysis_Capability_Framework.md"),
    ]
    eq_dir = os.path.join(vault_root, "02_INVESTING", "EQUITY_RESEARCH")
    if os.path.isdir(eq_dir):
        tk_up = ticker.upper()
        for fn in sorted(os.listdir(eq_dir)):
            if fn.lower().endswith(".md") and tk_up in fn.upper():
                candidates.append(os.path.join(eq_dir, fn))

    chunks = []
    loaded_names = []
    for p in candidates:
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read().strip()[:2800]
                if txt:
                    name = os.path.basename(p)
                    loaded_names.append(name)
                    chunks.append(f"### SOURCE MD: {name}\n{txt}")
            except Exception:
                pass
    return "\n\n".join(chunks), loaded_names


def generate_deep_written_analysis(ticker: str, question: str = "") -> dict:
    """Generate a full institutional written desk analysis grounded in live metrics + your Vault .md frameworks."""
    from news_and_catalysts import fetch_news_and_earnings
    from technical_scanner import scan_technical_patterns

    tk = ticker.split(":")[-1].strip().upper() or "NVDA"
    base = generate_ai_market_brief(tk, question="", cache_ttl=20)
    md_context, md_files = _load_vault_md_context(tk)
    news_info = fetch_news_and_earnings(tk, cache_ttl=60)
    ta_day = scan_technical_patterns([tk], profile="day", cache_ttl=30)
    ta_swing = scan_technical_patterns([tk], profile="swing", cache_ttl=30)
    patterns = (ta_day.get("alerts") or [])[:4] + (ta_swing.get("alerts") or [])[:4]

    payload = {
        "ticker": tk,
        "spot": base.get("spot"),
        "bias": base.get("bias"),
        "levels": base.get("levels"),
        "bullets": base.get("bullets"),
        "tips": base.get("tips"),
        "earnings_date": news_info.get("earnings_date"),
        "earnings_warning": news_info.get("earnings_warning"),
        "breaking_news": [{"title": h["title"], "sentiment": h["sentiment"], "time": h["time"]} for h in (news_info.get("headlines") or [])[:5]],
        "active_patterns": [
            {"callout": p["callout"], "pivots": p["pivots_text"], "tp_100": p["tp_100"], "tp_161": p["tp_161"], "stop": p["stop"], "rr": p["rr"]}
            for p in patterns
        ],
    }

    sys_prompt = (
        "You are SutraFlow's Principal Sovereign Desk Strategist. Write an executive-grade, publication-quality Markdown "
        "Intelligence Briefing (like a flagship institutional research artifact) grounded STRICTLY in the live data and the user's Vault .md frameworks "
        "(Wyckoff Method, Equity Valuation Framework, and ticker research notes). Zero fluff, zero sycophancy, never invent numbers.\n"
        "Formatting rules:\n"
        "- Start with a bold `> **EXECUTIVE VERDICT:** ...` callout blockquote summarizing stance, edge, and #1 risk in 2 sharp sentences.\n"
        "- Include a clean Markdown **Key Levels & Trade Matrix Table** (`Level | Price | Institutional Meaning | Action`).\n"
        "- Use these exact 5 sections:\n"
        "## 1. Executive Verdict & Conviction\n"
        "## 2. Wyckoff Market Structure & Phase Read\n"
        "## 3. Dealer GEX, Intraday Tilt & Options Flow\n"
        "## 4. Active Patterns & Measured Move Matrix\n"
        "## 5. Sovereign Trade Plan & Risk Guardrails\n"
    )
    user_prompt = (
        f"TICKER: {tk}\n\n"
        f"LIVE VERIFIED DATA:\n{json.dumps(payload, indent=2)}\n\n"
        f"VAULT .MD FRAMEWORKS & RESEARCH:\n{md_context or 'None loaded'}\n\n"
        f"CUSTOM FOCUS / QUESTION: {question or 'Full institutional written desk briefing and actionable trade plan.'}"
    )

    markdown_body = None
    engine_used = "SutraFlow Quant Engine (Deterministic)"
    groq_key = _get_env("GROQ_API_KEY")
    if groq_key:
        for groq_model in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
            try:
                body = json.dumps({
                    "model": groq_model,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.2,
                    "max_tokens": 2200,
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {groq_key}",
                        "User-Agent": "SutraFlow/2.5",
                    },
                )
                with urllib.request.urlopen(req, timeout=20) as r:
                    txt = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
                if txt:
                    markdown_body = txt
                    engine_used = f"Groq ({groq_model})"
                    break
            except Exception:
                continue

    if not markdown_body:
        markdown_body = (
            f"## 1. Executive Verdict & Stance\n- **{tk}** Spot: **${base.get('spot')}** | Bias: **{base.get('bias')}**\n\n"
            f"## 2. Live Market Synthesis\n- " + "\n- ".join(base.get("bullets") or []) +
            f"\n\n## 3. Tactical Risk Guardrails\n- " + "\n- ".join(base.get("tips") or [])
        )

    return {
        "ok": True,
        "ticker": tk,
        "spot": base.get("spot"),
        "bias": base.get("bias"),
        "engine": engine_used,
        "md_files_used": md_files,
        "levels": base.get("levels"),
        "patterns": payload["active_patterns"],
        "markdown": markdown_body,
    }


def save_written_report(ticker: str, markdown_text: str) -> dict:
    from datetime import datetime as _dt
    trading_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vault_root = os.path.dirname(trading_dir)
    out_dir = os.path.join(vault_root, "02_INVESTING", "EQUITY_RESEARCH")
    os.makedirs(out_dir, exist_ok=True)
    stamp = _dt.now().strftime("%m.%d.%Y_%H%M")
    path = os.path.join(out_dir, f"{stamp}_{ticker.upper()}_AI_DESK_ANALYSIS.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(markdown_text)
    return {"ok": True, "path": path}

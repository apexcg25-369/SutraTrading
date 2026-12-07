"""
SutraFlow Conversational AI Co-Pilot Engine (Multi-Turn Split-Panel Chat)
Modular companion to ai_analyst.py (<200 lines, Rule 3 & Rule 7 compliant).
Routes through BYOK keys (Groq -> Local Ollama -> Gemini -> OpenAI -> Nebius)
with live ticker, GEX, order-flow tilt, and open-position context injected automatically.
"""

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from broker_bridge import _get_env, get_alpaca_positions
from gex_engine import compute_gex_profile
from sector_breadth import get_sector_breadth
from sutra_market_engine import fetch_chart_candles, fetch_intraday_tilt_and_whales

_CTX_CACHE: dict[str, tuple[float, dict]] = {}


def _gather_live_context(ticker: str) -> dict:
    """Fast parallel live snapshot (20s TTL cache) so multi-turn chat stays sub-second."""
    tk = (ticker or "NVDA").split(":")[-1].upper()
    now = time.time()
    if tk in _CTX_CACHE and (now - _CTX_CACHE[tk][0]) < 20.0:
        return _CTX_CACHE[tk][1]

    ctx: dict = {"ticker": tk}
    with ThreadPoolExecutor(max_workers=5) as ex:
        f_c = ex.submit(fetch_chart_candles, tk, "5m")
        f_g = ex.submit(compute_gex_profile, tk)
        f_t = ex.submit(fetch_intraday_tilt_and_whales, tk)
        f_p = ex.submit(get_alpaca_positions)
        f_b = ex.submit(get_sector_breadth)

        try:
            bars = f_c.result(timeout=6) or []
            if bars:
                last = bars[-1]
                ctx["last_price"] = round(float(last["close"]), 2)
                ctx["session_high"] = round(max(float(b["high"]) for b in bars[-78:]), 2)
                ctx["session_low"] = round(min(float(b["low"]) for b in bars[-78:]), 2)
        except Exception:
            pass
        try:
            g = f_g.result(timeout=6) or {}
            if g.get("ok"):
                ctx["gex"] = {
                    "call_wall": g.get("call_wall"),
                    "put_wall": g.get("put_wall"),
                    "zero_gamma_flip": g.get("zero_gamma_flip"),
                    "regime": g.get("regime"),
                }
        except Exception:
            pass
        try:
            t = f_t.result(timeout=6) or {}
            if t.get("ok"):
                ctx["order_flow_tilt"] = {
                    "buy_pct": t.get("buy_pct"),
                    "sell_pct": t.get("sell_pct"),
                    "net_delta_usd": t.get("net_delta_usd"),
                }
        except Exception:
            pass
        try:
            pos = f_p.result(timeout=4) or {}
            if pos.get("ok"):
                open_pos = pos.get("positions") or []
                ctx["open_positions"] = [
                    {
                        "symbol": p.get("symbol"),
                        "qty": p.get("qty"),
                        "avg_entry": p.get("avg_entry_price"),
                        "unrealized_pl": p.get("unrealized_pl"),
                    }
                    for p in open_pos[:10]
                ]
        except Exception:
            pass
        try:
            br = f_b.result(timeout=5) or {}
            if br.get("ok"):
                ctx["market_breadth"] = {
                    "indices": br.get("indices", []),
                    "sectors": [
                        {"symbol": s.get("symbol"), "name": s.get("name"), "chg_pct": s.get("chg_pct")}
                        for s in (br.get("sectors") or [])
                    ],
                    "advancing": br.get("advancing"),
                    "declining": br.get("declining"),
                }
        except Exception:
            pass

    _CTX_CACHE[tk] = (now, ctx)
    return ctx


def _call_openai_compat(url: str, api_key: str, model: str, messages: list[dict], timeout: int = 18) -> str | None:
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.35,
        "max_tokens": 1100,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "SutraFlow/2.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
        return (data["choices"][0]["message"]["content"] or "").strip()


def chat_with_copilot(
    message: str,
    ticker: str = "NVDA",
    history: list[dict] | None = None,
    include_live_context: bool = True,
) -> dict:
    """Multi-turn conversational AI Co-Pilot with live SutraFlow cockpit telemetry."""
    msg = (message or "").strip()
    if not msg:
        return {"ok": False, "error": "Message cannot be empty."}

    t0 = time.time()
    tk = (ticker or "NVDA").split(":")[-1].upper()
    ctx = _gather_live_context(tk) if include_live_context else {"ticker": tk}

    sys_prompt = (
        "You are SutraFlow AI Co-Pilot, a sharp, friendly, institutional-grade trading desk assistant embedded directly inside the SutraFlow Trading Cockpit. "
        "You can answer ANY question the trader asks: live ticker setups, risk sizing, options/GEX mechanics, order flow, macro news, trading psychology, or how to use SutraFlow tools. "
        "When referencing live prices, GEX walls, or open positions, cite ONLY the verified numbers in the Live Cockpit Context below — never invent prices. "
        "Keep answers clear, concise, and well-structured with bullet points and bold key numbers.\n\n"
        f"Live Cockpit Context:\n{json.dumps(ctx, indent=2)}"
    )

    messages = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-12:]:
        role = h.get("role")
        content = str(h.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": msg})

    # 1. Groq (ultra-fast LPU)
    groq_key = _get_env("GROQ_API_KEY")
    if groq_key:
        for mdl in ("openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b"):
            try:
                reply = _call_openai_compat("https://api.groq.com/openai/v1/chat/completions", groq_key, mdl, messages, timeout=14)
                if reply:
                    return {"ok": True, "reply": reply, "provider": f"Groq ({mdl})", "ms": int((time.time() - t0) * 1000), "context": ctx}
            except Exception:
                continue

    # 2. Local Ollama (RTX 4090 / On-Prem Priority)
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.0) as r:
            models = json.loads(r.read().decode("utf-8")).get("models") or []
        if models:
            mdl = models[0]["name"]
            body = json.dumps({"model": mdl, "messages": messages, "stream": False}).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                reply = (json.loads(r.read().decode("utf-8")).get("message") or {}).get("content", "").strip()
            if reply:
                return {"ok": True, "reply": reply, "provider": f"Ollama ({mdl})", "ms": int((time.time() - t0) * 1000), "context": ctx}
    except Exception:
        pass

    # 3. Gemini API
    gem_key = _get_env("GEMINI_API_KEY") or _get_env("GOOGLE_API_KEY")
    if gem_key:
        try:
            convo = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages[1:])
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gem_key}"
            body = json.dumps({"contents": [{"parts": [{"text": f"{sys_prompt}\n\n{convo}"}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=18) as r:
                reply = json.loads(r.read().decode("utf-8"))["candidates"][0]["content"]["parts"][0]["text"].strip()
            if reply:
                return {"ok": True, "reply": reply, "provider": "Gemini 2.5 Flash", "ms": int((time.time() - t0) * 1000), "context": ctx}
        except Exception:
            pass

    # 4. OpenAI API
    oai_key = _get_env("OPENAI_API_KEY")
    if oai_key:
        try:
            reply = _call_openai_compat("https://api.openai.com/v1/chat/completions", oai_key, "gpt-4o-mini", messages, timeout=18)
            if reply:
                return {"ok": True, "reply": reply, "provider": "OpenAI (gpt-4o-mini)", "ms": int((time.time() - t0) * 1000), "context": ctx}
        except Exception:
            pass

    # 5. Deterministic quant fallback if no LLM key configured yet
    price = ctx.get("last_price")
    gex = ctx.get("gex") or {}
    tilt = ctx.get("order_flow_tilt") or {}
    fallback = (
        f"**{tk} Live Telemetry Snapshot** (Local Quant Mode — add a `GROQ_API_KEY`, `GEMINI_API_KEY`, or `OPENAI_API_KEY` in the **Vault** Gearbox for full conversational AI):\n"
        f"- **Last Price:** `${price}` (Session Range: `${ctx.get('session_low', '--')}` – `${ctx.get('session_high', '--')}`)\n"
        f"- **Dealer GEX:** Call Wall `${gex.get('call_wall', '--')}` | Put Wall `${gex.get('put_wall', '--')}` | Zero-Gamma Flip `${gex.get('zero_gamma_flip', '--')}`\n"
        f"- **Order-Flow Tilt:** Buy `{tilt.get('buy_pct', '--')}%` / Sell `{tilt.get('sell_pct', '--')}%`"
    )
    return {"ok": True, "reply": fallback, "provider": "Local Quant Fallback", "ms": int((time.time() - t0) * 1000), "context": ctx}

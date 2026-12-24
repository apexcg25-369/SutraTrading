"""
SutraFlow Unified LLM Router & Model Switcher
Centralizes linked BYOK providers (Groq, NVIDIA NIM, Ollama, Gemini, OpenAI, Nebius)
so AI Co-Pilot, Scout Desk, and AI Analyst share one clean model catalog & switcher.
"""

import json
import os
import urllib.request

from broker_bridge import _get_env

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "cache", "llm_config.json")
os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)

MODEL_CATALOG: list[dict] = [
    {
        "id": "groq:openai/gpt-oss-120b",
        "label": "Groq • GPT-OSS 120B (Fastest)",
        "provider": "groq",
        "model": "openai/gpt-oss-120b",
        "env_key": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "note": "Sub-second LPU inference — best for live intraday scalps & quick briefs",
    },
    {
        "id": "groq:qwen/qwen3.8-27b",
        "label": "Groq • Qwen 3.8 27B",
        "provider": "groq",
        "model": "qwen/qwen3.8-27b",
        "env_key": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "note": "Fast Groq LPU model with strong structured analysis",
    },
    {
        "id": "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b",
        "label": "NVIDIA • Nemotron 3.5 Super 120B (Best Reasoning)",
        "provider": "nvidia",
        "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "env_key": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "note": "120B MoE (12B active) — best balance of speed and deep GEX/tape reasoning",
    },
    {
        "id": "nvidia:nvidia/nemotron-3.5-lightning-30b-a3b",
        "label": "NVIDIA • Nemotron 3.5 Lightning 30B",
        "provider": "nvidia",
        "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "env_key": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "note": "Ultra-low-latency NVIDIA MoE (3B active)",
    },
    {
        "id": "nvidia:nvidia/nemotron-3-ultra-550b-a55b",
        "label": "NVIDIA • Nemotron 3 Ultra 550B (Deep)",
        "provider": "nvidia",
        "model": "nvidia/nemotron-3-ultra-550b-a55b",
        "env_key": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "note": "Flagship 550B MoE for deep multi-factor trade & risk audits",
    },
    {
        "id": "nvidia:moonshotai/kimi-k3.1-pro",
        "label": "NVIDIA • Kimi K3.1 Pro",
        "provider": "nvidia",
        "model": "moonshotai/kimi-k3.1-pro",
        "env_key": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "note": "Long-context reasoning via NVIDIA NIM",
    },
    {
        "id": "nvidia:mistralai/mistral-large-4-1t-a52b",
        "label": "NVIDIA • Mistral Large 4",
        "provider": "nvidia",
        "model": "mistralai/mistral-large-4-1t-a52b",
        "env_key": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "note": "Frontier MoE via NVIDIA NIM",
    },
    {
        "id": "gemini:gemini-2.5-flash",
        "label": "Gemini • 2.5 Flash",
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "env_key": "GEMINI_API_KEY",
        "note": "Google Gemini 2.5 Flash",
    },
    {
        "id": "openai:gpt-4o-mini",
        "label": "OpenAI • GPT-4o Mini",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "env_key": "OPENAI_API_KEY",
        "url": "https://api.openai.com/v1/chat/completions",
        "note": "OpenAI GPT-4o Mini",
    },
    {
        "id": "nebius:meta-llama/Llama-3.3-70B-Instruct",
        "label": "Nebius • Llama 3.3 70B",
        "provider": "nebius",
        "model": "meta-llama/Llama-3.3-70B-Instruct",
        "env_key": "NEBIUS_API_KEY",
        "url": "https://api.studio.nebius.com/v1/chat/completions",
        "note": "Nebius AI Studio",
    },
]

_CATALOG_MAP = {m["id"]: m for m in MODEL_CATALOG}


def get_active_model() -> str:
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                return str(json.load(fh).get("active_model") or "auto")
    except Exception:
        pass
    return "auto"


def set_active_model(model_id: str) -> dict:
    mid = (model_id or "auto").strip()
    if mid != "auto" and mid not in _CATALOG_MAP and not mid.startswith("ollama:"):
        return {"ok": False, "error": f"Unknown model id: {mid}"}
    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
        json.dump({"active_model": mid}, fh, indent=2)
    return {"ok": True, "active_model": mid}


def _probe_ollama_models() -> list[dict]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.6) as r:
            raw = json.loads(r.read().decode("utf-8")).get("models") or []
        return [
            {
                "id": f"ollama:{m['name']}",
                "label": f"Local Ollama • {m['name']}",
                "provider": "ollama",
                "model": m["name"],
                "note": "Local RTX 4090 / On-Prem",
            }
            for m in raw[:5]
            if m.get("name")
        ]
    except Exception:
        return []


def get_available_models() -> dict:
    linked = [
        {
            "id": "auto",
            "label": "Auto (Groq Speed -> NVIDIA NIM)",
            "provider": "auto",
            "model": "auto",
            "note": "Sub-second Groq first, NVIDIA NIM fallback",
        }
    ]
    for item in MODEL_CATALOG:
        key_val = _get_env(item["env_key"])
        if not key_val and item["env_key"] == "GEMINI_API_KEY":
            key_val = _get_env("GOOGLE_API_KEY")
        if key_val:
            linked.append({k: item[k] for k in ("id", "label", "provider", "model", "note")})
    linked.extend(_probe_ollama_models())
    return {"ok": True, "active_model": get_active_model(), "models": linked}


def _call_openai_compat(url: str, api_key: str, model: str, messages: list[dict], temperature: float, max_tokens: int, timeout: int) -> str | None:
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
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
        msg = data["choices"][0]["message"]
        txt = (msg.get("content") or "").strip()
        if not txt and msg.get("reasoning_content"):
            txt = str(msg["reasoning_content"]).strip()
        return txt


def _invoke_entry(entry: dict, messages: list[dict], temperature: float, max_tokens: int, timeout: int) -> tuple[str | None, str]:
    prov = entry["provider"]
    mdl = entry["model"]
    if prov == "ollama":
        body = json.dumps({"model": mdl, "messages": messages, "stream": False}).encode("utf-8")
        req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=max(timeout, 22)) as r:
            out = (json.loads(r.read().decode("utf-8")).get("message") or {}).get("content", "").strip()
        return (out or None), f"Ollama ({mdl})"

    if prov == "gemini":
        gem_key = _get_env("GEMINI_API_KEY") or _get_env("GOOGLE_API_KEY")
        if not gem_key:
            return None, ""
        sys_txt = "\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages if m["role"] != "system")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={gem_key}"
        body = json.dumps({"contents": [{"parts": [{"text": f"{sys_txt}\n\n{convo}".strip()}]}]}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))["candidates"][0]["content"]["parts"][0]["text"].strip()
        return (out or None), f"Gemini ({mdl})"

    api_key = _get_env(entry["env_key"])
    if not api_key:
        return None, ""
    out = _call_openai_compat(entry["url"], api_key, mdl, messages, temperature, max_tokens, timeout)
    label_prefix = {"groq": "Groq", "nvidia": "NVIDIA NIM", "openai": "OpenAI", "nebius": "Nebius"}.get(prov, prov)
    return (out or None), f"{label_prefix} ({mdl})"


def call_llm(
    messages: list[dict],
    temperature: float = 0.3,
    max_tokens: int = 1100,
    model_id: str | None = None,
    timeout: int = 18,
) -> tuple[str | None, str]:
    """Run the selected linked model (or Auto waterfall) with automatic fallback."""
    chosen = (model_id or get_active_model() or "auto").strip()

    candidates: list[dict] = []
    if chosen != "auto":
        if chosen in _CATALOG_MAP:
            candidates.append(_CATALOG_MAP[chosen])
        elif chosen.startswith("ollama:"):
            candidates.append({"id": chosen, "provider": "ollama", "model": chosen.split(":", 1)[1]})

    # Auto waterfall: Groq (fast) -> NVIDIA NIM (fast then super) -> Gemini -> OpenAI -> Nebius -> Ollama
    for item in MODEL_CATALOG:
        if not candidates or item["id"] != candidates[0]["id"]:
            candidates.append(item)

    for entry in candidates:
        try:
            txt, label = _invoke_entry(entry, messages, temperature, max_tokens, timeout)
            if txt:
                return txt, label
        except Exception:
            continue

    # Last-resort local Ollama probe if not already tried
    if not chosen.startswith("ollama:"):
        for o_entry in _probe_ollama_models():
            try:
                txt, label = _invoke_entry(o_entry, messages, temperature, max_tokens, timeout)
                if txt:
                    return txt, label
            except Exception:
                continue

    return None, ""

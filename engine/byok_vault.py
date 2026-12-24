"""
SutraFlow Zero-Knowledge BYOK Vault, Session Auth & License Engine
Rule 7 Compliant: AES-256-GCM + PBKDF2-HMAC-SHA256 (600,000 iterations).
Plaintext secrets never touch disk and are never returned to the browser.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAULT_PATH = os.path.join(BASE_DIR, "cache", "sutra_vault.enc")
os.makedirs(os.path.dirname(VAULT_PATH), exist_ok=True)

PBKDF2_ITERATIONS = 600_000
SESSION_TTL_SEC = 12 * 3600

# Authoritative BYOK key catalog across all SutraFlow Trading Desk modules
KEY_SCHEMA: list[dict] = [
    # Brokers
    {"key": "ALPACA_API_KEY", "label": "Alpaca API Key ID", "group": "brokers", "secret": True, "placeholder": "PK... or AK..."},
    {"key": "ALPACA_SECRET_KEY", "label": "Alpaca Secret Key", "group": "brokers", "secret": True, "placeholder": "Alpaca secret"},
    {"key": "ALPACA_BASE_URL", "label": "Alpaca Base URL", "group": "brokers", "secret": False, "placeholder": "https://paper-api.alpaca.markets"},
    {"key": "IBKR_HOST", "label": "IBKR TWS/Gateway Host", "group": "brokers", "secret": False, "placeholder": "127.0.0.1"},
    {"key": "IBKR_PORT", "label": "IBKR Port (7497 Paper / 7496 Live)", "group": "brokers", "secret": False, "placeholder": "7497"},
    {"key": "TRADOVATE_USER", "label": "Tradovate Username", "group": "brokers", "secret": False, "placeholder": "Tradovate user"},
    {"key": "TRADOVATE_PASS", "label": "Tradovate Password", "group": "brokers", "secret": True, "placeholder": "Tradovate password"},
    {"key": "TRADOVATE_CID", "label": "Tradovate App CID", "group": "brokers", "secret": False, "placeholder": "Client ID"},
    {"key": "TRADOVATE_SEC", "label": "Tradovate App Secret", "group": "brokers", "secret": True, "placeholder": "Client secret"},
    {"key": "WEBULL_APP_KEY", "label": "Webull OpenAPI App Key", "group": "brokers", "secret": True, "placeholder": "Webull app key"},
    {"key": "WEBULL_APP_SECRET", "label": "Webull OpenAPI App Secret", "group": "brokers", "secret": True, "placeholder": "Webull app secret"},
    # AI & Market Data
    {"key": "GROQ_API_KEY", "label": "Groq API Key (Fast AI Desk)", "group": "ai_data", "secret": True, "placeholder": "gsk_..."},
    {"key": "OPENAI_API_KEY", "label": "OpenAI API Key (Optional)", "group": "ai_data", "secret": True, "placeholder": "sk-..."},
    {"key": "GEMINI_API_KEY", "label": "Gemini API Key (Optional)", "group": "ai_data", "secret": True, "placeholder": "AIza..."},
    {"key": "MASSIVE_API_KEY", "label": "Massive / Polygon Data Key", "group": "ai_data", "secret": True, "placeholder": "Market data key"},
    {"key": "NVIDIA_API_KEY", "label": "NVIDIA NIM API Key", "group": "ai_data", "secret": True, "placeholder": "nvapi-..."},
    {"key": "NEBIUS_API_KEY", "label": "Nebius / Custom LLM Key", "group": "ai_data", "secret": True, "placeholder": "Optional"},
    # Alerts & Webhook
    {"key": "TV_WEBHOOK_SECRET", "label": "TradingView Webhook Secret", "group": "alerts", "secret": True, "placeholder": "SUTRAFLOW_TV_LOCAL"},
    {"key": "NTFY_TOPIC", "label": "ntfy.sh Push Topic", "group": "alerts", "secret": False, "placeholder": "sutraflow-desk-alerts"},
    {"key": "TELEGRAM_BOT_TOKEN", "label": "Telegram Bot Token", "group": "alerts", "secret": True, "placeholder": "123456:ABC..."},
    {"key": "TELEGRAM_CHAT_ID", "label": "Telegram Chat ID", "group": "alerts", "secret": False, "placeholder": "-100..."},
]
ALLOWED_KEYS = {item["key"] for item in KEY_SCHEMA}
SECRET_KEYS = {item["key"] for item in KEY_SCHEMA if item["secret"]}

_LOCK = threading.RLock()
_STATE = {
    "unlocked": False,
    "passphrase_key": None,  # derived 32-byte DEK kept only in RAM while unlocked
    "salt": None,
    "data": None,  # decrypted dict: {profile, license, keys, risk_defaults}
    "injected_keys": set(),
    "sessions": {},  # token -> {email, expires_at}
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _derive_key(passphrase: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations, dklen=32)


def _mask_value(val: str, is_secret: bool) -> str:
    if not val:
        return ""
    if not is_secret:
        return val
    if len(val) <= 6:
        return "•" * len(val)
    return f"{val[:3]}••••{val[-4:]}"


def _read_envelope() -> dict | None:
    if not os.path.exists(VAULT_PATH):
        return None
    with open(VAULT_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_envelope(dek: bytes, salt: bytes, payload: dict):
    nonce = os.urandom(12)
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(dek).encrypt(nonce, plaintext, b"sutraflow-byok-vault-v1")
    envelope = {
        "version": 1,
        "kdf": "PBKDF2-HMAC-SHA256",
        "iterations": PBKDF2_ITERATIONS,
        "cipher": "AES-256-GCM",
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
        "ciphertext_b64": base64.b64encode(ct).decode("ascii"),
        "email": payload.get("profile", {}).get("email", ""),
        "updated_at": _now_iso(),
    }
    tmp_path = VAULT_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(envelope, f, indent=2)
    os.replace(tmp_path, VAULT_PATH)
    try:
        from supabase_sync import push_vault_envelope
        push_vault_envelope(envelope, payload.get("profile"), payload.get("license"))
    except Exception:
        pass


def _sync_env_from_vault():
    """Inject unlocked vault keys into process os.environ for sub-ms lookup across all modules."""
    data = _STATE.get("data") or {}
    keys = data.get("keys") or {}
    for k in list(_STATE["injected_keys"]):
        if k not in keys or not keys[k]:
            os.environ.pop(k, None)
            _STATE["injected_keys"].discard(k)
    for k, v in keys.items():
        if k in ALLOWED_KEYS and v:
            os.environ[k] = str(v)
            _STATE["injected_keys"].add(k)


def _clear_injected_env():
    for k in list(_STATE["injected_keys"]):
        os.environ.pop(k, None)
    _STATE["injected_keys"].clear()


def _create_session(email: str) -> str:
    token = secrets.token_urlsafe(32)
    _STATE["sessions"][token] = {"email": email, "expires_at": time.time() + SESSION_TTL_SEC}
    return token


def validate_session(token: str | None) -> bool:
    if not token:
        return False
    with _LOCK:
        if not _STATE["unlocked"]:
            return False
        sess = _STATE["sessions"].get(token)
        if not sess:
            return False
        if sess["expires_at"] < time.time():
            _STATE["sessions"].pop(token, None)
            return False
        return True


def _license_hmac_secret() -> str:
    """Private HMAC secret for offline fulfillment/dev only (set SUTRA_LICENSE_SECRET)."""
    return (os.environ.get("SUTRA_LICENSE_SECRET") or "").strip()


def validate_license_key(raw_key: str) -> dict:
    """Validate structured SutraFlow license key (SUTRA-<TIER>-<CODE>-<CHK4>).

    Commercial security: never embed a shared signing salt in client code.
    When SUTRA_LICENSE_SECRET is present (server/admin fulfillment), verify HMAC-SHA256.
    Otherwise validate format only and require server-side Supabase redemption
    via redeem_license_online() for paid tier activation.
    """
    key = (raw_key or "").strip().upper()
    if not key:
        return {"valid": False, "tier": "COMMUNITY_BYOK", "status": "unlicensed", "label": "Local BYOK Edition"}
    parts = key.split("-")
    if len(parts) == 4 and parts[0] == "SUTRA" and parts[1] in ("PRO", "DESK", "INSTITUTIONAL", "FOUNDER", "TRIAL"):
        secret = _license_hmac_secret()
        if secret:
            body = f"{parts[0]}-{parts[1]}-{parts[2]}"
            expected = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()[:4].upper()
            if hmac.compare_digest(parts[3], expected):
                return {"valid": True, "tier": parts[1], "status": "active", "label": f"SutraFlow {parts[1].title()} License"}
            return {"valid": False, "tier": "INVALID", "status": "invalid", "label": "Invalid License Signature"}
        return {
            "valid": False,
            "tier": "COMMUNITY_BYOK",
            "status": "server_verify_required",
            "label": "Verify online via Supabase to activate paid tier",
        }
    return {"valid": False, "tier": "INVALID", "status": "invalid", "label": "Invalid License Format"}


def generate_license_key(tier: str = "PRO", code: str | None = None) -> str:
    """Server/admin-only license key generator (requires SUTRA_LICENSE_SECRET env var)."""
    secret = _license_hmac_secret()
    if not secret:
        raise RuntimeError("SUTRA_LICENSE_SECRET environment variable must be set to mint license keys.")
    t = tier.strip().upper()
    c = (code or secrets.token_hex(4)).upper()
    body = f"SUTRA-{t}-{c}"
    chk = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()[:4].upper()
    return f"{body}-{chk}"


def get_vault_secret(name: str) -> str | None:
    """Fast O(1) RAM lookup used by broker_bridge._get_env()."""
    with _LOCK:
        if not _STATE["unlocked"] or not _STATE["data"]:
            return None
        val = (_STATE["data"].get("keys") or {}).get(name)
        return str(val) if val else None


def get_auth_status(session_token: str | None = None) -> dict:
    with _LOCK:
        env = _read_envelope()
        initialized = env is not None
        unlocked = _STATE["unlocked"]
        authed = validate_session(session_token) if session_token else False
        profile = (_STATE["data"] or {}).get("profile", {}) if unlocked else {"email": (env or {}).get("email", "")}
        lic = (_STATE["data"] or {}).get("license", {}) if unlocked else {}
        return {
            "ok": True,
            "initialized": initialized,
            "unlocked": unlocked,
            "authenticated": authed,
            "email": profile.get("email", ""),
            "accepted_disclaimer": bool(profile.get("accepted_disclaimer", False)),
            "license": lic if unlocked else {"tier": "LOCKED" if initialized else "UNINITIALIZED"},
            "vault_file_exists": initialized,
        }


def setup_vault(email: str, passphrase: str, license_key: str = "", accepted_disclaimer: bool = False) -> dict:
    email_clean = (email or "").strip().lower()
    if not email_clean or "@" not in email_clean:
        return {"ok": False, "error": "Please enter a valid account email."}
    if not passphrase or len(passphrase) < 8:
        return {"ok": False, "error": "Master passphrase must be at least 8 characters."}
    if not accepted_disclaimer:
        return {"ok": False, "error": "You must acknowledge the trading software risk disclaimer."}

    with _LOCK:
        if os.path.exists(VAULT_PATH):
            return {"ok": False, "error": "Vault already initialized. Use Unlock instead."}
        salt = os.urandom(16)
        dek = _derive_key(passphrase, salt)
        lic_info = validate_license_key(license_key) if license_key.strip() else {
            "valid": True, "tier": "TRIAL_BYOK", "status": "active", "label": "Local BYOK Trial"
        }
        payload = {
            "profile": {
                "email": email_clean,
                "created_at": _now_iso(),
                "accepted_disclaimer": True,
                "disclaimer_ts": _now_iso(),
            },
            "license": {
                "key_masked": _mask_value(license_key.strip().upper(), True) if license_key.strip() else "",
                **lic_info,
            },
            "keys": {
                "ALPACA_BASE_URL": "https://paper-api.alpaca.markets",
                "IBKR_HOST": "127.0.0.1",
                "IBKR_PORT": "7497",
                "TV_WEBHOOK_SECRET": "SUTRAFLOW_TV_" + secrets.token_hex(4).upper(),
            },
            "risk_defaults": {
                "paper_first": True,
                "require_live_confirm": True,
                "default_dll": 500.0,
            },
        }
        _write_envelope(dek, salt, payload)
        _STATE["unlocked"] = True
        _STATE["passphrase_key"] = dek
        _STATE["salt"] = salt
        _STATE["data"] = payload
        _sync_env_from_vault()
        token = _create_session(email_clean)
        return {"ok": True, "token": token, "email": email_clean, "license": payload["license"]}


def unlock_vault(passphrase: str) -> dict:
    with _LOCK:
        env = _read_envelope()
        if not env:
            return {"ok": False, "error": "No vault found. Create your Sovereign Vault first."}
        try:
            salt = base64.b64decode(env["salt_b64"])
            nonce = base64.b64decode(env["nonce_b64"])
            ct = base64.b64decode(env["ciphertext_b64"])
            iters = int(env.get("iterations", PBKDF2_ITERATIONS))
            dek = _derive_key(passphrase or "", salt, iters)
            raw = AESGCM(dek).decrypt(nonce, ct, b"sutraflow-byok-vault-v1")
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return {"ok": False, "error": "Invalid master passphrase (AES-256-GCM authentication failed)."}

        _STATE["unlocked"] = True
        _STATE["passphrase_key"] = dek
        _STATE["salt"] = salt
        _STATE["data"] = payload
        _sync_env_from_vault()
        email = payload.get("profile", {}).get("email", "")
        token = _create_session(email)
        return {"ok": True, "token": token, "email": email, "license": payload.get("license", {})}


def lock_vault() -> dict:
    with _LOCK:
        _clear_injected_env()
        _STATE["unlocked"] = False
        _STATE["passphrase_key"] = None
        _STATE["salt"] = None
        _STATE["data"] = None
        _STATE["sessions"].clear()
        return {"ok": True, "locked": True}


def get_vault_snapshot() -> dict:
    """Return schema + masked key status (never plaintext secrets)."""
    with _LOCK:
        if not _STATE["unlocked"] or not _STATE["data"]:
            return {"ok": False, "error": "Vault is locked."}
        keys = _STATE["data"].get("keys") or {}
        items = []
        for meta in KEY_SCHEMA:
            k = meta["key"]
            v = str(keys.get(k) or "")
            items.append({
                **meta,
                "configured": bool(v),
                "masked": _mask_value(v, meta["secret"]),
                "source": "vault" if v else ("os_env" if os.environ.get(k) else "none"),
            })
        return {
            "ok": True,
            "profile": _STATE["data"].get("profile", {}),
            "license": _STATE["data"].get("license", {}),
            "risk_defaults": _STATE["data"].get("risk_defaults", {}),
            "items": items,
            "configured_count": sum(1 for x in items if x["configured"]),
        }


def save_vault_keys(updates: dict, license_key: str | None = None, risk_defaults: dict | None = None) -> dict:
    with _LOCK:
        if not _STATE["unlocked"] or not _STATE["data"]:
            return {"ok": False, "error": "Vault is locked."}
        keys = _STATE["data"].setdefault("keys", {})
        changed = []
        for k, v in (updates or {}).items():
            if k not in ALLOWED_KEYS:
                continue
            s = str(v or "").strip()
            if s == "__DELETE__":
                keys.pop(k, None)
                changed.append(k)
            elif s and "••••" not in s:
                keys[k] = s
                changed.append(k)
        if license_key is not None and license_key.strip():
            lic = validate_license_key(license_key)
            if not lic["valid"]:
                return {"ok": False, "error": "Invalid license key format. Expected SUTRA-<TIER>-<CODE>-<CHK4>."}
            _STATE["data"]["license"] = {"key_masked": _mask_value(license_key.strip().upper(), True), **lic}
        if isinstance(risk_defaults, dict):
            _STATE["data"].setdefault("risk_defaults", {}).update(risk_defaults)
        _write_envelope(_STATE["passphrase_key"], _STATE["salt"], _STATE["data"])
        _sync_env_from_vault()
        return {"ok": True, "updated": changed, "snapshot": get_vault_snapshot()}


def import_system_env_to_vault() -> dict:
    """One-click migration of existing Windows User Environment Variables into the encrypted BYOK vault."""
    with _LOCK:
        if not _STATE["unlocked"] or not _STATE["data"]:
            return {"ok": False, "error": "Vault is locked."}
        keys = _STATE["data"].setdefault("keys", {})
        imported = []
        for meta in KEY_SCHEMA:
            k = meta["key"]
            if keys.get(k):
                continue
            val = os.environ.get(k) or ""
            if not val and os.name == "nt":
                try:
                    val = subprocess.check_output(
                        ["powershell", "-NoProfile", "-Command", f'[Environment]::GetEnvironmentVariable("{k}", "User")'],
                        text=True,
                        timeout=3,
                    ).strip()
                except Exception:
                    val = ""
            if val:
                keys[k] = val
                imported.append(k)
        if imported:
            _write_envelope(_STATE["passphrase_key"], _STATE["salt"], _STATE["data"])
            _sync_env_from_vault()
        return {"ok": True, "imported": imported, "count": len(imported), "snapshot": get_vault_snapshot()}


def export_encrypted_vault() -> dict:
    env = _read_envelope()
    if not env:
        return {"ok": False, "error": "No encrypted vault exists yet."}
    return {"ok": True, "filename": f"sutraflow_byok_vault_backup_{int(time.time())}.enc.json", "envelope": env}


def wipe_vault() -> dict:
    with _LOCK:
        lock_vault()
        if os.path.exists(VAULT_PATH):
            os.remove(VAULT_PATH)
        return {"ok": True, "wiped": True}


def test_provider_connection(provider: str) -> dict:
    """Real live connectivity test per BYOK provider (Rule 1: zero mocks)."""
    p = (provider or "").strip().lower()
    t0 = time.time()
    try:
        if p == "alpaca":
            k, s = os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", "")
            base = os.environ.get("ALPACA_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
            if not k or not s:
                return {"ok": False, "provider": p, "error": "Missing ALPACA_API_KEY or ALPACA_SECRET_KEY."}
            req = urllib.request.Request(f"{base}/v2/account", headers={"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s})
            with urllib.request.urlopen(req, timeout=8) as r:
                acc = json.loads(r.read().decode("utf-8"))
                return {"ok": True, "provider": p, "ms": int((time.time() - t0) * 1000),
                        "detail": f"Status: {acc.get('status')} | Equity: ${float(acc.get('equity', 0)):,.2f}"}
        if p == "groq":
            k = os.environ.get("GROQ_API_KEY", "")
            if not k:
                return {"ok": False, "provider": p, "error": "Missing GROQ_API_KEY."}
            req = urllib.request.Request("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {k}"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
                return {"ok": True, "provider": p, "ms": int((time.time() - t0) * 1000),
                        "detail": f"Connected ({len(data.get('data', []))} models available)"}
        if p == "openai":
            k = os.environ.get("OPENAI_API_KEY", "")
            if not k:
                return {"ok": False, "provider": p, "error": "Missing OPENAI_API_KEY."}
            req = urllib.request.Request("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {k}"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
                return {"ok": True, "provider": p, "ms": int((time.time() - t0) * 1000),
                        "detail": f"Connected ({len(data.get('data', []))} models)"}
        if p == "ibkr":
            host = os.environ.get("IBKR_HOST", "127.0.0.1")
            port = int(os.environ.get("IBKR_PORT", "7497"))
            with socket.create_connection((host, port), timeout=2.5):
                return {"ok": True, "provider": p, "ms": int((time.time() - t0) * 1000),
                        "detail": f"IBKR Socket reachable at {host}:{port}"}
        if p == "ntfy":
            topic = os.environ.get("NTFY_TOPIC", "").strip()
            if not topic:
                return {"ok": False, "provider": p, "error": "Set NTFY_TOPIC first."}
            req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=b"SutraFlow BYOK Vault test ping.", method="POST",
                                         headers={"Title": "SutraFlow Vault Test"})
            with urllib.request.urlopen(req, timeout=6) as r:
                return {"ok": True, "provider": p, "ms": int((time.time() - t0) * 1000), "detail": f"Push sent to ntfy.sh/{topic}"}
        return {"ok": False, "provider": p, "error": f"Unknown provider '{p}'."}
    except urllib.error.HTTPError as e:
        return {"ok": False, "provider": p, "error": f"HTTP {e.code}: authentication or endpoint rejected."}
    except Exception as e:
        return {"ok": False, "provider": p, "error": str(e)}

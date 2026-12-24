"""
SutraFlow Zero-Knowledge Supabase Cloud Sync
Pushes ONLY AES-256-GCM encrypted vault envelopes (salt_b64, nonce_b64, ciphertext_b64)
and safe profile metadata to Supabase under strict user-scoped RLS.
Plaintext API keys and service-role keys never exist on client machines.
"""

import json
import os
import urllib.error
import urllib.request

from broker_bridge import _get_env

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSION_PATH = os.path.join(BASE_DIR, "cache", "supabase_session.json")


def _sb_cfg() -> tuple[str, str]:
    url = _get_env("SUPABASE_URL").rstrip("/")
    anon = _get_env("SUPABASE_ANON_KEY")
    return url, anon


def _http_json(url: str, method: str = "GET", headers: dict | None = None, payload: dict | list | None = None, timeout: int = 12) -> tuple[int, dict | list]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "ignore").strip()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore").strip()
        try:
            err_obj = json.loads(raw) if raw else {"error": str(e)}
        except Exception:
            err_obj = {"error": raw or str(e)}
        return e.code, err_obj


def _load_session() -> dict:
    try:
        if os.path.exists(SESSION_PATH):
            with open(SESSION_PATH, "r", encoding="utf-8") as fh:
                return json.load(fh)
    except Exception:
        pass
    return {}


def _save_session(sess: dict) -> None:
    os.makedirs(os.path.dirname(SESSION_PATH), exist_ok=True)
    with open(SESSION_PATH, "w", encoding="utf-8") as fh:
        json.dump(sess, fh, indent=2)


def get_supabase_status() -> dict:
    url, anon = _sb_cfg()
    sess = _load_session()
    return {
        "ok": True,
        "configured": bool(url and anon),
        "url": url,
        "signed_in": bool(sess.get("access_token") and sess.get("user_id")),
        "email": sess.get("email", ""),
        "user_id": sess.get("user_id", ""),
    }


def sign_in_or_up(email: str, password: str) -> dict:
    """Authenticate with Supabase Auth (email+password) and cache session token."""
    url, anon = _sb_cfg()
    if not url or not anon:
        return {"ok": False, "error": "Missing SUPABASE_URL or SUPABASE_ANON_KEY in .env."}

    hdrs = {"apikey": anon, "Authorization": f"Bearer {anon}"}
    code, res = _http_json(
        f"{url}/auth/v1/token?grant_type=password",
        method="POST",
        headers=hdrs,
        payload={"email": email, "password": password},
    )
    if code == 200 and isinstance(res, dict) and res.get("access_token"):
        user = res.get("user") or {}
        sess = {"access_token": res["access_token"], "user_id": user.get("id", ""), "email": email}
        _save_session(sess)
        return {"ok": True, "action": "signed_in", **sess}

    # Try signup if user does not exist yet
    code2, res2 = _http_json(
        f"{url}/auth/v1/signup",
        method="POST",
        headers=hdrs,
        payload={"email": email, "password": password},
    )
    if code2 in (200, 201) and isinstance(res2, dict):
        tok = res2.get("access_token") or ""
        user = res2.get("user") or res2
        uid = user.get("id", "")
        if tok and uid:
            sess = {"access_token": tok, "user_id": uid, "email": email}
            _save_session(sess)
            return {"ok": True, "action": "signed_up", **sess}
        return {
            "ok": False,
            "needs_email_confirm": True,
            "email": email,
            "user_id": uid,
            "error": "Supabase signup created user — confirm your verification email, then sign in.",
        }

    msg = res.get("error_description") or res.get("msg") or res.get("error") or f"Auth HTTP {code}"
    return {"ok": False, "error": str(msg)}


def redeem_license_online(license_key: str) -> dict:
    """Redeem a commercial license key via server-side Supabase RPC (RLS-safe)."""
    url, anon = _sb_cfg()
    sess = _load_session()
    bearer = sess.get("access_token")
    if not url or not anon or not bearer:
        return {"ok": False, "error": "Sign in to Supabase first to verify your license key."}
    hdrs = {"apikey": anon, "Authorization": f"Bearer {bearer}"}
    code, res = _http_json(
        f"{url}/rest/v1/rpc/redeem_sutra_license",
        method="POST",
        headers=hdrs,
        payload={"p_license_key": (license_key or "").strip().upper()},
    )
    if code == 200 and isinstance(res, dict):
        return res
    return {"ok": False, "status": code, "error": res}


def push_vault_envelope(envelope: dict, profile: dict | None = None, license_info: dict | None = None) -> dict:
    """Upsert safe profile metadata + zero-knowledge encrypted vault envelope to Supabase."""
    url, anon = _sb_cfg()
    if not url or not anon:
        return {"ok": False, "error": "Supabase not configured."}

    email = (envelope.get("email") or (profile or {}).get("email") or "").strip().lower()
    if not email:
        return {"ok": False, "error": "Missing email on vault envelope."}

    sess = _load_session()
    user_id = sess.get("user_id") if sess.get("email", "").lower() == email else None
    bearer = sess.get("access_token") if user_id else None
    if not user_id or not bearer:
        return {"ok": False, "error": "No active Supabase session for this email. Please sign in first."}

    hdrs = {
        "apikey": anon,
        "Authorization": f"Bearer {bearer}",
        "Prefer": "resolution=merge-duplicates,return=representation",
    }

    # Never send client-controlled role or license_tier; Supabase owns those server-side.
    prof_row = {
        "id": user_id,
        "email": email,
        "accepted_disclaimer": bool((profile or {}).get("accepted_disclaimer", True)),
        "updated_at": envelope.get("updated_at"),
    }
    p_code, p_res = _http_json(f"{url}/rest/v1/sutra_profiles?on_conflict=id", method="POST", headers=hdrs, payload=prof_row)
    if p_code not in (200, 201):
        return {"ok": False, "step": "sutra_profiles", "status": p_code, "error": p_res}

    vault_row = {
        "user_id": user_id,
        "version": int(envelope.get("version", 1)),
        "kdf": envelope.get("kdf", "PBKDF2-HMAC-SHA256"),
        "iterations": int(envelope.get("iterations", 600000)),
        "cipher": envelope.get("cipher", "AES-256-GCM"),
        "salt_b64": envelope["salt_b64"],
        "nonce_b64": envelope["nonce_b64"],
        "ciphertext_b64": envelope["ciphertext_b64"],
        "updated_at": envelope.get("updated_at"),
    }
    v_code, v_res = _http_json(f"{url}/rest/v1/sutra_vaults?on_conflict=user_id", method="POST", headers=hdrs, payload=vault_row)
    if v_code not in (200, 201):
        return {"ok": False, "step": "sutra_vaults", "status": v_code, "error": v_res}

    return {"ok": True, "user_id": user_id, "email": email, "synced_at": envelope.get("updated_at")}

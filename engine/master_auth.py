"""
SutraFlow Multi-Tenant Vault Router & Hidden Master Account Enclave
Rule 3 & Rule 7 Compliant:
- Every user gets an isolated AES-256-GCM vault: cache/vaults/<email_hash>.enc
- The Master Account (role='MASTER') is stored in a separate hidden enclave
  (cache/master_account.enc) invisible to standard users and user listings.
- Zero-Knowledge: Even the Master Account cannot decrypt any user's BYOK keys.
"""

import hashlib
import os

from byok_vault import generate_license_key

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAULTS_DIR = os.path.join(BASE_DIR, "cache", "vaults")
MASTER_VAULT_PATH = os.path.join(BASE_DIR, "cache", "master_account.enc")
os.makedirs(VAULTS_DIR, exist_ok=True)

MASTER_EMAIL = os.environ.get("SUTRA_MASTER_EMAIL", "").strip().lower()


def is_master_email(email: str) -> bool:
    configured = os.environ.get("SUTRA_MASTER_EMAIL", MASTER_EMAIL).strip().lower()
    return bool(configured) and (email or "").strip().lower() == configured


def get_vault_path_for_email(email: str) -> str:
    clean = (email or "").strip().lower()
    if is_master_email(clean):
        return MASTER_VAULT_PATH
    h = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]
    return os.path.join(VAULTS_DIR, f"{h}.enc")


def get_tenant_stats() -> dict:
    """Anonymized tenant count for Master Account only (never exposes emails or keys)."""
    files = [f for f in os.listdir(VAULTS_DIR) if f.endswith(".enc")]
    return {
        "ok": True,
        "total_user_vaults": len(files),
        "master_enclave_active": os.path.exists(MASTER_VAULT_PATH),
    }


def mint_commercial_license(tier: str = "PRO") -> dict:
    t = (tier or "PRO").strip().upper()
    if t not in ("PRO", "DESK", "INSTITUTIONAL", "FOUNDER", "TRIAL"):
        return {"ok": False, "error": "Invalid tier. Use PRO, DESK, INSTITUTIONAL, FOUNDER, or TRIAL."}
    return {"ok": True, "tier": t, "license_key": generate_license_key(t)}

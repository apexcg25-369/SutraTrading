# SutraFlow Trading Desk — Commercial Readiness & Security Audit (v2.8 → v2.9)

**Audit Date:** December 23, 2026  
**Scope:** Top-down review of `01_TRADING/` for selling SutraFlow Trading Desk as a commercial BYOK product/service.  
**Verdict:** **Architecture is strong, NOT ready to ship to paying customers until the 5 P0 blockers below are cleared.**

---

## P0 — Must Fix Before Selling / Pushing to Public or Customer Distribution

1. **Remove Hardcoded Personal Email from Distributed Code**
   - `engine/master_auth.py:20` — `MASTER_EMAIL = "pinnacleconsulting432@gmail.com"` (currently bundled into `dist/SutraFlow_Trading_Desk_v2.8_BYOK.zip`).
   - `engine/supabase_sync.py:176` — checks `email == "pinnacleconsulting432@gmail.com"` to assign `"role": "master"`.
   - `engine/sutra_market_engine.py:26` — SEC `User-Agent` header includes personal Gmail.
   - **Fix:** Move master identity check to server-side Supabase role/claims and replace the SEC `User-Agent` with a neutral support address or user-configured value.

2. **Fix Easily Forged Client-Side License Keys**
   - `engine/byok_vault.py:171` validates license keys with a public SHA-256 salt (`":SUTRAFLOW-2026"`). Anyone who receives the Python ZIP can generate unlimited `INSTITUTIONAL` keys.
   - **Fix:** Verify licenses server-side via Supabase RPC (tied to Stripe checkout webhook) or asymmetric **Ed25519** signed JWTs/license blobs where only the server holds the private key.

3. **Lock Down Supabase RLS `UPDATE` Policy on `sutra_profiles`**
   - `supabase/schema.sql:33-37` allows authenticated users to update any column on their own row — meaning a user could self-promote `role = 'master'` or `license_tier = 'INSTITUTIONAL'`.
   - **Fix:** Restrict updates to safe profile columns (e.g., `accepted_disclaimer`, `disclaimer_ts`) via a `BEFORE UPDATE` trigger or column-level `GRANT`, leaving `role` and `license_tier` server-controlled only.

4. **Never Ship or Request `SUPABASE_SERVICE_ROLE_KEY` on Client Machines**
   - `.env.example:34` and `engine/supabase_sync.py` reference `SUPABASE_SERVICE_ROLE_KEY`. That key bypasses all Supabase RLS rules and must live **only** on your backend/edge functions, never in a desktop client `.env`.
   - **Fix:** Remove `SUPABASE_SERVICE_ROLE_KEY` from `.env.example` and client code; handle user creation/confirmation via standard Supabase Auth email verification or a backend edge function.

5. **Keep Personal Secrets & Handoff Notes Out of Git**
   - `SESSION_HANDOFF_12.07.2026.md` (currently untracked) contains the plaintext master email and founder license key.
   - **Fix:** Exclude/remove founder credentials from repo-tracked markdown before running `git push` to GitHub. Review the 7 modified + 6 untracked files in `git status` before committing.

---

## P1 — v2.9 Nightly Research Loop & Morning Digest Alignment

Blueprint stored at: [`docs/SUTRAFLOW_NIGHTLY_RESEARCH_LOOP_BLUEPRINT.md`](SUTRAFLOW_NIGHTLY_RESEARCH_LOOP_BLUEPRINT.md)

Adjustments required before implementation:
- **DB paths:** Blueprint references `engine/market_cache.db` and `engine/research_log.duckdb`; actual SQLite cache is at **`cache/market_cache.db`**. Put **`cache/research_log.duckdb`** in `cache/` so binary DBs stay gitignored and out of `engine/`.
- **Historical bar depth:** `cache/market_cache.db` is currently ~586 KB. Backfill/verify sufficient 5m bar history per watchlist ticker before enforcing `oos_trades >= 30` on a 70/30 split.
- **Cross-platform env loading:** `engine/alert_dispatcher.py` falls back to `powershell` for env vars. Switch it to `engine/env_loader.py` so Linux/Ubuntu cron runs cleanly.
- **Market-open timing note:** At `06:00 PT` (`09:00 ET`), regular trading hours have not opened yet — label `sector_breadth.py` and `gex_engine.py` snapshots as pre-market / prior close in the digest.
- **Anti-OOS-snooping guard:** Running nightly against the exact same 30% OOS window accumulates selection bias over time. Add a `trial_number` / rolling walk-forward window and require a 2-week paper-trade forward check before promoting any `CANDIDATE` to live.
- **Dependencies:** Add `duckdb` to `requirements.txt` once `research_store.py` is implemented.

---

## P2 — Packaging & Distribution Cleanup

- `package_release.py` omits `supabase/schema.sql`, `.env.example`, and `docs/`. Decide whether `supabase/schema.sql` is internal-only (for your hosted SaaS backend) or customer-self-hosted (in which case include it after fixing RLS).
- Rebuild `dist/SutraFlow_Trading_Desk_v2.8_BYOK.zip` only **after** P0 fixes are complete and verified.
- Add a clean `LICENSE` / EULA and Terms of Service note covering non-RIA disclaimer, broker execution liability, and refund/support policy.
- Check `git ls-remote origin` / repo permissions (`apexcg25-369/SutraTrading.git`) — no branches are currently pushed.

---

## What Already Looks Solid (Keep As-Is)
- **Zero-secret `.gitignore`** correctly ignores `.venv/`, `cache/`, `logs/`, `dist/`, `*.enc`, `*.db`, `.env`, `*.pdf`.
- **Clean BYOK encryption design:** AES-256-GCM + 600,000-round PBKDF2-HMAC-SHA256 in `byok_vault.py`.
- **Lean Python dependency footprint:** Almost pure stdlib plus `cryptography`, `yfinance`, `requests`, `ib_async`.
- **Execution safety rails:** Unified single-position OCO consolidation, opposite-direction auto-flatten, 20% notional cap, SPY/QQQ correlation guard, DLL auto-flatten/lockout.
- **Disciplined v2.9 air-gap:** Read-only market data access, zero import of `broker_bridge.py`, deterministic math, skeptical LLM audit, and logging of all rejected trials.

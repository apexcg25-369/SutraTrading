/* ==========================================================================
   SutraFlow Settings Gearbox + Sovereign BYOK Vault + Login Gate
   Modular Client Controller (<350 lines, Rule 3 compliant)
   ========================================================================== */

(function () {
  const IS_HTTP = window.location.protocol.startsWith('http');
  const API_BASE = IS_HTTP ? '' : 'http://127.0.0.1:8787';

  // Inject PWA manifest only over HTTP(S) to avoid Chrome file:// CORS console errors
  if (IS_HTTP && !document.querySelector('link[rel="manifest"]')) {
    const m = document.createElement('link');
    m.rel = 'manifest';
    m.href = '/manifest.json';
    document.head.appendChild(m);
  }

  const state = {
    auth: null,
    vault: null,
    token: sessionStorage.getItem('sutra_vault_token') || '',
    activeTab: 'brokers',
    modalOpen: false,
  };

  function el(id) { return document.getElementById(id); }

  function setStatus(msg, kind = '') {
    const s = el('gbStatusMsg');
    if (!s) return;
    s.textContent = msg || '';
    s.className = 'gb-status' + (kind ? ' ' + kind : '');
  }

  async function api(path, method = 'GET', body = null) {
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers['X-Sutra-Session'] = state.token;
    const opts = { method, headers };
    if (IS_HTTP) opts.credentials = 'same-origin';
    if (body !== null) opts.body = JSON.stringify(body);
    try {
      const r = await fetch(API_BASE + path, opts);
      const data = await r.json().catch(() => ({ ok: false, error: 'Invalid server response' }));
      return { status: r.status, data };
    } catch (e) {
      return { status: 0, data: { ok: false, error: 'Server offline on 127.0.0.1:8787. Start LAUNCH_SUTRAFLOW_DESK.bat first.' } };
    }
  }

  function ensureShell() {
    if (el('gbBackdrop')) return;
    const div = document.createElement('div');
    div.id = 'gbBackdrop';
    div.className = 'gb-backdrop';
    div.innerHTML = `<div class="gb-modal" id="gbModal" role="dialog" aria-modal="true"></div>`;
    div.addEventListener('click', (e) => {
      if (e.target === div) closeSutraGearbox();
    });
    document.body.appendChild(div);
  }

  function updateTopbarDot() {
    const dot = el('gbVaultDot');
    const btn = el('btnGearbox');
    if (!dot || !state.auth) return;
    if (state.auth.unlocked && state.auth.authenticated) {
      dot.className = 'gb-dot unlocked';
      if (btn) btn.title = `SutraFlow Gearbox — Vault Unlocked (${state.auth.email || 'Active'})`;
    } else if (state.auth.initialized) {
      dot.className = 'gb-dot';
      if (btn) btn.title = 'SutraFlow Gearbox — Vault Locked (Click to Unlock)';
    } else {
      dot.className = 'gb-dot setup';
      if (btn) btn.title = 'SutraFlow Gearbox — Setup Sovereign BYOK Vault';
    }
  }

  async function refreshAuthStatus() {
    const { data } = await api('/api/auth/status');
    if (data && data.ok) {
      state.auth = data;
      updateTopbarDot();
    }
    return state.auth;
  }

  function renderAuthGate() {
    const modal = el('gbModal');
    const isInit = state.auth && state.auth.initialized;
    modal.className = 'gb-modal compact';
    if (!isInit) {
      modal.innerHTML = `
        <div class="gb-header">
          <div class="gb-title">
            <span class="mi" style="color:var(--accent-primary)">encrypted</span>
            <span>Create Sovereign BYOK Vault</span>
          </div>
          <button class="gb-btn" onclick="closeSutraGearbox()">✕</button>
        </div>
        <div class="gb-body">
          <div class="gb-card">
            <div style="font-size:0.75rem;color:var(--text-secondary);line-height:1.45;margin-bottom:10px;">
              Your broker & AI keys are encrypted locally with <strong>AES-256-GCM + 600,000-round PBKDF2</strong>. Plaintext secrets never leave your machine.
            </div>
            <div class="gb-field" style="margin-bottom:8px;">
              <label>Account Email</label>
              <input id="gbSetupEmail" type="email" placeholder="trader@domain.com" autocomplete="email" />
            </div>
            <div class="gb-field" style="margin-bottom:8px;">
              <label>Master Vault Passphrase (min 8 chars)</label>
              <input id="gbSetupPass" type="password" placeholder="Strong master passphrase" autocomplete="new-password" />
            </div>
            <div class="gb-field" style="margin-bottom:10px;">
              <label>License Key (Optional — blank starts Local BYOK Trial)</label>
              <input id="gbSetupLic" type="text" placeholder="SUTRA-PRO-XXXXXXXX-XXXX" />
            </div>
            <label class="gb-check">
              <input id="gbSetupDisclaimer" type="checkbox" />
              <span>I acknowledge SutraFlow Trading Desk is <strong>analytical & execution software only</strong>, not investment advice or a registered broker-dealer. I assume full responsibility for live orders and API keys.</span>
            </label>
          </div>
        </div>
        <div class="gb-footer">
          <div id="gbStatusMsg" class="gb-status">Zero-Knowledge Local Enclave</div>
          <button class="gb-btn-steel" onclick="window._gbSubmitSetup()">Create & Unlock Vault</button>
        </div>`;
    } else {
      modal.innerHTML = `
        <div class="gb-header">
          <div class="gb-title">
            <span class="mi" style="color:var(--accent-amber)">lock</span>
            <span>Unlock Sovereign Vault</span>
          </div>
          <button class="gb-btn" onclick="closeSutraGearbox()">✕</button>
        </div>
        <div class="gb-body">
          <div class="gb-card">
            <div style="font-size:0.76rem;color:var(--text-secondary);margin-bottom:10px;">
              Account: <strong style="color:var(--text-primary)">${state.auth.email || 'Local Operator'}</strong>
            </div>
            <div class="gb-field">
              <label>Master Passphrase</label>
              <input id="gbUnlockPass" type="password" placeholder="Enter vault passphrase" autocomplete="current-password"
                onkeydown="if(event.key==='Enter') window._gbSubmitUnlock()" />
            </div>
          </div>
        </div>
        <div class="gb-footer">
          <div id="gbStatusMsg" class="gb-status">AES-256-GCM Locked</div>
          <button class="gb-btn-steel" onclick="window._gbSubmitUnlock()">Unlock Gearbox</button>
        </div>`;
      setTimeout(() => { const inp = el('gbUnlockPass'); if (inp) inp.focus(); }, 60);
    }
  }

  function renderKeyFields(group) {
    const items = (state.vault?.items || []).filter(i => i.group === group);
    return items.map(it => {
      const badge = it.configured
        ? `<span style="color:var(--accent-green)">● Vault (${it.masked})</span>`
        : (it.source === 'os_env' ? `<span style="color:var(--accent-amber)">● OS Env</span>` : `<span style="color:var(--text-dim)">Not set</span>`);
      return `
        <div class="gb-field">
          <label><span>${it.label}</span>${badge}</label>
          <input data-vault-key="${it.key}" type="${it.secret ? 'password' : 'text'}"
            placeholder="${it.configured ? 'Leave blank to keep saved (' + it.masked + ')' : it.placeholder}"
            value="${!it.secret && it.configured ? it.masked : ''}" autocomplete="off" />
        </div>`;
    }).join('');
  }

  function renderGearboxConsole() {
    const modal = el('gbModal');
    const v = state.vault || {};
    const lic = v.license || {};
    const risk = v.risk_defaults || {};
    modal.className = 'gb-modal';
    const tabs = [
      ['brokers', 'Brokers (BYOK)'],
      ['ai_data', 'AI & Market Data'],
      ['alerts', 'Alerts & Webhook'],
      ['account', 'Account & License'],
      ['risk', 'Risk & Legal'],
    ];

    let tabHtml = '';
    if (state.activeTab === 'brokers') {
      tabHtml = `
        <div class="gb-card">
          <h4>
            <span>Multi-Broker API Credentials</span>
            <span class="gb-row">
              <button class="gb-btn" onclick="window._gbTest('alpaca')">Test Alpaca</button>
              <button class="gb-btn" onclick="window._gbTest('ibkr')">Test IBKR Socket</button>
            </span>
          </h4>
          <div class="gb-grid">${renderKeyFields('brokers')}</div>
        </div>`;
    } else if (state.activeTab === 'ai_data') {
      tabHtml = `
        <div class="gb-card">
          <h4>
            <span>AI Co-Pilot & Market Data Keys</span>
            <span class="gb-row">
              <button class="gb-btn" onclick="window._gbTest('groq')">Test Groq</button>
              <button class="gb-btn" onclick="window._gbTest('openai')">Test OpenAI</button>
            </span>
          </h4>
          <div class="gb-grid">${renderKeyFields('ai_data')}</div>
        </div>`;
    } else if (state.activeTab === 'alerts') {
      const origin = IS_HTTP ? window.location.origin : 'http://127.0.0.1:8787';
      tabHtml = `
        <div class="gb-card">
          <h4>
            <span>TradingView Webhook & Mobile Push</span>
            <button class="gb-btn" onclick="window._gbTest('ntfy')">Test ntfy Push</button>
          </h4>
          <div class="gb-grid">${renderKeyFields('alerts')}</div>
          <div style="margin-top:10px;">
            <div style="font-size:0.7rem;font-weight:700;color:var(--text-secondary);margin-bottom:4px;">Local Webhook Endpoint & Sample Payload</div>
            <div class="gb-code">POST ${origin}/tv-webhook  |  {"secret":"&lt;TV_WEBHOOK_SECRET&gt;","ticker":"NVDA","action":"BUY","qty":5,"broker":"ALPACA_PAPER"}</div>
          </div>
        </div>`;
    } else if (state.activeTab === 'account') {
      tabHtml = `
        <div class="gb-card">
          <h4><span>Operator Identity & Commercial License</span><span class="gb-badge green">${lic.label || lic.tier || 'ACTIVE'}</span></h4>
          <div class="gb-grid">
            <div class="gb-field">
              <label>Operator Email</label>
              <input value="${v.profile?.email || ''}" disabled />
            </div>
            <div class="gb-field">
              <label>Activate / Upgrade License Key ${lic.key_masked ? '(' + lic.key_masked + ')' : ''}</label>
              <input id="gbLicInput" placeholder="SUTRA-PRO-XXXXXXXX-XXXX" />
            </div>
          </div>
          <div class="gb-row" style="margin-top:12px;">
            <button class="gb-btn" onclick="window._gbImportEnv()">Import Existing OS Env Keys</button>
            <button class="gb-btn" onclick="window._gbExportVault()">Download Encrypted Backup</button>
            <button class="gb-btn" onclick="window._gbLockVault()">Lock Vault Now</button>
            <button class="gb-btn danger" onclick="window._gbWipeVault()">Wipe Vault</button>
          </div>
        </div>`;
    } else if (state.activeTab === 'risk') {
      tabHtml = `
        <div class="gb-card">
          <h4><span>Commercial Safety Rails & Legal Disclosure</span><span class="gb-badge amber">Paper-First Guard</span></h4>
          <div class="gb-grid" style="margin-bottom:10px;">
            <label class="gb-check"><input id="gbRiskPaper" type="checkbox" ${risk.paper_first !== false ? 'checked' : ''} /><span>Default new sessions to <strong>Paper Trading</strong></span></label>
            <label class="gb-check"><input id="gbRiskLiveConfirm" type="checkbox" ${risk.require_live_confirm !== false ? 'checked' : ''} /><span>Require confirmation before enabling <strong>Live FULL_AUTO</strong></span></label>
          </div>
          <div class="gb-field" style="max-width:240px;margin-bottom:10px;">
            <label>Default Daily Loss Limit ($ USD)</label>
            <input id="gbRiskDll" type="number" min="0" step="50" value="${risk.default_dll ?? 500}" />
          </div>
          <div class="gb-code" style="line-height:1.45;">
            DISCLAIMER: SutraFlow Trading Desk is a self-hosted software platform for market visualization, analytics, and user-configured order routing. It is NOT a registered investment advisor, CTA, or broker-dealer. All trading involves substantial risk of loss.
          </div>
        </div>`;
    }

    modal.innerHTML = `
      <div class="gb-header">
        <div class="gb-title">
          <span class="mi" style="color:var(--accent-primary)">settings</span>
          <span>SutraFlow Gearbox & BYOK Vault</span>
          <span class="gb-badge green">${v.configured_count || 0} Keys Secured</span>
        </div>
        <button class="gb-btn" onclick="closeSutraGearbox()">✕</button>
      </div>
      <div class="gb-tabs">
        ${tabs.map(([id, lbl]) => `<button class="gb-tab ${state.activeTab === id ? 'active' : ''}" onclick="window._gbTab('${id}')">${lbl}</button>`).join('')}
      </div>
      <div class="gb-body">${tabHtml}</div>
      <div class="gb-footer">
        <div id="gbStatusMsg" class="gb-status">AES-256-GCM Vault Unlocked • Zero Cloud Custody</div>
        <div class="gb-row">
          <button class="gb-btn" onclick="closeSutraGearbox()">Close</button>
          <button class="gb-btn-steel" onclick="window._gbSave()">Save to Encrypted Vault</button>
        </div>
      </div>`;
  }

  window.openSutraGearbox = async function () {
    ensureShell();
    state.modalOpen = true;
    el('gbBackdrop').classList.add('open');
    await refreshAuthStatus();
    if (state.auth && state.auth.unlocked && state.auth.authenticated) {
      const { data } = await api('/api/vault');
      if (data && data.ok) {
        state.vault = data;
        renderGearboxConsole();
        return;
      }
    }
    renderAuthGate();
  };

  window.closeSutraGearbox = function () {
    state.modalOpen = false;
    const b = el('gbBackdrop');
    if (b) b.classList.remove('open');
  };

  window._gbTab = function (t) { state.activeTab = t; renderGearboxConsole(); };

  window._gbSubmitSetup = async function () {
    setStatus('Deriving AES-256-GCM key (600k PBKDF2)...');
    const payload = {
      email: el('gbSetupEmail')?.value || '',
      passphrase: el('gbSetupPass')?.value || '',
      license_key: el('gbSetupLic')?.value || '',
      accepted_disclaimer: !!el('gbSetupDisclaimer')?.checked,
    };
    const { data } = await api('/api/auth/setup', 'POST', payload);
    if (!data.ok) { setStatus(data.error || 'Setup failed', 'err'); return; }
    if (data.token) { state.token = data.token; sessionStorage.setItem('sutra_vault_token', data.token); }
    await refreshAuthStatus();
    const snap = await api('/api/vault');
    state.vault = snap.data;
    renderGearboxConsole();
    setStatus('Sovereign Vault created & unlocked!', 'ok');
  };

  window._gbSubmitUnlock = async function () {
    setStatus('Decrypting vault...');
    const { data } = await api('/api/auth/unlock', 'POST', { passphrase: el('gbUnlockPass')?.value || '' });
    if (!data.ok) { setStatus(data.error || 'Unlock failed', 'err'); return; }
    if (data.token) { state.token = data.token; sessionStorage.setItem('sutra_vault_token', data.token); }
    await refreshAuthStatus();
    const snap = await api('/api/vault');
    state.vault = snap.data;
    renderGearboxConsole();
    setStatus('Vault unlocked.', 'ok');
  };

  window._gbSave = async function () {
    const updates = {};
    document.querySelectorAll('[data-vault-key]').forEach(inp => {
      const v = (inp.value || '').trim();
      if (v) updates[inp.getAttribute('data-vault-key')] = v;
    });
    const body = { keys: updates };
    const licInp = el('gbLicInput');
    if (licInp && licInp.value.trim()) body.license_key = licInp.value.trim();
    const paperEl = el('gbRiskPaper');
    if (paperEl) {
      body.risk_defaults = {
        paper_first: !!paperEl.checked,
        require_live_confirm: !!el('gbRiskLiveConfirm')?.checked,
        default_dll: Number(el('gbRiskDll')?.value || 500),
      };
    }
    setStatus('Encrypting & saving...');
    const { data } = await api('/api/vault/save', 'POST', body);
    if (!data.ok) { setStatus(data.error || 'Save failed', 'err'); return; }
    state.vault = data.snapshot;
    renderGearboxConsole();
    setStatus(`Saved ${data.updated?.length || 0} key(s) to AES-256-GCM vault.`, 'ok');
  };

  window._gbTest = async function (provider) {
    setStatus(`Testing live ${provider.toUpperCase()} connection...`);
    const { data } = await api('/api/vault/test', 'POST', { provider });
    if (data.ok) setStatus(`${provider.toUpperCase()} OK (${data.ms}ms): ${data.detail}`, 'ok');
    else setStatus(`${provider.toUpperCase()} Error: ${data.error}`, 'err');
  };

  window._gbImportEnv = async function () {
    setStatus('Scanning Windows User Environment Variables...');
    const { data } = await api('/api/vault/import-env', 'POST', {});
    if (!data.ok) { setStatus(data.error || 'Import failed', 'err'); return; }
    state.vault = data.snapshot;
    renderGearboxConsole();
    setStatus(`Imported ${data.count} key(s) into encrypted vault.`, 'ok');
  };

  window._gbExportVault = async function () {
    const { data } = await api('/api/vault/export');
    if (!data.ok) { setStatus(data.error || 'Export failed', 'err'); return; }
    const blob = new Blob([JSON.stringify(data.envelope, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = data.filename || 'sutraflow_vault_backup.enc.json';
    a.click();
    setStatus('Encrypted backup downloaded.', 'ok');
  };

  window._gbLockVault = async function () {
    await api('/api/auth/lock', 'POST', {});
    state.vault = null;
    state.token = '';
    sessionStorage.removeItem('sutra_vault_token');
    await refreshAuthStatus();
    renderAuthGate();
    setStatus('Vault locked & RAM cleared.', 'ok');
  };

  window._gbWipeVault = async function () {
    if (!confirm('Permanently delete your local encrypted BYOK vault? Make sure you downloaded a backup first.')) return;
    await api('/api/vault/wipe', 'POST', {});
    state.vault = null;
    state.token = '';
    sessionStorage.removeItem('sutra_vault_token');
    await refreshAuthStatus();
    renderAuthGate();
    setStatus('Vault wiped.', 'ok');
  };

  document.addEventListener('DOMContentLoaded', () => { refreshAuthStatus(); });
})();

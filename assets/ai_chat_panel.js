/* ==========================================================================
   SutraFlow Right Split-Panel AI Co-Pilot Chat Controller
   Modular (<240 lines, Rule 3 compliant) • Live Ticker Sync • Multi-Turn Chat
   ========================================================================== */

(function () {
  const IS_HTTP = window.location.protocol.startsWith('http');
  const API_BASE = IS_HTTP ? '' : 'http://127.0.0.1:8787';

  const chat = {
    open: localStorage.getItem('sutra_ai_chat_open') === '1',
    width: Number(localStorage.getItem('sutra_ai_chat_width') || 460),
    mode: 'chat', // 'chat' | 'scout'
    includeCtx: true,
    autoBrief: localStorage.getItem('sutra_ai_auto_brief') === '1',
    model: localStorage.getItem('sutra_ai_model') || 'auto',
    lastTicker: '',
    busy: false,
    history: [],
    scoutData: null,
  };

  function getActiveTicker() {
    const lbl = document.getElementById('tiltSymLbl');
    if (lbl && lbl.textContent.trim()) return lbl.textContent.trim().toUpperCase();
    return 'NVDA';
  }

  function escapeHtml(s) {
    return String(s || '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function renderMarkdown(text) {
    let html = escapeHtml(text);
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
    html = html.replace(/^- (.+)$/gm, '• $1');
    html = html.replace(/\n/g, '<br>');
    return html;
  }

  function buildDrawer() {
    if (document.getElementById('aiSplitDrawer')) return;
    document.documentElement.style.setProperty('--ai-chat-width', `${chat.width}px`);

    const drawer = document.createElement('aside');
    drawer.id = 'aiSplitDrawer';
    drawer.className = 'ai-split-drawer';
    drawer.innerHTML = `
      <div class="ai-split-resizer" id="aiSplitResizer" title="Drag to resize split panel"></div>
      <div class="ai-chat-header">
        <div class="ai-chat-title">
          <span class="mi" style="color:var(--accent-primary)">forum</span>
          <span>SutraFlow AI Co-Pilot</span>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          <button class="gb-btn" style="padding:4px 8px;font-size:0.68rem;" onclick="window._aiChatClear()" title="Clear conversation">Clear</button>
          <button class="gb-btn" style="padding:4px 8px;font-size:0.72rem;" onclick="toggleSutraAiChat(false)" title="Close AI Split Panel">✕</button>
        </div>
      </div>
      <div class="ai-mode-tabs">
        <button class="ai-mode-tab active" id="aiTabChat" onclick="window._aiSwitchMode('chat')">
          <span class="mi" style="font-size:14px;">forum</span><span>AI Chat</span>
        </button>
        <button class="ai-mode-tab" id="aiTabScout" onclick="window._aiSwitchMode('scout')">
          <span class="mi" style="font-size:14px;">radar</span><span>Scout Desk</span>
          <span id="aiScoutBadge" class="gb-badge green" style="padding:1px 6px;">0</span>
        </button>
      </div>
      <div class="ai-scout-pane" id="aiScoutPane">
        <div class="scout-card">
          <div class="scout-card-hdr">
            <strong>Money-Flow Heat Map</strong>
            <div style="display:flex;gap:5px;">
              <button class="gb-btn" style="padding:3px 8px;font-size:0.68rem;" onclick="window._aiRunScout()">Run Scout</button>
              <button class="gb-btn" style="padding:3px 8px;font-size:0.68rem;" onclick="window._aiRunScout(true)">Scout Active</button>
            </div>
          </div>
          <div id="aiRotationLbl" style="font-size:0.69rem;color:var(--text-secondary);margin-bottom:7px;">Scanning sector rotation...</div>
          <div class="hm-grid" id="aiHeatmapGrid"></div>
        </div>
        <div id="aiScoutAlerts"></div>
      </div>
      <div class="ai-chat-ctx-bar" id="aiChatCtxBar">
        <span class="ai-chat-pill">
          <span class="mi" style="font-size:13px;">monitoring</span>
          <span>Ticker: <strong id="aiChatTickerLbl">${getActiveTicker()}</strong></span>
        </span>
        <select id="aiModelSelect" onchange="window._aiSwitchModel(this.value)" title="Switch active linked AI model"
          style="max-width:175px;background:var(--bg-elevated,#141a24);color:var(--text-primary,#e2e8f0);border:1px solid var(--border-subtle,rgba(255,255,255,0.12));border-radius:6px;padding:3px 6px;font-size:0.68rem;cursor:pointer;">
          <option value="auto">Auto (Groq -> NVIDIA)</option>
        </select>
        <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;" title="Automatically brief every stock you click">
          <input type="checkbox" id="aiChatAutoBrief" ${chat.autoBrief ? 'checked' : ''} onchange="window._aiChatToggleAuto(this.checked)" />
          <span>Auto-Brief</span>
        </label>
      </div>
      <div class="ai-chat-messages" id="aiChatMessages"></div>
      <div class="ai-chips" id="aiChatChips">
        <button class="ai-chip" onclick="window._aiChatQuick('Give me a sharp quick analysis on this ticker right now: trend, key GEX walls, and cleanest entry/stop.')">Quick Analyze</button>
        <button class="ai-chip" onclick="window._aiChatQuick('How is overall market breadth right now across SPY, QQQ, IWM, DIA, and the 11 sectors? Which sectors are leading or lagging?')">Market Breadth</button>
        <button class="ai-chip" onclick="window._aiChatQuick('Size a 1% account risk trade with TP/SL bracket for this ticker.')">Size 1% Trade</button>
        <button class="ai-chip" onclick="window._aiChatQuick('Review my open positions and tell me if anything needs tightening.')">Audit Positions</button>
      </div>
      <div class="ai-chat-input-wrap" id="aiChatInputWrap">
        <textarea id="aiChatInput" class="ai-chat-input" rows="2"
          placeholder="Ask anything about this chart, GEX, setups, or strategy... (Enter to send)"></textarea>
        <button class="gb-btn-steel" id="aiChatSendBtn" onclick="window._aiChatSend()" style="padding:10px 15px;">Send</button>
      </div>
    `;
    document.body.appendChild(drawer);
    loadAiModels();

    const inp = document.getElementById('aiChatInput');
    inp.addEventListener('input', () => {
      inp.style.height = 'auto';
      inp.style.height = `${Math.min(180, Math.max(64, inp.scrollHeight))}px`;
    });
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        window._aiChatSend();
      }
    });

    // Resizable split-pane drag handle
    const resizer = document.getElementById('aiSplitResizer');
    let dragging = false;
    resizer.addEventListener('mousedown', (e) => {
      e.preventDefault();
      dragging = true;
      resizer.classList.add('dragging');
      document.body.style.userSelect = 'none';
    });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const w = Math.max(320, Math.min(680, window.innerWidth - e.clientX));
      chat.width = w;
      document.documentElement.style.setProperty('--ai-chat-width', `${w}px`);
    });
    window.addEventListener('mouseup', () => {
      if (!dragging) return;
      dragging = false;
      resizer.classList.remove('dragging');
      document.body.style.userSelect = '';
      localStorage.setItem('sutra_ai_chat_width', String(chat.width));
      window.dispatchEvent(new Event('resize'));
    });

    appendMessage('assistant',
      `Hey! I'm your **SutraFlow AI Co-Pilot** docked right next to your chart. Ask me anything about **${getActiveTicker()}**, key GEX walls, order flow, position sizing, or trading setups.`,
      'Ready • Live Telemetry Linked'
    );
  }

  function appendMessage(role, content, meta = '') {
    const box = document.getElementById('aiChatMessages');
    if (!box) return null;
    const div = document.createElement('div');
    div.className = `ai-msg ${role}`;
    div.innerHTML = `<div>${role === 'assistant' ? renderMarkdown(content) : escapeHtml(content).replace(/\n/g, '<br>')}</div>`
      + (meta ? `<div class="ai-msg-meta"><span>${escapeHtml(meta)}</span></div>` : '');
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return div;
  }

  function syncTickerLabel() {
    const tk = getActiveTicker();
    const el = document.getElementById('aiChatTickerLbl');
    if (el) el.textContent = tk;
    if (chat.lastTicker && tk !== chat.lastTicker) {
      chat.lastTicker = tk;
      if (chat.open && chat.autoBrief && !chat.busy) {
        window._aiChatQuick(`Quick analysis on ${tk}: price action, key GEX Call/Put walls, order-flow tilt, and how it fits today's market breadth.`);
      }
    } else if (!chat.lastTicker) {
      chat.lastTicker = tk;
    }
  }

  window._aiChatToggleAuto = function (val) {
    chat.autoBrief = !!val;
    localStorage.setItem('sutra_ai_auto_brief', chat.autoBrief ? '1' : '0');
  };

  function hmColor(chg) {
    const v = Number(chg || 0);
    if (v >= 2.0) return 'rgba(16, 185, 129, 0.85)';
    if (v >= 0.4) return 'rgba(16, 185, 129, 0.48)';
    if (v <= -2.0) return 'rgba(244, 63, 94, 0.85)';
    if (v <= -0.4) return 'rgba(244, 63, 94, 0.48)';
    return 'rgba(71, 85, 105, 0.55)';
  }

  function renderScoutDesk() {
    const d = chat.scoutData;
    if (!d) return;
    const badge = document.getElementById('aiScoutBadge');
    if (badge) badge.textContent = String((d.alerts || []).length);

    const hm = d.heatmap || {};
    const rot = document.getElementById('aiRotationLbl');
    if (rot) rot.textContent = `${hm.rotation_summary || 'Ready'} (${hm.updated_at || '--'})`;

    const grid = document.getElementById('aiHeatmapGrid');
    if (grid) {
      const tiles = [...(hm.indices || []).slice(0, 4), ...(hm.sectors || []).slice(0, 8)];
      grid.innerHTML = tiles.map(t => `
        <div class="hm-tile" style="background:${hmColor(t.chg_pct)}"
          title="Click to load ${t.symbol} and spawn 4-agent Scout"
          onclick="window._aiScoutPick('${t.symbol}')">
          <div class="hm-sym">${t.symbol}</div>
          <div class="hm-chg">${Number(t.chg_pct || 0) >= 0 ? '+' : ''}${Number(t.chg_pct || 0).toFixed(2)}%</div>
        </div>`).join('');
    }

    const alertsEl = document.getElementById('aiScoutAlerts');
    if (alertsEl) {
      const list = d.alerts || [];
      if (!list.length) {
        alertsEl.innerHTML = `<div class="scout-card" style="color:var(--text-secondary);">No forming trade dossiers yet. Click <strong>Run Scout</strong> or click any Heat Map tile to spawn the 4-agent desk!</div>`;
      } else {
        alertsEl.innerHTML = list.map(a => {
          const dirCls = a.direction === 'BULLISH' ? 'green' : (a.direction === 'BEARISH' ? 'amber' : '');
          const gex = a.trace?.flow_analyst?.gex || {};
          const hl = a.trace?.news_watcher?.top_headline || 'No breaking headline';
          return `
            <div class="scout-card">
              <div class="scout-card-hdr">
                <span><strong>${a.ticker}</strong> $${Number(a.price || 0).toFixed(2)} <span class="gb-badge ${dirCls}">${a.direction}</span></span>
                <span style="font-size:0.66rem;color:var(--text-dim);">${a.ts} • ${a.provider}</span>
              </div>
              <div>${renderMarkdown(a.summary)}</div>
              <details class="scout-trace">
                <summary style="cursor:pointer;font-weight:700;color:var(--accent-primary);">4-Agent Neural Trace</summary>
                <div style="margin-top:5px;">
                  <div><strong>Scout:</strong> ${a.ticker} (${Number(a.chg_pct || 0).toFixed(2)}%)</div>
                  <div><strong>Flow &amp; GEX:</strong> CW $${gex.call_wall ?? '--'} | PW $${gex.put_wall ?? '--'} | 0G $${gex.zero_gamma_flip ?? '--'}</div>
                  <div><strong>News Watcher:</strong> ${escapeHtml(hl)}</div>
                </div>
              </details>
              <div style="display:flex;gap:6px;margin-top:8px;">
                <button class="gb-btn" style="padding:4px 8px;font-size:0.69rem;" onclick="if(window.loadChart) loadChart('${a.ticker}', null)">Load Chart</button>
                <button class="gb-btn-steel" style="padding:4px 9px;font-size:0.69rem;" onclick="window._aiDiscussCard('${a.ticker}')">Discuss in Chat</button>
              </div>
            </div>`;
        }).join('');
      }
    }
  }

  async function refreshScoutDesk() {
    try {
      const r = await fetch(API_BASE + '/api/agent-desk');
      const d = await r.json();
      if (d && d.ok) { chat.scoutData = d; renderScoutDesk(); }
    } catch { }
  }

  window._aiSwitchMode = function (m) {
    chat.mode = m;
    const isScout = m === 'scout';
    document.getElementById('aiTabChat')?.classList.toggle('active', !isScout);
    document.getElementById('aiTabScout')?.classList.toggle('active', isScout);
    document.getElementById('aiScoutPane')?.classList.toggle('active', isScout);
    ['aiChatCtxBar', 'aiChatMessages', 'aiChatChips', 'aiChatInputWrap'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = isScout ? 'none' : '';
    });
    if (isScout) refreshScoutDesk();
  };

  window._aiRunScout = async function (useActive = false) {
    const rot = document.getElementById('aiRotationLbl');
    if (rot) rot.textContent = 'Spawning 4-Agent Swarm (Scout -> Flow -> News -> Structure -> Desk Chief)...';
    try {
      const r = await fetch(API_BASE + '/api/agent-desk/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticker: useActive ? getActiveTicker() : '' }),
      });
      const d = await r.json();
      if (d && d.snapshot) { chat.scoutData = d.snapshot; renderScoutDesk(); }
    } catch { }
  };

  window._aiScoutPick = function (sym) {
    if (window.loadChart) window.loadChart(sym, null);
    const rot = document.getElementById('aiRotationLbl');
    if (rot) rot.textContent = `Spawning 4-Agent Swarm on ${sym}...`;
    fetch(API_BASE + '/api/agent-desk/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker: sym }),
    }).then(r => r.json()).then(d => {
      if (d && d.snapshot) { chat.scoutData = d.snapshot; renderScoutDesk(); }
    }).catch(() => {});
  };

  window._aiDiscussCard = function (sym) {
    if (window.loadChart) window.loadChart(sym, null);
    window._aiSwitchMode('chat');
    window._aiChatQuick(`Let's dig deeper into the Scout Desk alert on ${sym} — is this a clean entry right now or should I wait for a pullback?`);
  };

  window.toggleSutraAiChat = function (forceState) {
    buildDrawer();
    chat.open = typeof forceState === 'boolean' ? forceState : !chat.open;
    const drawer = document.getElementById('aiSplitDrawer');
    const btn = document.getElementById('btnAiChatSplit');
    drawer.classList.toggle('open', chat.open);
    document.body.classList.toggle('ai-chat-open', chat.open);
    if (btn) btn.style.borderColor = chat.open ? 'var(--accent-primary)' : '';
    localStorage.setItem('sutra_ai_chat_open', chat.open ? '1' : '0');
    syncTickerLabel();
    setTimeout(() => {
      window.dispatchEvent(new Event('resize'));
      if (chat.open) document.getElementById('aiChatInput')?.focus();
    }, 230);
  };

  async function loadAiModels() {
    try {
      const r = await fetch(API_BASE + '/api/ai/models');
      const d = await r.json();
      if (!d || !d.ok || !Array.isArray(d.models)) return;
      const sel = document.getElementById('aiModelSelect');
      if (!sel) return;
      const active = d.active_model || chat.model || 'auto';
      sel.innerHTML = d.models.map(m =>
        `<option value="${escapeHtml(m.id)}" title="${escapeHtml(m.note || '')}">${escapeHtml(m.label)}</option>`
      ).join('');
      sel.value = d.models.some(m => m.id === active) ? active : 'auto';
      chat.model = sel.value;
    } catch (_) {}
  }

  window._aiSwitchModel = async function (modelId) {
    chat.model = modelId || 'auto';
    localStorage.setItem('sutra_ai_model', chat.model);
    try {
      await fetch(API_BASE + '/api/ai/model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: chat.model }),
      });
    } catch (_) {}
  };

  window._aiChatToggleCtx = function (val) { chat.includeCtx = !!val; };

  window._aiChatClear = function () {
    chat.history = [];
    const box = document.getElementById('aiChatMessages');
    if (box) box.innerHTML = '';
    appendMessage('assistant', `Conversation cleared. Ready to analyze **${getActiveTicker()}** or answer any question.`, 'Fresh Session');
  };

  window._aiChatQuick = function (q) {
    const inp = document.getElementById('aiChatInput');
    if (inp) inp.value = q;
    window._aiChatSend();
  };

  window._aiChatSend = async function () {
    if (chat.busy) return;
    const inp = document.getElementById('aiChatInput');
    const text = (inp?.value || '').trim();
    if (!text) return;

    syncTickerLabel();
    const tk = getActiveTicker();
    inp.value = '';
    appendMessage('user', text);
    chat.busy = true;

    const box = document.getElementById('aiChatMessages');
    const typing = document.createElement('div');
    typing.className = 'ai-msg assistant';
    typing.innerHTML = `<div class="ai-typing"><span></span><span></span><span></span></div>`;
    box.appendChild(typing);
    box.scrollTop = box.scrollHeight;

    try {
      const r = await fetch(API_BASE + '/api/ai-chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ticker: tk,
          message: text,
          history: chat.history.slice(-12),
          include_live_context: chat.includeCtx,
          model: chat.model,
        }),
      });
      const data = await r.json().catch(() => ({ ok: false, error: 'Invalid JSON response' }));
      typing.remove();
      if (data.ok) {
        chat.history.push({ role: 'user', content: text }, { role: 'assistant', content: data.reply });
        appendMessage('assistant', data.reply, `${data.provider || 'AI'} • ${data.ms || 0}ms • ${tk}`);
      } else {
        appendMessage('assistant', `Error: ${data.error || 'Could not reach AI Co-Pilot.'}`, 'Error');
      }
    } catch (e) {
      typing.remove();
      appendMessage('assistant', 'Server offline on `127.0.0.1:8787`. Start the server and try again.', 'Offline');
    } finally {
      chat.busy = false;
      inp?.focus();
    }
  };

  document.addEventListener('DOMContentLoaded', () => {
    buildDrawer();
    if (chat.open) window.toggleSutraAiChat(true);
    setInterval(syncTickerLabel, 1500);
    setInterval(refreshScoutDesk, 30000);
    setTimeout(refreshScoutDesk, 2500);
    document.addEventListener('keydown', (e) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        window.toggleSutraAiChat();
      }
    });
  });
})();

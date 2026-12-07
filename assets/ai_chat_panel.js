/* ==========================================================================
   SutraFlow Right Split-Panel AI Co-Pilot Chat Controller
   Modular (<240 lines, Rule 3 compliant) • Live Ticker Sync • Multi-Turn Chat
   ========================================================================== */

(function () {
  const IS_HTTP = window.location.protocol.startsWith('http');
  const API_BASE = IS_HTTP ? '' : 'http://127.0.0.1:8787';

  const chat = {
    open: localStorage.getItem('sutra_ai_chat_open') === '1',
    width: Number(localStorage.getItem('sutra_ai_chat_width') || 410),
    includeCtx: true,
    autoBrief: localStorage.getItem('sutra_ai_auto_brief') === '1',
    lastTicker: '',
    busy: false,
    history: [],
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
      <div class="ai-chat-ctx-bar">
        <span class="ai-chat-pill">
          <span class="mi" style="font-size:13px;">monitoring</span>
          <span>Ticker: <strong id="aiChatTickerLbl">${getActiveTicker()}</strong></span>
        </span>
        <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;" title="Automatically brief every stock you click">
          <input type="checkbox" id="aiChatAutoBrief" ${chat.autoBrief ? 'checked' : ''} onchange="window._aiChatToggleAuto(this.checked)" />
          <span>Auto-Brief on Click</span>
        </label>
      </div>
      <div class="ai-chat-messages" id="aiChatMessages"></div>
      <div class="ai-chips">
        <button class="ai-chip" onclick="window._aiChatQuick('Give me a sharp quick analysis on this ticker right now: trend, key GEX walls, and cleanest entry/stop.')">Quick Analyze</button>
        <button class="ai-chip" onclick="window._aiChatQuick('How is overall market breadth right now across SPY, QQQ, IWM, DIA, and the 11 sectors? Which sectors are leading or lagging?')">Market Breadth</button>
        <button class="ai-chip" onclick="window._aiChatQuick('Size a 1% account risk trade with TP/SL bracket for this ticker.')">Size 1% Trade</button>
        <button class="ai-chip" onclick="window._aiChatQuick('Review my open positions and tell me if anything needs tightening.')">Audit Positions</button>
      </div>
      <div class="ai-chat-input-wrap">
        <textarea id="aiChatInput" class="ai-chat-input" rows="1"
          placeholder="Ask anything about this chart, GEX, setups, or strategy... (Enter to send)"></textarea>
        <button class="gb-btn-steel" id="aiChatSendBtn" onclick="window._aiChatSend()" style="padding:8px 13px;">Send</button>
      </div>
    `;
    document.body.appendChild(drawer);

    const inp = document.getElementById('aiChatInput');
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
    document.addEventListener('keydown', (e) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'a') {
        e.preventDefault();
        window.toggleSutraAiChat();
      }
    });
  });
})();

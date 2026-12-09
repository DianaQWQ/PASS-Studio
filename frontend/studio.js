/* =========================================================================
   PASS Studio v0.2.0 — Cage-Style Omics Desktop Toolbox Controller
   ========================================================================= */
(function () {
  const $ = (id) => document.getElementById(id);
  const T = window.PASSTheme;
  const ICONS = window.__TOOL_ICONS__ || {};
  const FULLBLEED_ICONS = new Set(['prosearch-pass', 'prm-pass']);

  const SVG_ICONS = {
    'svg:proms': {
      bg: 'icon-bg-proms',
      svg: `<svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <path d="M12 45h40" stroke="#ffffff" stroke-opacity=".35" stroke-width="2" stroke-linecap="round"/>
        <path d="M14 45c5 0 7-17 11-17s5 13 9 13 5-25 9-25 4 29 7 29" stroke="#ffffff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="25" cy="21" r="3" fill="#5eead4"/>
        <circle cx="43" cy="14" r="3.4" fill="#99f6e4"/>
        <circle cx="19" cy="31" r="2.2" fill="#ccfbf1" fill-opacity=".85"/>
      </svg>`,
    },
    'svg:parquet': {
      bg: 'icon-bg-parquet',
      svg: `<svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <rect x="11" y="15" width="16" height="34" rx="4" fill="#ffffff" fill-opacity=".18" stroke="#c7d2fe" stroke-width="1.8"/>
        <line x1="16" y1="22" x2="22" y2="22" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round"/>
        <line x1="16" y1="30" x2="22" y2="30" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round"/>
        <line x1="16" y1="38" x2="22" y2="38" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round"/>
        <path d="M29.5 32h7m0 0-2.8-3m2.8 3-2.8 3" stroke="#a5f3fc" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
        <rect x="39" y="15" width="14" height="34" rx="4" fill="#10b981" stroke="#a7f3d0" stroke-width="1.6"/>
        <path d="M39 24h14M39 33h14M39 42h14M46 15v34" stroke="#ecfdf5" stroke-opacity=".85" stroke-width="1.5"/>
      </svg>`,
    },
    'svg:custom': {
      bg: 'icon-bg-custom',
      svg: `<svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <path d="M32 14l16 9v18l-16 9-16-9V23l16-9z" stroke="#e2e8f0" stroke-width="2.4" stroke-linejoin="round" fill="#ffffff" fill-opacity=".1"/>
        <path d="M32 32l16-9M32 32v18M32 32L16 23" stroke="#94a3b8" stroke-width="2" stroke-linecap="round"/>
        <circle cx="32" cy="32" r="4" fill="#38bdf8"/>
      </svg>`,
    },
  };

  const state = {
    version: '0.2.0',
    home: '',
    appearance: T.defaultAppearance(),
    engines: [],
    tools: [],
    auth: { authenticated: false, source: 'none', login: '', hasPat: false, detail: '' },
    activeView: 'toolbox', // 'toolbox' | 'updates'
    activeFilter: 'all',   // 'all' | 'pass' | 'external' | 'running'
    searchQuery: '',
    modalToolId: null,
    checkingUpdates: false,
    pollTimer: null,
    saveTimer: null,
  };

  const mediaDark = window.matchMedia('(prefers-color-scheme: dark)');

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function formatBytes(n) {
    if (!n || n <= 0) return '';
    if (n >= 1024 * 1024 * 1024) return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
    if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
    return `${Math.round(n / 1024)} KB`;
  }

  function normVer(v) {
    return String(v || '').trim().replace(/^v/i, '').toLowerCase();
  }

  function latestReleaseOf(tool) {
    if (!tool || !tool.remote || !tool.remote.ok || !Array.isArray(tool.remote.releases)) return null;
    return tool.remote.releases[0] || null;
  }

  function parseVerTuple(v) {
    const clean = normVer(v);
    const m = clean.match(/\d+(?:\.\d+)*/);
    if (!m) return null;
    return m[0].split('.').map((n) => parseInt(n, 10) || 0);
  }

  function compareVersions(a, b) {
    const ta = parseVerTuple(a);
    const tb = parseVerTuple(b);
    if (!ta || !tb) return null;
    const len = Math.max(ta.length, tb.length);
    for (let i = 0; i < len; i++) {
      const da = ta[i] ?? 0;
      const db = tb[i] ?? 0;
      if (da !== db) return da > db ? 1 : -1;
    }
    return 0;
  }

  function hasUpdateAvailable(tool) {
    const rel = latestReleaseOf(tool);
    if (!rel || !rel.asset) return false;
    const latest = normVer(rel.tag);
    if (!latest) return false;
    if (!tool.activeVersion || ['未安装', '未检测到', '源码开发态', '本地版'].includes(tool.activeVersion)) {
      return false;
    }
    const cmp = compareVersions(latest, tool.activeVersion);
    if (cmp !== null) return cmp > 0;
    return latest !== normVer(tool.activeVersion);
  }

  function toolById(id) {
    return state.tools.find((t) => t.id === id) || null;
  }

  function iconFrameProps(iconKey) {
    if (SVG_ICONS[iconKey]) {
      return { cls: `has-svg ${SVG_ICONS[iconKey].bg}`, html: SVG_ICONS[iconKey].svg };
    }
    if (ICONS[iconKey]) {
      const cls = FULLBLEED_ICONS.has(iconKey) ? 'is-fullbleed' : '';
      return { cls, html: `<img src="${ICONS[iconKey]}" alt="" draggable="false">` };
    }
    return { cls: `has-svg ${SVG_ICONS['svg:custom'].bg}`, html: SVG_ICONS['svg:custom'].svg };
  }

  function renderIconFrame(iconKey, extraClass = '') {
    const { cls, html } = iconFrameProps(iconKey);
    return `<div class="tool-icon-frame ${cls} ${extraClass}">${html}</div>`;
  }

  // --- PyWebView Bridge ---
  async function api(method, ...args) {
    const bridge = window.pywebview && window.pywebview.api;
    if (!bridge || typeof bridge[method] !== 'function') {
      throw new Error(`后端接口 ${method} 尚未就绪`);
    }
    const res = await bridge[method](...args);
    if (res && typeof res === 'object' && res.error) {
      throw new Error(res.error);
    }
    return res || {};
  }

  function notify(msg, isInfo = false) {
    const bar = $('notification');
    if (!msg) {
      bar.hidden = true;
      return;
    }
    $('notification-text').textContent = msg;
    bar.classList.toggle('info', Boolean(isInfo));
    bar.hidden = false;
  }

  function setFeedback(text) {
    $('sb-feedback').textContent = text;
  }

  function setBusy(busy) {
    $('global-progress').hidden = !busy;
  }

  function applyStatePayload(res) {
    if (!res || typeof res !== 'object') return;
    if (Array.isArray(res.engines)) state.engines = res.engines;
    if (Array.isArray(res.tools)) state.tools = res.tools;
    if (res.auth) state.auth = res.auth;
    renderAll();
    ensurePolling();
  }

  // --- Appearance Engine (Cage 14-theme + Win11 DWM sync) ---
  function effectiveVariant() {
    if (state.appearance.mode === 'dark') return 'dark';
    if (state.appearance.mode === 'light') return 'light';
    return mediaDark.matches ? 'dark' : 'light';
  }

  function applyAppearance(persist = false) {
    const ap = state.appearance;
    const variant = effectiveVariant();
    const theme = variant === 'dark' ? ap.darkTheme : ap.lightTheme;
    const tokens = T.deriveTokens(theme, variant);
    const root = document.documentElement;
    root.dataset.theme = variant;
    root.dataset.preset = theme.preset || 'codex';
    root.dataset.reducedMotion = ap.reducedMotion ? 'true' : 'false';
    for (const [k, v] of Object.entries(tokens)) {
      root.style.setProperty(k, v);
    }
    root.style.setProperty('--ui-font-size', `${ap.uiFontSize}px`);
    root.style.setProperty('--code-font-size', `${ap.codeFontSize}px`);
    root.style.setProperty('--control-cursor', ap.pointerCursors ? 'pointer' : 'default');
    root.style.setProperty('--sidebar-width', `${ap.sidebarWidth}px`);
    $('app').classList.toggle('sidebar-collapsed', Boolean(ap.sidebarCollapsed));

    // Sync quick theme toggle icon
    const qBtn = $('quick-theme-toggle');
    if (qBtn) {
      qBtn.title = variant === 'dark' ? '切换到浅色模式' : '切换到深色模式';
      qBtn.innerHTML = variant === 'dark'
        ? '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="3"/><path d="M8 1.8v1.6M8 12.6v1.6M1.8 8h1.6M12.6 8h1.6M3.6 3.6l1.1 1.1M11.3 11.3l1.1 1.1M12.4 3.6l-1.1 1.1M4.7 11.3l-1.1 1.1"/></svg>'
        : '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13.2 10.2A5.5 5.5 0 0 1 5.8 2.8a5.6 5.6 0 1 0 7.4 7.4z"/></svg>';
    }

    if (window.pywebview && window.pywebview.api) {
      window.pywebview.api.apply_appearance({
        variant,
        background: tokens['--paper'],
        foreground: tokens['--ink'],
        border: tokens['--line'],
      }).catch(() => {});
      if (persist) {
        clearTimeout(state.saveTimer);
        state.saveTimer = setTimeout(() => {
          window.pywebview.api.save_appearance(state.appearance).catch(() => {});
        }, 120);
      }
    }
    syncAppearanceControls();
  }

  function populatePresetSelects() {
    for (const side of ['light', 'dark']) {
      const sel = $(`preset-${side}`);
      sel.innerHTML = '';
      for (const group of T.GROUPS) {
        const items = T.PRESETS.filter((p) => p.group === group && p[side]);
        if (!items.length) continue;
        const og = document.createElement('optgroup');
        og.label = group;
        for (const p of items) {
          const opt = document.createElement('option');
          opt.value = p.id;
          opt.textContent = p.name;
          og.appendChild(opt);
        }
        sel.appendChild(og);
      }
    }
  }

  function syncAppearanceControls() {
    const ap = state.appearance;
    const variant = effectiveVariant();
    document.querySelectorAll('#mode-switch button').forEach((btn) => {
      btn.setAttribute('aria-pressed', btn.dataset.mode === ap.mode ? 'true' : 'false');
    });
    $('card-light').classList.toggle('current', variant === 'light');
    $('card-dark').classList.toggle('current', variant === 'dark');
    $('badge-light-active').hidden = variant !== 'light';
    $('badge-dark-active').hidden = variant !== 'dark';

    for (const side of ['light', 'dark']) {
      const th = side === 'dark' ? ap.darkTheme : ap.lightTheme;
      const sel = $(`preset-${side}`);
      if (sel && sel.options.length) sel.value = th.preset;
      const pDef = T.PRESET_MAP[th.preset];
      $(`desc-${side}`).textContent = pDef ? pDef.description : '';
      $(`accent-${side}`).value = th.accent;
      $(`contrast-${side}`).value = String(th.contrast);
      T.renderMiniature($(`mini-${side}`), th, side);
    }
    $('ui-font-val').textContent = `${ap.uiFontSize}px`;
    $('code-font-val').textContent = `${ap.codeFontSize}px`;
    $('pointer-cursors').checked = Boolean(ap.pointerCursors);
    $('reduced-motion').checked = Boolean(ap.reducedMotion);
  }

  // --- Navigation & Filtering ---
  function switchToToolbox(filter = state.activeFilter) {
    state.activeView = 'toolbox';
    state.activeFilter = filter;
    $('view-toolbox').hidden = false;
    $('view-updates').hidden = true;
    renderHeaderAndNav();
    renderToolbox();
  }

  function switchToUpdates() {
    state.activeView = 'updates';
    $('view-toolbox').hidden = true;
    $('view-updates').hidden = false;
    renderHeaderAndNav();
    renderUpdates();
  }

  function renderHeaderAndNav() {
    const runningCount = state.tools.filter((t) => t.process && t.process.running).length;
    const passCount = state.tools.filter((t) => t.group === 'pass').length;
    const extCount = state.tools.filter((t) => t.group === 'external' || t.group === 'custom').length;
    const readyEngines = state.engines.filter((e) => e.ready).length;
    const totalEngines = state.engines.length || 5;
    const updateCount = state.tools.filter(hasUpdateAvailable).length;

    $('badge-all').textContent = String(state.tools.length);
    $('badge-pass').textContent = String(passCount);
    $('badge-external').textContent = String(extCount);
    const runBadge = $('badge-running');
    runBadge.textContent = String(runningCount);
    runBadge.classList.toggle('success', runningCount > 0);

    const updBadge = $('badge-updates');
    if (updateCount > 0) {
      updBadge.textContent = `${updateCount} 个新版`;
      updBadge.className = 'sidebar-badge accent';
    } else {
      updBadge.textContent = state.auth.authenticated ? 'GitHub' : '未登录';
      updBadge.className = 'sidebar-badge';
    }

    $('badge-engines').textContent = `${readyEngines}/${totalEngines}`;
    $('badge-engines').className = readyEngines === totalEngines ? 'sidebar-badge success' : 'sidebar-badge';

    // Sidebar active state
    document.querySelectorAll('.sidebar-link[data-filter]').forEach((btn) => {
      btn.classList.toggle('selected', state.activeView === 'toolbox' && btn.dataset.filter === state.activeFilter);
    });
    $('nav-updates').classList.toggle('selected', state.activeView === 'updates');

    // Sidebar bottom engine status
    const allOk = totalEngines > 0 && readyEngines === totalEngines;
    $('sidebar-engine-dot').className = `status-dot ${allOk ? 'open' : 'checking'}`;
    $('sidebar-engine-text').textContent = `引擎 ${readyEngines}/${totalEngines} · ${allOk ? '全部就绪' : '部分待配置'}`;

    // Header breadcrumb
    const filterTitles = {
      all: '组学工具箱',
      pass: 'PASS 自研套件',
      external: '外部组学软件',
      running: '运行中窗口',
    };
    if (state.activeView === 'updates') {
      $('header-title').textContent = '更新与版本中心';
      $('header-detail').textContent = updateCount > 0 ? `${updateCount} 个可更新` : '4 个托管仓库';
    } else {
      $('header-title').textContent = filterTitles[state.activeFilter] || '组学工具箱';
      $('header-detail').textContent = runningCount > 0
        ? `${state.tools.length} 个工具 · ${runningCount} 个窗口运行中`
        : `${state.tools.length} 个工具 · 引擎 ${readyEngines}/${totalEngines}`;
    }

    // Bottom status bar
    $('sb-running-dot').className = `status-dot ${runningCount > 0 ? 'running' : ''}`;
    $('sb-running-text').textContent = `${runningCount} 个窗口运行中`;
    $('sb-engine-dot').className = `status-dot ${allOk ? 'open' : 'checking'}`;
    $('sb-engine-text').textContent = `引擎 ${readyEngines}/${totalEngines}`;
    $('sb-auth-dot').className = `status-dot ${state.auth.authenticated ? 'open' : ''}`;
    $('sb-auth-text').textContent = state.auth.authenticated
      ? `GitHub · ${state.auth.login || '已认证'}`
      : 'GitHub 未登录';
    $('sb-version').textContent = `v${state.version}`;
  }

  // --- Toolbox Icon-Grid Renderer ---
  function sourceShortLabel(tool) {
    if (tool.kind === 'external' || tool.kind === 'custom') {
      return tool.activeVersion || (tool.ready ? '外部软件' : '未定位程序');
    }
    const prefix = tool.source === 'managed' ? '托管' : tool.source === 'dev' ? '源码' : '本机';
    if (tool.source === 'dev') return tool.ready ? '源码开发态' : '源码未就绪';
    return `${prefix} · ${tool.activeVersion || '待安装'}`;
  }

  function renderToolTile(tool) {
    const running = Boolean(tool.process && tool.process.running);
    const upd = hasUpdateAvailable(tool);
    let pillHtml = '';
    if (running) {
      pillHtml = `<span class="tile-pill running"><span class="status-dot running"></span>运行中</span>`;
    } else if (upd) {
      pillHtml = `<span class="tile-pill update">有更新</span>`;
    } else if (!tool.ready) {
      pillHtml = `<span class="tile-pill missing">待配置</span>`;
    }

    const cue = running ? '前置窗口 ↗' : '打开 ↗';
    const cls = ['tool-tile', running ? 'is-running' : '', !tool.ready ? 'is-missing' : ''].filter(Boolean).join(' ');

    return `
      <div class="${cls}" role="button" tabindex="0" data-launch="${esc(tool.id)}" data-tool-tile="${esc(tool.id)}" title="点击打开 ${esc(tool.name)} 独立窗口（右键可配置路径与版本）">
        <div class="tool-tile-top">
          ${renderIconFrame(tool.icon)}
          <div class="tool-tile-controls">
            ${pillHtml}
            <button type="button" class="tile-manage-btn" data-manage="${esc(tool.id)}" title="管理 ${esc(tool.name)}（切换版本、路径、停止）" aria-label="管理 ${esc(tool.name)}">
              <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="2.2"/><path d="M13 8a5 5 0 0 0-.08-.88l1.33-1.04-1.25-2.16-1.57.63a5 5 0 0 0-1.5-.87L9.68 2h-2.5l-.25 1.68a5 5 0 0 0-1.5.87l-1.57-.63L2.6 6.08l1.33 1.04a5 5 0 0 0 0 1.76L2.6 9.92l1.25 2.16 1.57-.63a5 5 0 0 0 1.5.87L7.18 14h2.5l.25-1.68a5 5 0 0 0 1.5-.87l1.57.63 1.25-2.16-1.33-1.04c.05-.29.08-.58.08-.88z"/></svg>
            </button>
          </div>
        </div>
        <div class="tool-tile-body">
          <div class="tool-title-row">
            <h3 title="${esc(tool.name)}">${esc(tool.name)}</h3>
          </div>
          <div class="tool-cat-line"><span>${esc(tool.category || '工具')}</span></div>
          <p class="tool-desc">${esc(tool.tagline || '')}</p>
        </div>
        <div class="tool-tile-foot">
          <span class="tool-ver-label" title="${esc(sourceShortLabel(tool))}">${esc(sourceShortLabel(tool))}</span>
          <span class="tool-launch-cue">${cue}</span>
        </div>
      </div>
    `;
  }

  function renderAddCustomTile() {
    return `
      <div class="tool-tile tool-tile-add" role="button" tabindex="0" id="tile-add-custom" title="添加本机其他组学软件或脚本">
        <div class="tool-tile-add-icon">
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="10" y1="4.5" x2="10" y2="15.5"/><line x1="4.5" y1="10" x2="15.5" y2="10"/></svg>
        </div>
        <strong>添加自定义工具</strong>
        <small>收入任意 .exe / .lnk / 脚本<br>统一图标启动</small>
      </div>
    `;
  }

  function matchesSearch(tool, q) {
    if (!q) return true;
    const hay = `${tool.name} ${tool.category} ${tool.tagline} ${tool.id} ${tool.activeVersion}`.toLowerCase();
    return hay.includes(q);
  }

  function renderToolbox() {
    const q = state.searchQuery.trim().toLowerCase();
    const filter = state.activeFilter;

    const headings = {
      all: ['组学工具箱', '点击工具图标直接打开独立桌面窗口 · 右键或点右上角 ⚙ 可管理版本与本地路径'],
      pass: ['PASS 自研套件', '你的自研蛋白质组学桌面工具 · 支持 GitHub 托管更新、本机目录与源码开发态自由切换'],
      external: ['外部组学软件', '常用第三方桌面质谱与生信软件 · 集中启动，不再满桌面找快捷方式'],
      running: ['运行中窗口', '当前通过 PASS Studio 启动且正在运行的独立窗口 · 点击图标可直接前置窗口'],
    };
    const [hTitle, hSub] = headings[filter] || headings.all;
    $('toolbox-heading').textContent = hTitle;
    $('toolbox-subtitle').textContent = hSub;

    let visible = state.tools.filter((t) => matchesSearch(t, q));
    if (filter === 'pass') visible = visible.filter((t) => t.group === 'pass');
    else if (filter === 'external') visible = visible.filter((t) => t.group === 'external' || t.group === 'custom');
    else if (filter === 'running') visible = visible.filter((t) => t.process && t.process.running);

    const container = $('toolbox-sections');

    if (!visible.length) {
      if (filter === 'running' && !q) {
        container.innerHTML = `
          <div class="empty-box">
            <strong>目前还没有正在运行的工具窗口</strong>
            <p>切回「全部工具」并点击任意图标，即可启动该软件的独立窗口。</p>
            <button type="button" class="primary" id="empty-go-all" style="margin-top:6px">查看全部工具</button>
          </div>`;
        const btn = $('empty-go-all');
        if (btn) btn.addEventListener('click', () => switchToToolbox('all'));
      } else {
        container.innerHTML = `
          <div class="empty-box">
            <strong>没有匹配「${esc(state.searchQuery)}」的工具</strong>
            <p>可以尝试其他关键词，或点击右上角「+ 添加工具」加入新软件。</p>
          </div>`;
      }
    } else if (filter === 'all' && !q) {
      const passTools = visible.filter((t) => t.group === 'pass');
      const extTools = visible.filter((t) => t.group === 'external');
      const customTools = visible.filter((t) => t.group === 'custom');

      let html = `
        <div class="section-bar">
          <h2>PASS 自研套件 <span class="section-count">${passTools.length}</span></h2>
          <span>点击即开独立窗口 · 支持版本回滚与源码态切换</span>
        </div>
        <div class="toolbox-grid">${passTools.map(renderToolTile).join('')}</div>

        <div class="section-bar">
          <h2>常用外部组学软件 <span class="section-count">${extTools.length}</span></h2>
          <span>自动探测本机安装位置 · 可随时点击右上角「+ 添加工具」扩充</span>
        </div>
        <div class="toolbox-grid">
          ${extTools.map(renderToolTile).join('')}
        </div>
      `;

      if (customTools.length) {
        html += `
          <div class="section-bar">
            <h2>自定义工具 <span class="section-count">${customTools.length}</span></h2>
            <span>你手动添加到工具箱的独立软件</span>
          </div>
          <div class="toolbox-grid">
            ${customTools.map(renderToolTile).join('')}
            ${renderAddCustomTile()}
          </div>
        `;
      }
      container.innerHTML = html;
    } else {
      const showAdd = filter === 'external' && !q;
      container.innerHTML = `
        <div class="toolbox-grid">
          ${visible.map(renderToolTile).join('')}
          ${showAdd ? renderAddCustomTile() : ''}
        </div>
      `;
    }

    // Bind tile clicks, keyboard activation, right-click contextmenu, and gear clicks
    container.querySelectorAll('[data-tool-tile]').forEach((tile) => {
      const tid = tile.dataset.toolTile;
      tile.addEventListener('click', (e) => {
        if (e.target.closest('[data-manage]')) return;
        launchTool(tid, false);
      });
      tile.addEventListener('keydown', (e) => {
        if (e.target.closest('[data-manage]')) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          launchTool(tid, false);
        }
      });
      tile.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        openToolModal(tid);
      });
    });

    container.querySelectorAll('[data-manage]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        openToolModal(btn.dataset.manage);
      });
    });

    const addTile = $('tile-add-custom');
    if (addTile) {
      addTile.addEventListener('click', openAddToolModal);
      addTile.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openAddToolModal();
        }
      });
    }

    // Shared Engines bottom strip
    const readyCount = state.engines.filter((e) => e.ready).length;
    $('toolbox-engine-count').textContent = `${readyCount}/${state.engines.length}`;
    $('toolbox-engines').innerHTML = state.engines.map((eng) => `
      <button type="button" class="engine-tile" data-open-engines="1" title="${esc(eng.path || eng.detail)}">
        <div class="engine-tile-head">
          <strong>${esc(eng.name)}</strong>
          <span class="status-dot ${eng.ready ? 'open' : 'checking'}"></span>
        </div>
        <small>${esc(eng.detail)}</small>
      </button>
    `).join('');
    $('toolbox-engines').querySelectorAll('[data-open-engines]').forEach((btn) => {
      btn.addEventListener('click', () => openSettings('engines'));
    });
  }

  // --- Launch & Stop Actions ---
  async function launchTool(toolId, forceNew = false) {
    const tool = toolById(toolId);
    if (!tool) return;
    notify('');
    setFeedback(`正在启动 ${tool.name}…`);
    try {
      const res = await api('launch_tool', toolId, Boolean(forceNew));
      applyStatePayload(res);
      const info = res.launched || {};
      if (info.alreadyRunning) {
        setFeedback(info.focused
          ? `已前置窗口：${tool.name}（PID ${info.pid}）`
          : `${tool.name} 已在运行中（PID ${info.pid}）`);
      } else {
        setFeedback(`已打开独立窗口：${tool.name}${info.label ? `（${info.label}）` : ''}`);
      }
      if (state.modalToolId === toolId) {
        renderToolModal(true);
      }
    } catch (err) {
      notify(err.message);
      setFeedback(`无法启动 ${tool.name}`);
      openToolModal(toolId);
    }
  }

  async function stopTool(toolId) {
    const tool = toolById(toolId);
    if (!tool) return;
    try {
      const res = await api('stop_tool', toolId);
      applyStatePayload(res);
      setFeedback(`已停止 ${tool.name} 窗口进程`);
      if (state.modalToolId === toolId) {
        renderToolModal(true);
      }
    } catch (err) {
      notify(err.message);
    }
  }

  // --- Tool Management Modal ---
  function openToolModal(toolId) {
    const tool = toolById(toolId);
    if (!tool) return;
    state.modalToolId = toolId;
    renderToolModal(true);
    $('tool-modal-scrim').hidden = false;
  }

  function closeToolModal() {
    state.modalToolId = null;
    $('tool-modal-scrim').hidden = true;
  }

  function renderToolModal(forceFull = false) {
    const tool = toolById(state.modalToolId);
    if (!tool) {
      closeToolModal();
      return;
    }

    // If user is currently editing an input inside modal during background polling, only refresh live logs & status bar
    const activeEl = document.activeElement;
    const editingInModal = !forceFull && activeEl && $('tool-modal-scrim').contains(activeEl) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(activeEl.tagName);
    if (editingInModal) {
      const logEl = $('tm-log-pre');
      if (logEl && tool.process && tool.process.logs) {
        logEl.textContent = tool.process.logs.join('\n');
        logEl.scrollTop = logEl.scrollHeight;
      }
      return;
    }

    const iconProps = iconFrameProps(tool.icon);
    const iconEl = $('tm-icon');
    iconEl.className = `tool-icon-frame tool-icon-sm ${iconProps.cls}`;
    iconEl.innerHTML = iconProps.html;
    $('tm-title').textContent = tool.name;
    $('tm-sub').textContent = `${tool.category || '工具'} · ${tool.tagline || ''}`;

    const running = Boolean(tool.process && tool.process.running);
    const isPass = tool.kind === 'pass';
    const isCustom = tool.kind === 'custom';
    const entryDir = isPass
      ? (tool.source === 'dev'
        ? (tool.config.devDir || '')
        : tool.source === 'managed'
          ? ((tool.managed.versions.find((v) => v.active) || {}).path || state.home)
          : (tool.local.entry || tool.config.localDir || ''))
      : (tool.config.exePath || '');

    let bodyHtml = `
      <div class="modal-section">
        <div class="modal-action-bar">
          <button type="button" class="primary" id="tm-launch">${running ? '前置已打开窗口' : '打开独立窗口'}</button>
          ${running ? '<button type="button" id="tm-launch-new">再开一个窗口</button>' : ''}
          ${running ? '<button type="button" class="danger-btn" id="tm-stop">停止进程</button>' : ''}
          ${entryDir ? '<button type="button" id="tm-open-dir">打开所在目录</button>' : ''}
        </div>
      </div>
    `;

    if (isPass) {
      const src = tool.source || 'local';
      const activeVersions = src === 'managed' ? (tool.managed.versions || []) : (tool.local.versions || []);
      const canSwitch = src === 'managed' || Boolean(tool.local.supportsSwitch);

      bodyHtml += `
        <div class="modal-section">
          <div class="modal-section-head">
            <h3>启动来源</h3>
            <span>当前：${esc(sourceShortLabel(tool))}</span>
          </div>
          <div class="appearance-mode" id="tm-source-switch" style="justify-self:start">
            <button type="button" data-src="managed" aria-pressed="${src === 'managed'}">GitHub 托管版</button>
            <button type="button" data-src="local" aria-pressed="${src === 'local'}">本机已有目录</button>
            <button type="button" data-src="dev" aria-pressed="${src === 'dev'}">本地开发源码</button>
          </div>
          <div class="path-field">
            <label><span>本机目录</span><input id="tm-local-dir" type="text" value="${esc(tool.config.localDir || '')}" placeholder="包含可执行文件或 releases/ 的目录"></label>
            <button type="button" id="tm-browse-local">浏览…</button>
          </div>
          <div class="path-field">
            <label><span>源码开发目录</span><input id="tm-dev-dir" type="text" value="${esc(tool.config.devDir || '')}" placeholder="包含 desktop.py 或 app/desktop.py 的源码目录"></label>
            <button type="button" id="tm-browse-dev">浏览…</button>
          </div>
          <div class="form-hint indented">${esc(tool.dev.detail || '开发源码目录用于本地调试运行。')}</div>
        </div>
      `;

      bodyHtml += `
        <div class="modal-section">
          <div class="modal-section-head">
            <h3>${src === 'managed' ? 'GitHub 托管版本' : '本机已检测到版本'}（${activeVersions.length}）</h3>
            ${tool.repo ? `<button type="button" class="quiet-button" id="tm-go-updates">前往更新中心检查新版 →</button>` : ''}
          </div>
          ${activeVersions.length
            ? `<div class="version-list">
                ${activeVersions.map((v) => `
                  <div class="version-row ${v.active ? 'active' : ''}">
                    <div class="version-row-copy">
                      <strong>${esc(v.version)} ${v.active ? '· 当前激活' : ''}</strong>
                      <small title="${esc(v.entry || v.path)}">${esc(v.entry || v.path)}</small>
                    </div>
                    ${(!v.active && canSwitch)
                      ? `<button type="button" data-switch-ver="${esc(v.version)}" data-switch-scope="${esc(src)}">切换到此版本</button>`
                      : (v.active ? '<span class="sidebar-badge accent">使用中</span>' : '')}
                  </div>
                `).join('')}
              </div>`
            : `<div class="form-hint">${src === 'managed' ? '尚未通过更新中心下载托管版本，可切换到「本机已有目录」或前往「更新与版本中心」下载。' : '未在该目录检测到可执行版本，请点击上方「浏览…」指定路径。'}</div>`
          }
        </div>
      `;
    } else if (isCustom) {
      bodyHtml += `
        <div class="modal-section">
          <div class="modal-section-head"><h3>自定义工具配置</h3></div>
          <label class="form-row"><span>工具名称</span><input id="tm-cus-name" type="text" value="${esc(tool.name)}"></label>
          <label class="form-row"><span>分类标签</span><input id="tm-cus-cat" type="text" value="${esc(tool.category || '自定义')}"></label>
          <label class="form-row"><span>用途简介</span><input id="tm-cus-tag" type="text" value="${esc(tool.tagline || '')}"></label>
          <div class="path-field">
            <label><span>启动程序</span><input id="tm-exe-path" type="text" value="${esc(tool.config.exePath || '')}"></label>
            <button type="button" id="tm-browse-exe">浏览…</button>
          </div>
        </div>
      `;
    } else {
      bodyHtml += `
        <div class="modal-section">
          <div class="modal-section-head">
            <h3>启动程序路径</h3>
            <span>${tool.ready ? '已就绪' : '未定位'}</span>
          </div>
          <div class="path-field">
            <label><span>可执行文件</span><input id="tm-exe-path" type="text" value="${esc(tool.config.exePath || '')}" placeholder="选择 .exe / .lnk / .bat 文件"></label>
            <button type="button" id="tm-browse-exe">浏览…</button>
          </div>
        </div>
      `;
    }

    if (tool.process) {
      const p = tool.process;
      const logText = (p.logs || []).join('\n') || '（暂无标准输出）';
      bodyHtml += `
        <div class="modal-section">
          <div class="modal-section-head">
            <h3>窗口进程状态</h3>
            <span>${p.running ? `运行中 · PID ${p.pid}` : `已退出（退出码 ${p.exitCode ?? '-'}）`}</span>
          </div>
          <dl class="properties">
            <div><dt>启动方式</dt><dd>${esc(p.label || '-')}</dd></div>
            <div><dt>工作目录</dt><dd class="mono-val">${esc(p.cwd || '-')}</dd></div>
          </dl>
          <pre class="job-log" id="tm-log-pre">${esc(logText)}</pre>
        </div>
      `;
    }

    $('tm-body').innerHTML = bodyHtml;

    // Footer buttons
    $('tm-footer').innerHTML = `
      ${isCustom ? '<button type="button" class="danger-btn" id="tm-remove-custom">从工具箱移除</button>' : '<span></span>'}
      <div class="modal-footer-right">
        <button type="button" id="tm-save-paths">保存配置</button>
        <button type="button" class="primary" id="tm-done">完成</button>
      </div>
    `;

    // Bind modal interactions
    $('tm-launch').addEventListener('click', () => launchTool(tool.id, false));
    if ($('tm-launch-new')) $('tm-launch-new').addEventListener('click', () => launchTool(tool.id, true));
    if ($('tm-stop')) $('tm-stop').addEventListener('click', () => stopTool(tool.id));
    if ($('tm-open-dir')) {
      $('tm-open-dir').addEventListener('click', () => api('open_folder', entryDir).catch((e) => notify(e.message)));
    }
    if ($('tm-go-updates')) {
      $('tm-go-updates').addEventListener('click', () => {
        closeToolModal();
        switchToUpdates();
      });
    }

    if (isPass) {
      $('tm-source-switch').querySelectorAll('button').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            const res = await api('set_tool_config', tool.id, { source: btn.dataset.src });
            applyStatePayload(res);
            renderToolModal(true);
            setFeedback(`已切换 ${tool.name} 启动来源`);
          } catch (err) {
            notify(err.message);
          }
        });
      });

      $('tm-browse-local').addEventListener('click', async () => {
        const res = await api('browse_studio_path', 'folder', $('tm-local-dir').value);
        if (res.value) {
          $('tm-local-dir').value = res.value;
          const updated = await api('set_tool_config', tool.id, { localDir: res.value });
          applyStatePayload(updated);
          renderToolModal(true);
        }
      });
      $('tm-browse-dev').addEventListener('click', async () => {
        const res = await api('browse_studio_path', 'folder', $('tm-dev-dir').value);
        if (res.value) {
          $('tm-dev-dir').value = res.value;
          const updated = await api('set_tool_config', tool.id, { devDir: res.value });
          applyStatePayload(updated);
          renderToolModal(true);
        }
      });

      $('tm-body').querySelectorAll('[data-switch-ver]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            const res = await api('switch_tool_version', tool.id, btn.dataset.switchScope, btn.dataset.switchVer);
            applyStatePayload(res);
            renderToolModal(true);
            setFeedback(`已将 ${tool.name} 切换至版本 ${btn.dataset.switchVer}`);
          } catch (err) {
            notify(err.message);
          }
        });
      });
    } else {
      $('tm-browse-exe').addEventListener('click', async () => {
        const res = await api('browse_studio_path', 'file', $('tm-exe-path').value);
        if (res.value) {
          $('tm-exe-path').value = res.value;
        }
      });
    }

    $('tm-save-paths').addEventListener('click', async () => {
      try {
        let patch = {};
        if (isPass) {
          patch = { localDir: $('tm-local-dir').value, devDir: $('tm-dev-dir').value };
        } else if (isCustom) {
          patch = {
            name: $('tm-cus-name').value,
            category: $('tm-cus-cat').value,
            tagline: $('tm-cus-tag').value,
            exePath: $('tm-exe-path').value,
          };
        } else {
          patch = { exePath: $('tm-exe-path').value };
        }
        const res = await api('set_tool_config', tool.id, patch);
        applyStatePayload(res);
        renderToolModal(true);
        setFeedback(`已保存 ${tool.name} 配置`);
      } catch (err) {
        notify(err.message);
      }
    });

    if ($('tm-remove-custom')) {
      $('tm-remove-custom').addEventListener('click', async () => {
        try {
          const res = await api('remove_custom_tool', tool.id);
          closeToolModal();
          applyStatePayload(res);
          setFeedback(`已从工具箱移除 ${tool.name}`);
        } catch (err) {
          notify(err.message);
        }
      });
    }

    $('tm-done').addEventListener('click', closeToolModal);

    const logEl = $('tm-log-pre');
    if (logEl) logEl.scrollTop = logEl.scrollHeight;
  }

  // --- Add Custom Tool Modal ---
  function openAddToolModal() {
    $('add-name').value = '';
    $('add-category').value = '自定义';
    $('add-tagline').value = '';
    $('add-exe').value = '';
    $('add-error').hidden = true;
    $('add-tool-scrim').hidden = false;
    $('add-name').focus();
  }

  function closeAddToolModal() {
    $('add-tool-scrim').hidden = true;
  }

  async function submitCustomTool() {
    $('add-error').hidden = true;
    try {
      const res = await api('add_custom_tool', {
        name: $('add-name').value,
        category: $('add-category').value,
        tagline: $('add-tagline').value,
        exePath: $('add-exe').value,
      });
      closeAddToolModal();
      applyStatePayload(res);
      setFeedback('已将自定义工具添加到工具箱');
    } catch (err) {
      $('add-error').textContent = err.message;
      $('add-error').hidden = false;
    }
  }

  // --- Updates & Version Center ---
  async function checkUpdates(toolId = '') {
    if (state.checkingUpdates) return;
    state.checkingUpdates = true;
    setBusy(true);
    notify('');
    setFeedback(toolId ? '正在检查该工具 GitHub 更新…' : '正在检查全部 PASS 仓库 Release…');
    try {
      const res = await api('check_updates', toolId);
      applyStatePayload(res);
      const updCount = state.tools.filter(hasUpdateAvailable).length;
      setFeedback(updCount > 0 ? `检查完成：发现 ${updCount} 个可更新版本` : '检查完成：所有已安装工具均为最新或已同步状态');
    } catch (err) {
      notify(err.message);
    } finally {
      state.checkingUpdates = false;
      setBusy(false);
    }
  }

  async function installRelease(toolId, tag) {
    notify('');
    try {
      const res = await api('install_release', toolId, tag);
      applyStatePayload(res);
      setFeedback(`已开始下载并安装 ${tag}…`);
    } catch (err) {
      notify(err.message);
    }
  }

  function renderUpdates() {
    const repoTools = state.tools.filter((t) => Boolean(t.repo));
    const list = $('updates-list');

    list.innerHTML = repoTools.map((tool) => {
      const rem = tool.remote;
      const task = tool.installTask;
      const latest = latestReleaseOf(tool);
      const hasUpd = hasUpdateAvailable(tool);

      let statusText = '点击「检查更新」获取最新 GitHub Release';
      if (rem) {
        if (!rem.ok) {
          statusText = `检查失败：${rem.error || '网络或认证错误'}`;
        } else if (!latest) {
          statusText = '该仓库暂未发布 GitHub Release';
        } else {
          const assetText = latest.asset
            ? `${latest.asset.name} (${formatBytes(latest.asset.size)})${latest.shaAsset ? ' · 含 SHA-256 校验' : ''}`
            : '仅含源码包（无 Windows 成品附件）';
          statusText = `最新 Release：${latest.tag} · ${(latest.publishedAt || '').slice(0, 10)} · ${assetText}`;
        }
      }

      let taskHtml = '';
      if (task && ['downloading', 'verifying', 'installing'].includes(task.state)) {
        taskHtml = `
          <div>
            <div style="display:flex;justify-content:space-between;font-size:.8rem;margin-bottom:6px">
              <span>${esc(task.message)}</span>
              <span>${Math.round(task.percent || 0)}%</span>
            </div>
            <div class="update-progress-track"><div class="update-progress-fill" style="width:${Math.min(100, Math.max(4, task.percent || 0))}%"></div></div>
          </div>`;
      } else if (task && task.state === 'done') {
        taskHtml = `<div class="form-hint" style="color:var(--success);font-weight:540">✓ ${esc(task.message)}</div>`;
      } else if (task && task.state === 'error') {
        taskHtml = `<div class="start-error">${esc(task.error)}</div>`;
      }

      const canInstall = Boolean(latest && latest.asset) && !(task && ['downloading', 'verifying', 'installing'].includes(task.state));
      const managedCount = (tool.managed && tool.managed.versions) ? tool.managed.versions.length : 0;
      const localCount = (tool.local && tool.local.versions) ? tool.local.versions.length : 0;

      return `
        <article class="update-card">
          <div class="update-card-head">
            <div class="update-card-left">
              ${renderIconFrame(tool.icon, 'tool-icon-sm')}
              <div class="update-card-title">
                <div class="update-card-title-row">
                  <strong>${esc(tool.name)}</strong>
                  <span class="tool-cat-chip">${tool.private ? '私有仓库' : '公开仓库'}</span>
                  <span class="sidebar-badge ${hasUpd ? 'accent' : ''}">${esc(sourceShortLabel(tool))}</span>
                </div>
                <small>${esc(tool.repo)}</small>
              </div>
            </div>
            <div class="heading-actions">
              <button type="button" data-upd-check="${esc(tool.id)}">检查</button>
              ${canInstall ? `<button type="button" class="${hasUpd ? 'primary' : ''}" data-upd-install="${esc(tool.id)}" data-upd-tag="${esc(latest.tag)}">${hasUpd ? `更新至 ${esc(latest.tag)}` : `安装托管版 ${esc(latest.tag)}`}</button>` : ''}
              ${latest && latest.htmlUrl ? `<button type="button" data-open-url="${esc(latest.htmlUrl)}">Release 页面</button>` : ''}
              <button type="button" data-upd-manage="${esc(tool.id)}">管理 / 回滚 (${managedCount + localCount})</button>
            </div>
          </div>
          <div class="update-card-body">
            <div class="form-hint" style="${rem && !rem.ok ? 'color:var(--danger)' : ''}">${esc(statusText)}</div>
            ${taskHtml}
            ${latest && latest.body ? `<div class="release-notes">${esc(latest.body)}</div>` : ''}
          </div>
        </article>
      `;
    }).join('');

    list.querySelectorAll('[data-upd-check]').forEach((btn) => {
      btn.addEventListener('click', () => checkUpdates(btn.dataset.updCheck));
    });
    list.querySelectorAll('[data-upd-install]').forEach((btn) => {
      btn.addEventListener('click', () => installRelease(btn.dataset.updInstall, btn.dataset.updTag));
    });
    list.querySelectorAll('[data-open-url]').forEach((btn) => {
      btn.addEventListener('click', () => api('open_url', btn.dataset.openUrl).catch((e) => notify(e.message)));
    });
    list.querySelectorAll('[data-upd-manage]').forEach((btn) => {
      btn.addEventListener('click', () => openToolModal(btn.dataset.updManage));
    });
  }

  // --- Settings Overlay ---
  function openSettings(tab = 'engines') {
    $('settings').hidden = false;
    switchSettingsTab(tab);
    renderEnginesSettings();
    renderGitHubSettings();
    syncAppearanceControls();
  }

  function closeSettings() {
    $('settings').hidden = true;
  }

  function switchSettingsTab(tab) {
    document.querySelectorAll('.settings-sidebar nav button[data-stab]').forEach((b) => {
      b.classList.toggle('selected', b.dataset.stab === tab);
    });
    document.querySelectorAll('.settings-content [data-spanel]').forEach((p) => {
      p.hidden = p.dataset.spanel !== tab;
    });
    $('engines-rescan').hidden = tab !== 'engines';
  }

  function renderEnginesSettings() {
    const ready = state.engines.filter((e) => e.ready).length;
    const total = state.engines.length;
    const sum = $('engines-summary');
    sum.classList.toggle('open', total > 0 && ready === total);
    $('engines-summary-title').textContent = ready === total
      ? `全部 ${total} 项共享引擎与基础库已就绪`
      : `已就绪 ${ready}/${total} 项，请补全缺失路径`;
    $('engines-summary-text').textContent = '这些路径保存在 toolbox.json，每次通过 PASS Studio 启动任意工具窗口时会自动注入为环境变量。';

    $('engines-form').innerHTML = state.engines.map((eng) => `
      <div>
        <div class="path-field">
          <label>
            <span>${esc(eng.name)}</span>
            <input type="text" data-eng-input="${esc(eng.id)}" value="${esc(eng.path || '')}" placeholder="${esc(eng.placeholder || '')}">
          </label>
          <button type="button" data-eng-browse="${esc(eng.id)}" data-eng-kind="${esc(eng.kind)}">浏览…</button>
        </div>
        <div class="form-hint indented" style="margin-top:4px;color:${eng.ready ? 'var(--success)' : 'var(--warning)'}">
          ${eng.ready ? '✓ ' : '• '}${esc(eng.detail)}（变量 <code>${esc(eng.envVar || '')}</code>）
        </div>
      </div>
    `).join('');

    $('engines-form').querySelectorAll('[data-eng-input]').forEach((inp) => {
      inp.addEventListener('change', async () => {
        try {
          const res = await api('save_engine', inp.dataset.engInput, inp.value);
          applyStatePayload(res);
          renderEnginesSettings();
          setFeedback('共享引擎路径已保存');
        } catch (err) {
          notify(err.message);
        }
      });
    });
    $('engines-form').querySelectorAll('[data-eng-browse]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const id = btn.dataset.engBrowse;
        const inp = $('engines-form').querySelector(`[data-eng-input="${id}"]`);
        const res = await api('browse_studio_path', btn.dataset.engKind, inp.value);
        if (res.value) {
          inp.value = res.value;
          const updated = await api('save_engine', id, res.value);
          applyStatePayload(updated);
          renderEnginesSettings();
        }
      });
    });
  }

  function renderGitHubSettings() {
    const a = state.auth || {};
    const sum = $('gh-summary');
    sum.classList.toggle('open', Boolean(a.authenticated));
    if (a.authenticated) {
      $('gh-summary-title').textContent = `已认证：${a.login || 'GitHub 账号'}`;
      $('gh-summary-text').textContent = a.source === 'pat'
        ? '当前使用本地 DPAPI 加密保存的 Personal Access Token。'
        : '当前自动复用本机 GitHub CLI（gh auth）登录凭证，支持访问公开与私有仓库 Release。';
    } else {
      $('gh-summary-title').textContent = '尚未认证 GitHub';
      $('gh-summary-text').textContent = '公开仓库可直接检查更新；访问私有仓库（PrmWorkbench / ProMS-PASS / ParquetConverter）需登录 gh CLI 或填入 PAT。';
    }
  }

  // --- Polling when any process or install task is active ---
  function needsPolling() {
    return state.tools.some((t) =>
      (t.process && t.process.running) ||
      (t.installTask && ['downloading', 'verifying', 'installing'].includes(t.installTask.state))
    );
  }

  function ensurePolling() {
    if (needsPolling()) {
      if (!state.pollTimer) {
        state.pollTimer = setInterval(async () => {
          try {
            const res = await api('studio_state');
            applyStatePayload(res);
            if (state.modalToolId) renderToolModal(false);
          } catch (_) {}
        }, 850);
      }
    } else if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function renderAll() {
    renderHeaderAndNav();
    if (state.activeView === 'toolbox') renderToolbox();
    else renderUpdates();
    if (!$('settings').hidden) {
      renderEnginesSettings();
      renderGitHubSettings();
    }
  }

  // --- Resizable Cage Sidebar ---
  function initSidebarResize() {
    const handle = $('sidebar-resize');
    const shell = $('workbench-shell');
    let startX = 0;
    let startW = 248;

    handle.addEventListener('pointerdown', (e) => {
      startX = e.clientX;
      startW = state.appearance.sidebarWidth;
      handle.setPointerCapture(e.pointerId);
      shell.classList.add('sidebar-resizing');
    });
    handle.addEventListener('pointermove', (e) => {
      if (!shell.classList.contains('sidebar-resizing')) return;
      const next = Math.min(380, Math.max(210, Math.round(startW + (e.clientX - startX))));
      state.appearance.sidebarWidth = next;
      document.documentElement.style.setProperty('--sidebar-width', `${next}px`);
    });
    const finish = () => {
      if (!shell.classList.contains('sidebar-resizing')) return;
      shell.classList.remove('sidebar-resizing');
      applyAppearance(true);
    };
    handle.addEventListener('pointerup', finish);
    handle.addEventListener('pointercancel', finish);
  }

  // --- Wire Static Controls ---
  function bindEvents() {
    // Sidebar filters
    document.querySelectorAll('.sidebar-link[data-filter]').forEach((btn) => {
      btn.addEventListener('click', () => switchToToolbox(btn.dataset.filter));
    });
    $('brand-home').addEventListener('click', () => {
      state.searchQuery = '';
      $('tool-search').value = '';
      $('search-clear').hidden = true;
      $('search-kbd').hidden = false;
      switchToToolbox('all');
    });
    $('nav-updates').addEventListener('click', switchToUpdates);
    $('nav-engines').addEventListener('click', () => openSettings('engines'));
    $('nav-appearance').addEventListener('click', () => openSettings('appearance'));
    $('sidebar-engine-status').addEventListener('click', () => openSettings('engines'));
    $('open-settings-btn').addEventListener('click', () => openSettings('engines'));

    $('sidebar-collapse').addEventListener('click', () => {
      state.appearance.sidebarCollapsed = true;
      applyAppearance(true);
    });
    $('sidebar-expand').addEventListener('click', () => {
      state.appearance.sidebarCollapsed = false;
      applyAppearance(true);
    });

    $('quick-theme-toggle').addEventListener('click', () => {
      state.appearance.mode = effectiveVariant() === 'dark' ? 'light' : 'dark';
      applyAppearance(true);
    });

    // Header actions
    $('header-add-tool').addEventListener('click', openAddToolModal);
    $('header-check-updates').addEventListener('click', async () => {
      await checkUpdates('');
      switchToUpdates();
    });
    $('notification-close').addEventListener('click', () => notify(''));

    // Search box
    const searchInput = $('tool-search');
    searchInput.addEventListener('input', () => {
      state.searchQuery = searchInput.value;
      $('search-clear').hidden = !state.searchQuery;
      $('search-kbd').hidden = Boolean(state.searchQuery);
      renderToolbox();
    });
    $('search-clear').addEventListener('click', () => {
      searchInput.value = '';
      state.searchQuery = '';
      $('search-clear').hidden = true;
      $('search-kbd').hidden = false;
      renderToolbox();
      searchInput.focus();
    });

    // Updates view buttons
    $('updates-check-all').addEventListener('click', () => checkUpdates(''));
    $('updates-auth-btn').addEventListener('click', () => openSettings('github'));

    // Status bar buttons
    $('sb-running').addEventListener('click', () => switchToToolbox('running'));
    $('sb-engines').addEventListener('click', () => openSettings('engines'));
    $('sb-auth').addEventListener('click', () => openSettings('github'));

    // Tool Manage Modal close
    $('tm-close').addEventListener('click', closeToolModal);
    $('tool-modal-scrim').addEventListener('click', (e) => {
      if (e.target === $('tool-modal-scrim')) closeToolModal();
    });

    // Add Custom Tool Modal
    $('add-tool-close').addEventListener('click', closeAddToolModal);
    $('add-cancel').addEventListener('click', closeAddToolModal);
    $('add-tool-scrim').addEventListener('click', (e) => {
      if (e.target === $('add-tool-scrim')) closeAddToolModal();
    });
    $('add-exe-browse').addEventListener('click', async () => {
      const res = await api('browse_studio_path', 'file', $('add-exe').value);
      if (res.value) {
        $('add-exe').value = res.value;
        if (!$('add-name').value.trim()) {
          const fname = res.value.split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
          $('add-name').value = fname;
        }
      }
    });
    $('add-submit').addEventListener('click', submitCustomTool);

    // Settings Overlay
    $('settings-back').addEventListener('click', closeSettings);
    $('settings-done').addEventListener('click', closeSettings);
    document.querySelectorAll('.settings-sidebar nav button[data-stab]').forEach((btn) => {
      btn.addEventListener('click', () => switchSettingsTab(btn.dataset.stab));
    });
    $('engines-rescan').addEventListener('click', async () => {
      setBusy(true);
      try {
        const res = await api('rescan_engines');
        applyStatePayload(res);
        renderEnginesSettings();
        setFeedback('已完成本机引擎与外部软件重新扫描');
      } catch (err) {
        notify(err.message);
      } finally {
        setBusy(false);
      }
    });
    $('about-open-home').addEventListener('click', () => {
      if (state.home) api('open_folder', state.home).catch((e) => notify(e.message));
    });

    // GitHub PAT controls
    $('gh-pat-save').addEventListener('click', async () => {
      try {
        const auth = await api('save_github_pat', $('gh-pat-input').value);
        state.auth = auth;
        $('gh-pat-input').value = '';
        renderGitHubSettings();
        renderHeaderAndNav();
        setFeedback('GitHub 认证状态已更新');
      } catch (err) {
        notify(err.message);
      }
    });
    $('gh-pat-clear').addEventListener('click', async () => {
      try {
        const auth = await api('save_github_pat', '');
        state.auth = auth;
        renderGitHubSettings();
        renderHeaderAndNav();
        setFeedback('已清除保存的 PAT');
      } catch (err) {
        notify(err.message);
      }
    });
    $('gh-refresh').addEventListener('click', async () => {
      try {
        state.auth = await api('github_auth_status');
        renderGitHubSettings();
        renderHeaderAndNav();
      } catch (err) {
        notify(err.message);
      }
    });

    // Appearance controls
    document.querySelectorAll('#mode-switch button').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.appearance.mode = btn.dataset.mode;
        applyAppearance(true);
      });
    });
    for (const side of ['light', 'dark']) {
      const key = side + 'Theme';
      $(`preset-${side}`).addEventListener('change', (e) => {
        const presetId = e.target.value;
        const pDef = T.PRESET_MAP[presetId] && T.PRESET_MAP[presetId][side];
        if (!pDef) return;
        state.appearance[key] = { preset: presetId, ...structuredClone(pDef) };
        applyAppearance(true);
      });
      $(`accent-${side}`).addEventListener('input', (e) => {
        state.appearance[key].accent = e.target.value;
        if (state.appearance[key].colors) {
          delete state.appearance[key].colors.link;
          delete state.appearance[key].colors.focus;
        }
        applyAppearance(true);
      });
      $(`contrast-${side}`).addEventListener('input', (e) => {
        state.appearance[key].contrast = Number(e.target.value);
        applyAppearance(true);
      });
    }
    $('ui-font-minus').addEventListener('click', () => {
      state.appearance.uiFontSize = Math.max(12, state.appearance.uiFontSize - 1);
      applyAppearance(true);
    });
    $('ui-font-plus').addEventListener('click', () => {
      state.appearance.uiFontSize = Math.min(18, state.appearance.uiFontSize + 1);
      applyAppearance(true);
    });
    $('code-font-minus').addEventListener('click', () => {
      state.appearance.codeFontSize = Math.max(11, state.appearance.codeFontSize - 1);
      applyAppearance(true);
    });
    $('code-font-plus').addEventListener('click', () => {
      state.appearance.codeFontSize = Math.min(16, state.appearance.codeFontSize + 1);
      applyAppearance(true);
    });
    $('pointer-cursors').addEventListener('change', (e) => {
      state.appearance.pointerCursors = e.target.checked;
      applyAppearance(true);
    });
    $('reduced-motion').addEventListener('change', (e) => {
      state.appearance.reducedMotion = e.target.checked;
      applyAppearance(true);
    });

    mediaDark.addEventListener('change', () => {
      if (state.appearance.mode === 'system') applyAppearance(false);
    });

    // Global Keyboard Shortcuts
    window.addEventListener('keydown', (e) => {
      const inInput = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName || '');
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        state.appearance.sidebarCollapsed = !state.appearance.sidebarCollapsed;
        applyAppearance(true);
      } else if ((e.ctrlKey || e.metaKey) && e.key === ',') {
        e.preventDefault();
        if ($('settings').hidden) openSettings('engines');
        else closeSettings();
      } else if (e.key === '/' && !inInput && $('settings').hidden && $('tool-modal-scrim').hidden && $('add-tool-scrim').hidden) {
        e.preventDefault();
        if (state.activeView !== 'toolbox') switchToToolbox('all');
        $('tool-search').focus();
      } else if (e.key === 'Escape') {
        if (!$('add-tool-scrim').hidden) closeAddToolModal();
        else if (!$('tool-modal-scrim').hidden) closeToolModal();
        else if (!$('settings').hidden) closeSettings();
        else if (state.searchQuery) {
          $('tool-search').value = '';
          state.searchQuery = '';
          $('search-clear').hidden = true;
          $('search-kbd').hidden = false;
          renderToolbox();
        }
      }
    });

    initSidebarResize();
  }

  // --- Boot ---
  async function boot() {
    populatePresetSelects();
    bindEvents();
    try {
      const init = await api('studio_initialize');
      state.version = init.version || '0.2.0';
      state.home = init.home || '';
      state.appearance = T.normalizeAppearance(init.appearance || {});
      state.engines = init.engines || [];
      state.tools = init.tools || [];
      state.auth = init.auth || state.auth;

      $('about-version').textContent = `PASS Studio v${state.version}`;
      $('about-home').textContent = state.home;

      applyAppearance(false);
      renderAll();
      ensurePolling();
      setFeedback(`就绪 · 共载入 ${state.tools.length} 个组学工具，点击图标即开独立窗口`);
    } catch (err) {
      notify(`初始化失败：${err.message}`);
    }
  }

  if (window.pywebview && window.pywebview.api) {
    boot();
  } else {
    window.addEventListener('pywebviewready', boot, { once: true });
  }
})();

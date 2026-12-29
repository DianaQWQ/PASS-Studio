/* =========================================================================
   PASS Studio v0.3.0 — Cage-Style Omics Desktop Toolbox Controller
   ========================================================================= */
(function () {
  const $ = (id) => document.getElementById(id);
  const T = window.PASSTheme;
  const ICONS = window.__TOOL_ICONS__ || {};
  const FULLBLEED_ICONS = new Set(['prosearch-pass', 'prm-pass']);

  const SVG_ICONS = {
    'svg:diann': {
      bg: 'icon-bg-proms',
      svg: `<svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true"><path d="M10 48h44M16 48V35M24 48V19M32 48V29M40 48V11M48 48V38" stroke="#fff" stroke-width="3" stroke-linecap="round"/><circle cx="24" cy="19" r="3" fill="#99f6e4"/><circle cx="40" cy="11" r="3" fill="#99f6e4"/></svg>`,
    },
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
    'svg:spectronaut': {
      bg: 'icon-bg-spectronaut',
      svg: `<svg viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <path d="M12 46h40M32 16v30" stroke="#ffffff" stroke-opacity=".35" stroke-width="1.8" stroke-linecap="round"/>
        <path d="M14 40c6-1 11-5 14-14M50 40c-6-1-11-5-14-14" stroke="#a5f3fc" stroke-opacity=".55" stroke-width="1.8" stroke-dasharray="3 3" stroke-linecap="round"/>
        <circle cx="21" cy="24" r="3.2" fill="#38bdf8"/>
        <circle cx="17" cy="31" r="2.4" fill="#7dd3fc"/>
        <circle cx="25" cy="36" r="2.2" fill="#cbd5e1" fill-opacity=".85"/>
        <circle cx="32" cy="40" r="2.2" fill="#cbd5e1" fill-opacity=".85"/>
        <circle cx="38" cy="36" r="2.2" fill="#cbd5e1" fill-opacity=".85"/>
        <circle cx="43" cy="22" r="3.5" fill="#fb7185"/>
        <circle cx="48" cy="29" r="2.6" fill="#fda4af"/>
        <circle cx="45" cy="15" r="2.2" fill="#fecdd3"/>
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
    version: '0.7.4',
    home: '',
    suite: { root: '', configDir: '', pluginsDir: '', portable: false },
    appearance: T.defaultAppearance(),
    engines: [],
    runtime: { kind: 'none', ready: false, portableReady: false, detail: '', path: '' },
    runtimeTask: null,
    tools: [],
    auth: { authenticated: false, source: 'none', login: '', hasPat: false, detail: '' },
    selfUpdate: { currentVersion: '0.7.4', repo: 'DianaQWQ/PASS-Studio', frozen: false, remote: null, installTask: null },
    prefs: { autoCheckUpdates: true, lastUpdateCheck: '', hasCustomOrder: false, previewMode: false },
    activeView: 'toolbox', // 'toolbox' | 'updates'
    activeFilter: 'all',   // 'all' | 'pass' | 'external' | 'running'
    searchQuery: '',
    showMissingExternal: false,
    modalToolId: null,
    checkingUpdates: false,
    pollTimer: null,
    saveTimer: null,
    dragInfo: null,        // { id, group }
    lastDragEndAt: 0,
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

  function latestReleaseOf(obj) {
    const rem = obj && obj.remote;
    if (!rem || !rem.ok || !Array.isArray(rem.releases)) return null;
    return rem.releases[0] || null;
  }

  function versionStatus(latest, current) {
    if (!latest?.asset) return '';
    const cmp = compareVersions(latest.tag, current);
    if (cmp === 0) return '<span class="sidebar-badge success">已是最新版本</span>';
    if (cmp === -1) return '<span class="sidebar-badge">本地版本较新</span>';
    return '';
  }

  function canInstallRelease(release) {
    return Boolean(release?.asset && (release.shaAsset || release.asset.digest));
  }

  function pluginAction(tool, busy) {
    const latest = latestReleaseOf(tool);
    if (busy || !latest?.asset || ['downloading', 'verifying', 'installing'].includes(tool.installTask?.state)) return '';
    const status = versionStatus(latest, tool.activeVersion);
    if (status) return status;
    if (!canInstallRelease(latest)) return '';
    const label = tool.source !== 'managed' ? '安装并切换至托管版'
      : hasUpdateAvailable(tool) ? '更新至' : '安装';
    return `<button type="button" class="primary" data-upd-install="${esc(tool.id)}" data-upd-tag="${esc(latest.tag)}">${label} ${esc(latest.tag)}</button>`;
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

  function hasSelfUpdateAvailable() {
    const rel = latestReleaseOf(state.selfUpdate);
    if (!rel || !rel.asset) return false;
    const cmp = compareVersions(rel.tag, state.selfUpdate.currentVersion || state.version);
    return cmp !== null && cmp > 0;
  }

  function toolById(id) {
    return state.tools.find((t) => t.id === id) || null;
  }

  function iconFrameProps(toolOrKey) {
    if (toolOrKey && typeof toolOrKey === 'object') {
      if (toolOrKey.customIconDataUri) {
        return {
          cls: '',
          html: `<img src="${toolOrKey.customIconDataUri}" alt="" draggable="false">`,
        };
      }
      return iconFrameProps(toolOrKey.icon);
    }
    const iconKey = String(toolOrKey || '');
    if (SVG_ICONS[iconKey]) {
      return { cls: `has-svg ${SVG_ICONS[iconKey].bg}`, html: SVG_ICONS[iconKey].svg };
    }
    if (ICONS[iconKey]) {
      const cls = FULLBLEED_ICONS.has(iconKey) ? 'is-fullbleed' : '';
      return { cls, html: `<img src="${ICONS[iconKey]}" alt="" draggable="false">` };
    }
    return { cls: `has-svg ${SVG_ICONS['svg:custom'].bg}`, html: SVG_ICONS['svg:custom'].svg };
  }

  function renderIconFrame(toolOrKey, extraClass = '') {
    const { cls, html } = iconFrameProps(toolOrKey);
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
    if (res.suite) state.suite = res.suite;
    if (Array.isArray(res.engines)) state.engines = res.engines;
    if (res.runtime) state.runtime = res.runtime;
    state.batch = res.batch || state.batch;
    if ('runtimeRemote' in res) state.runtimeRemote = res.runtimeRemote;
    if ('runtimeTask' in res) state.runtimeTask = res.runtimeTask;
    if (Array.isArray(res.tools)) state.tools = res.tools;
    if (res.auth) state.auth = res.auth;
    if (res.selfUpdate) state.selfUpdate = res.selfUpdate;
    if (res.prefs) state.prefs = res.prefs;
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
    const visibleTools = state.tools.filter((t) => !t.hidden);
    const hiddenTools = state.tools.filter((t) => t.hidden);
    const runningCount = state.tools.filter((t) => t.process && t.process.running).length;
    const passCount = visibleTools.filter((t) => t.group === 'pass').length;
    const extCount = visibleTools.filter((t) => t.group === 'external' || t.group === 'custom').length;
    const readyEngines = state.engines.filter((e) => e.ready).length;
    const totalEngines = state.engines.length || 5;
    const updateCount = Number(runtimeUpdate()) + state.tools.filter(hasUpdateAvailable).length + (hasSelfUpdateAvailable() ? 1 : 0);

    $('badge-all').textContent = String(visibleTools.length);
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

    const hidBadge = $('badge-hidden');
    if (hiddenTools.length > 0) {
      hidBadge.hidden = false;
      hidBadge.textContent = `隐藏 ${hiddenTools.length}`;
    } else {
      hidBadge.hidden = true;
    }

    document.querySelectorAll('.sidebar-link[data-filter]').forEach((btn) => {
      btn.classList.toggle('selected', state.activeView === 'toolbox' && btn.dataset.filter === state.activeFilter);
    });
    const chat = state.activeView === 'assistant';
    $('nav-ai').classList.toggle('selected', chat);
    $('view-ai').hidden = !chat;
    $('ai-history').hidden = !chat;
    document.querySelector('.heading-actions').hidden = chat;
    $('nav-updates').classList.toggle('selected', state.activeView === 'updates');

    const allOk = totalEngines > 0 && readyEngines === totalEngines;
    $('sidebar-engine-dot').className = `status-dot ${allOk ? 'open' : 'checking'}`;
    $('sidebar-engine-text').textContent = `引擎 ${readyEngines}/${totalEngines} · ${allOk ? '全部就绪' : '部分待配置'}`;

    const filterTitles = {
      all: '组学工具箱',
      pass: 'PASS 自研套件',
      external: '外部组学软件',
      running: '运行中窗口',
    };
    if (chat) {
      $('header-title').textContent = 'AI 助手';
      $('header-detail').textContent = '本地推理 · 确认后执行';
    } else if (state.activeView === 'updates') {
      $('header-title').textContent = '更新与版本中心';
      $('header-detail').textContent = updateCount > 0 ? `${updateCount} 个可更新` : String(state.tools.filter(t => t.repo).length + 2) + ' 个组件';
    } else {
      $('header-title').textContent = filterTitles[state.activeFilter] || '组学工具箱';
      const hiddenNote = hiddenTools.length > 0 ? ` · 已隐藏 ${hiddenTools.length}` : '';
      $('header-detail').textContent = runningCount > 0
        ? `${visibleTools.length} 个工具 · ${runningCount} 个运行中${hiddenNote}`
        : `${visibleTools.length} 个工具 · 引擎 ${readyEngines}/${totalEngines}${hiddenNote}`;
    }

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

  function renderToolTile(tool, allowDrag = true) {
    const running = Boolean(tool.process && tool.process.running);
    const task = tool.installTask;
    const installing = Boolean(task && ['downloading', 'verifying', 'installing'].includes(task.state));
    const canQuickInstall = Boolean(!tool.ready && tool.kind === 'pass' && tool.repo);
    const upd = hasUpdateAvailable(tool);

    let pillHtml = '';
    if (installing) {
      const pct = Math.round(task.percent || 0);
      pillHtml = `<span class="tile-pill install">${task.state === 'verifying' ? '校验中' : task.state === 'installing' ? '解压中' : `${pct}%`}</span>`;
    } else if (running) {
      pillHtml = `<span class="tile-pill running"><span class="status-dot running"></span>运行中</span>`;
    } else if (upd) {
      pillHtml = `<span class="tile-pill update">有更新</span>`;
    } else if (canQuickInstall) {
      pillHtml = `<span class="tile-pill install">未安装</span>`;
    } else if (!tool.ready) {
      pillHtml = `<span class="tile-pill missing">待配置</span>`;
    }

    const cue = installing ? '安装中…' : running ? '前置窗口 ↗' : canQuickInstall ? '点击安装 ⬇' : '打开 ↗';
    const cls = ['tool-tile', running ? 'is-running' : '', (!tool.ready && !canQuickInstall && !installing) ? 'is-missing' : ''].filter(Boolean).join(' ');
    const progressHtml = installing
      ? `<div class="tile-progress-track"><div class="tile-progress-fill" style="width:${Math.min(100, Math.max(6, task.percent || 0))}%"></div></div>`
      : '';
    const tileTitle = canQuickInstall
      ? `点击下载并安装 ${tool.name} 到插件目录（右键或点 ⚙ 配置）`
      : `点击打开 ${tool.name} 独立窗口（拖拽可调整顺序 · 右键或点 ⚙ 管理）`;

    return `
      <div class="${cls}" role="button" tabindex="0" ${allowDrag ? 'draggable="true"' : ''} data-launch="${esc(tool.id)}" data-tool-tile="${esc(tool.id)}" data-group="${esc(tool.group)}" title="${esc(tileTitle)}">
        <div class="tool-tile-top">
          ${renderIconFrame(tool)}
          <div class="tool-tile-controls">
            ${pillHtml}
            <button type="button" class="tile-manage-btn" data-manage="${esc(tool.id)}" title="管理 ${esc(tool.name)}（版本、路径、图标、隐藏）" aria-label="管理 ${esc(tool.name)}">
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
          ${progressHtml}
        </div>
        <div class="tool-tile-foot">
          <span class="tool-ver-label" title="${esc(installing ? (task.message || '安装中') : sourceShortLabel(tool))}">${esc(installing ? (task.message || '安装中…') : sourceShortLabel(tool))}</span>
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
        <small>自动提取真实应用图标<br>支持 .exe / .lnk / 脚本</small>
      </div>
    `;
  }

  function matchesSearch(tool, q) {
    if (!q) return true;
    const hay = `${tool.name} ${tool.category} ${tool.tagline} ${tool.id} ${tool.activeVersion}`.toLowerCase();
    return hay.includes(q);
  }

  function bindTileDragAndDrop(container) {
    const tiles = [...container.querySelectorAll('[data-tool-tile][draggable="true"]')];
    tiles.forEach((tile) => {
      const tid = tile.dataset.toolTile;
      const grp = tile.dataset.group;

      tile.addEventListener('dragstart', (e) => {
        state.dragInfo = { id: tid, group: grp };
        tile.classList.add('is-dragging');
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', tid);
        }
      });

      tile.addEventListener('dragover', (e) => {
        if (!state.dragInfo || state.dragInfo.group !== grp || state.dragInfo.id === tid) return;
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
        tile.classList.add('is-drop-target');
      });

      tile.addEventListener('dragleave', () => {
        tile.classList.remove('is-drop-target');
      });

      tile.addEventListener('drop', async (e) => {
        tile.classList.remove('is-drop-target');
        if (!state.dragInfo || state.dragInfo.group !== grp || state.dragInfo.id === tid) return;
        e.preventDefault();
        const fromId = state.dragInfo.id;
        const rect = tile.getBoundingClientRect();
        const insertAfter = e.clientX > rect.left + rect.width / 2;
        const groupIds = state.tools.filter((t) => t.group === grp).map((t) => t.id);
        const withoutFrom = groupIds.filter((x) => x !== fromId);
        let idx = withoutFrom.indexOf(tid);
        if (idx === -1) return;
        if (insertAfter) idx += 1;
        withoutFrom.splice(idx, 0, fromId);
        state.dragInfo = null;
        state.lastDragEndAt = Date.now();
        try {
          const res = await api('reorder_tools', grp, withoutFrom);
          applyStatePayload(res);
          setFeedback('已保存新的卡片排列顺序');
        } catch (err) {
          notify(err.message);
        }
      });

      tile.addEventListener('dragend', () => {
        tile.classList.remove('is-dragging');
        container.querySelectorAll('.is-drop-target').forEach((el) => el.classList.remove('is-drop-target'));
        state.dragInfo = null;
        state.lastDragEndAt = Date.now();
      });
    });
  }

  function renderToolbox() {
    const q = state.searchQuery.trim().toLowerCase();
    const filter = state.activeFilter;
    const allowDrag = !q && filter !== 'running';

    const headings = {
      all: ['组学工具箱', '点击图标直接打开独立桌面窗口 · 拖拽卡片可排序 · 右键或点 ⚙ 可管理版本与隐藏'],
      pass: ['PASS 自研套件', '你的自研蛋白质组学桌面工具 · 支持 GitHub 托管更新、本机目录与源码开发态自由切换'],
      external: ['外部组学软件', '常用第三方桌面质谱与生信软件 · 集中启动，右键或点 ⚙ 可隐藏不需要的软件'],
      running: ['运行中窗口', '当前通过 PASS Studio 启动且正在运行的独立窗口 · 点击图标可直接前置窗口'],
    };
    const [hTitle, hSub] = headings[filter] || headings.all;
    $('toolbox-heading').textContent = hTitle;
    $('toolbox-subtitle').textContent = hSub;

    let visible = state.tools.filter((t) => (filter === 'running' ? true : !t.hidden) && matchesSearch(t, q));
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
            <strong>${q ? `没有匹配「${esc(state.searchQuery)}」的工具` : '当前分类暂无显示的工具'}</strong>
            <p>${q ? '可以尝试其他关键词，或点击右上角「+ 添加工具」加入新软件。' : '如果之前隐藏了工具，可在左侧「工具箱布局」中一键恢复。'}</p>
          </div>`;
      }
    } else if (filter === 'all' && !q) {
      const passTools = visible.filter((t) => t.group === 'pass');
      const extTools = visible.filter((t) => t.group === 'external');
      const customTools = visible.filter((t) => t.group === 'custom');

      let html = '';
      if (passTools.length) {
        html += `
          <div class="section-bar">
            <h2>PASS 自研套件 <span class="section-count">${passTools.length}</span></h2>
            <span>点击即开独立窗口 · 拖拽排序 · 托管版自动清理旧版本</span>
          </div>
          <div class="toolbox-grid">${passTools.map((t) => renderToolTile(t, true)).join('')}</div>
        `;
      }
      if (extTools.length) {
        const readyExt = extTools.filter((t) => t.ready);
        const missingExt = extTools.filter((t) => !t.ready);
        const shownExt = (missingExt.length && readyExt.length && !state.showMissingExternal) ? readyExt : extTools;
        const missingBtn = (missingExt.length && readyExt.length)
          ? `<button type="button" class="quiet-button" id="toggle-missing-ext">${state.showMissingExternal ? '收起未检测到的软件' : `显示未检测到 (${missingExt.length})`}</button>`
          : '';
        html += `
          <div class="section-bar">
            <h2>常用外部组学软件 <span class="section-count">${shownExt.length}</span></h2>
            <div class="section-bar-right">
              ${missingBtn}
              <span>自动探测本机安装位置 · 拖拽排序</span>
            </div>
          </div>
          <div class="toolbox-grid">${shownExt.map((t) => renderToolTile(t, true)).join('')}</div>
        `;
      }
      if (customTools.length) {
        html += `
          <div class="section-bar">
            <h2>自定义工具 <span class="section-count">${customTools.length}</span></h2>
            <span>自动提取应用真实图标 · 拖拽排序</span>
          </div>
          <div class="toolbox-grid">
            ${customTools.map((t) => renderToolTile(t, true)).join('')}
            ${renderAddCustomTile()}
          </div>
        `;
      }
      container.innerHTML = html;
    } else {
      const showAdd = filter === 'external' && !q;
      container.innerHTML = `
        <div class="toolbox-grid">
          ${visible.map((t) => renderToolTile(t, allowDrag)).join('')}
          ${showAdd ? renderAddCustomTile() : ''}
        </div>
      `;
    }

    container.querySelectorAll('[data-tool-tile]').forEach((tile) => {
      const tid = tile.dataset.toolTile;
      tile.addEventListener('click', (e) => {
        if (e.target.closest('[data-manage]')) return;
        if (Date.now() - state.lastDragEndAt < 250) return;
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

    if (allowDrag) {
      bindTileDragAndDrop(container);
    }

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

    const toggleMissBtn = $('toggle-missing-ext');
    if (toggleMissBtn) {
      toggleMissBtn.addEventListener('click', () => {
        state.showMissingExternal = !state.showMissingExternal;
        renderToolbox();
      });
    }

    const rt = state.runtime || {};
    const readyCount = state.engines.filter((e) => e.ready).length + (rt.ready ? 1 : 0);
    const totalStrip = state.engines.length + 1;
    $('toolbox-engine-count').textContent = `${readyCount}/${totalStrip}`;
    const rtTile = `
      <button type="button" class="engine-tile" data-open-engines="1" title="${esc(rt.path || rt.detail || '')}">
        <div class="engine-tile-head">
          <strong>Python 3.12</strong>
          <span class="status-dot ${rt.portableReady ? 'open' : rt.ready ? 'update' : 'checking'}"></span>
        </div>
        <small>${esc(rt.portableReady ? `便携 ${rt.version} 就绪` : rt.kind === 'system' ? '系统 3.12（可转便携）' : '点击一键部署便携版')}</small>
      </button>
    `;
    $('toolbox-engines').innerHTML = rtTile + state.engines.map((eng) => `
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

  // --- Launch, Click-to-Install & Stop Actions ---
  async function installLatestTool(toolId) {
    const tool = toolById(toolId);
    if (!tool) return;
    notify('');
    setBusy(true);
    setFeedback(`正在获取 ${tool.name} 最新版本并安装到插件目录…`);
    try {
      const res = await api('install_latest_tool', toolId);
      applyStatePayload(res);
      setFeedback(`已开始下载安装 ${tool.name}（自动校验 SHA-256）…`);
    } catch (err) {
      notify(err.message);
      setFeedback(`安装 ${tool.name} 失败`);
    } finally {
      setBusy(false);
    }
  }

  async function launchTool(toolId, forceNew = false) {
    const tool = toolById(toolId);
    if (!tool) return;
    const task = tool.installTask;
    if (task && ['downloading', 'verifying', 'installing'].includes(task.state)) {
      setFeedback(`${tool.name} 正在安装中（${Math.round(task.percent || 0)}%），请稍候…`);
      return;
    }
    if (!tool.ready && tool.kind === 'pass' && tool.repo && !forceNew) {
      return installLatestTool(toolId);
    }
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

    const iconProps = iconFrameProps(tool);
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
      const release = src === 'managed' && activeVersions.length && tool.remote?.ok
        ? tool.remote.releases?.find(r => r.tag === tool.managed.current) : null;
      const canReinstall = canInstallRelease(release) && !running && !state.checkingUpdates &&
        state.batch?.state !== 'running' && !['downloading', 'verifying', 'installing'].includes(tool.installTask?.state);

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
                    ${v.active && canReinstall ? `<button type="button" id="tm-reinstall" data-tag="${esc(release.tag)}">重新安装</button>` : ''}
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

    // Icon customization row
    bodyHtml += `
      <div class="modal-section">
        <div class="modal-section-head">
          <h3>卡片图标</h3>
          <span>${tool.customIconDataUri ? '已使用提取/自定义图标' : '使用内置默认图标'}</span>
        </div>
        <div class="icon-actions-row">
          <button type="button" id="tm-icon-extract">从程序重新提取图标</button>
          <button type="button" id="tm-icon-pick">选择图片 (.png / .ico)…</button>
          ${tool.customIconDataUri ? '<button type="button" class="quiet-button" id="tm-icon-reset">恢复默认图标</button>' : ''}
        </div>
      </div>
    `;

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

    $('tm-footer').innerHTML = `
      <div class="modal-footer-left">
        <button type="button" id="tm-toggle-hide">${tool.hidden ? '恢复显示' : '在工具箱中隐藏'}</button>
        ${isCustom ? '<button type="button" class="danger-btn" id="tm-remove-custom">移除</button>' : ''}
      </div>
      <div class="modal-footer-right">
        <button type="button" id="tm-save-paths">保存配置</button>
        <button type="button" class="primary" id="tm-done">完成</button>
      </div>
    `;

    $('tm-launch').addEventListener('click', () => launchTool(tool.id, false));
    if ($('tm-launch-new')) $('tm-launch-new').addEventListener('click', () => launchTool(tool.id, true));
    if ($('tm-stop')) $('tm-stop').addEventListener('click', () => stopTool(tool.id));
    if ($('tm-open-dir')) {
      $('tm-open-dir').addEventListener('click', () => api('open_folder', entryDir).catch((e) => notify(e.message)));
    }
    $('tm-reinstall')?.addEventListener('click', (event) => {
      const tag = event.currentTarget.dataset.tag;
      if (!window.confirm(`确定重新安装 ${tool.name} ${tag}？将替换当前托管版本的程序文件。`)) return;
      closeToolModal();
      switchToUpdates();
      installRelease(tool.id, tag);
    });
    if ($('tm-go-updates')) {
      $('tm-go-updates').addEventListener('click', () => {
        closeToolModal();
        switchToUpdates();
      });
    }

    // Icon actions
    $('tm-icon-extract').addEventListener('click', async () => {
      try {
        const res = await api('refresh_tool_icon', tool.id, '');
        applyStatePayload(res);
        renderToolModal(true);
        setFeedback(`已重新提取 ${tool.name} 的应用图标`);
      } catch (err) {
        notify(err.message);
      }
    });
    $('tm-icon-pick').addEventListener('click', async () => {
      try {
        const chosen = await api('browse_studio_path', 'image', '');
        if (!chosen.value) return;
        const res = await api('refresh_tool_icon', tool.id, chosen.value);
        applyStatePayload(res);
        renderToolModal(true);
        setFeedback(`已更新 ${tool.name} 的自定义图标`);
      } catch (err) {
        notify(err.message);
      }
    });
    if ($('tm-icon-reset')) {
      $('tm-icon-reset').addEventListener('click', async () => {
        try {
          const res = await api('refresh_tool_icon', tool.id, '__reset__');
          applyStatePayload(res);
          renderToolModal(true);
          setFeedback(`已恢复 ${tool.name} 的默认图标`);
        } catch (err) {
          notify(err.message);
        }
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

    $('tm-toggle-hide').addEventListener('click', async () => {
      try {
        const nextHidden = !tool.hidden;
        const res = await api('set_tool_hidden', tool.id, nextHidden);
        closeToolModal();
        applyStatePayload(res);
        setFeedback(nextHidden
          ? `已隐藏 ${tool.name}（可在「工具箱布局」随时恢复）`
          : `已恢复显示 ${tool.name}`);
      } catch (err) {
        notify(err.message);
      }
    });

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
      setFeedback(res.iconExtracted
        ? '已添加自定义工具，并自动提取了真实应用图标'
        : '已将自定义工具添加到工具箱');
    } catch (err) {
      $('add-error').textContent = err.message;
      $('add-error').hidden = false;
    }
  }

  // --- Updates & Version Center (PASS Studio Self-Update + 4 Sub-Tools) ---
  async function checkUpdates(toolId = '', silent = false) {
    if (state.checkingUpdates) return;
    state.checkingUpdates = true;
    if (state.activeView === 'updates') renderUpdates();
    if (!silent) {
      setBusy(true);
      notify('');
      setFeedback(toolId ? '正在检查 GitHub 更新…' : '正在检查 PASS Studio 与全部套件 Release…');
    }
    try {
      const res = await api('check_updates', toolId, !silent && $('show-preview').checked);
      applyStatePayload(res);
      if (state.selfUpdate?.remote?.error && !toolId) throw new Error(state.selfUpdate.remote.error);
      const updCount = Number(runtimeUpdate()) + state.tools.filter(hasUpdateAvailable).length + (hasSelfUpdateAvailable() ? 1 : 0);
      if (!silent) {
        setFeedback(updCount > 0 ? `检查完成：发现 ${updCount} 个可更新版本` : '检查完成：工作台与已安装套件均为最新或已同步状态');
      } else if (updCount > 0) {
        setFeedback(`后台检测到 ${updCount} 个新版本，可在「更新与版本中心」升级`);
      }
    } catch (err) {
      if (!silent) notify(err.message);
    } finally {
      state.checkingUpdates = false;
      if (state.activeView === 'updates') renderUpdates();
      if (!silent) setBusy(false);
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

  async function installSelfUpdate(tag) {
    notify('');
    try {
      const res = await api('install_self_update', tag);
      applyStatePayload(res);
      setFeedback(`正在下载 PASS Studio ${tag} 并校验 SHA-256…`);
    } catch (err) {
      notify(err.message);
    }
  }

  async function applySelfUpdate() {
    notify('');
    try {
      const res = await api('apply_self_update');
      if (res.restarting) {
        setFeedback('正在退出当前窗口并启动新版本 PASS Studio…');
      } else if (res.message) {
        notify(res.message, true);
      }
    } catch (err) {
      notify(err.message);
    }
  }

  const expandedReleases = new Set();
  function versionRow(id, icon, name, version, status, actions, detail, latest, taskHtml, error) {
    const open = expandedReleases.has(id);
    return `<article class="ver-item">
      <div class="ver-row">
        <strong>${icon}${esc(name)}</strong>
        <code>${esc(version)}</code>
        <div class="ver-state">${status}</div>
        <div class="ver-actions">${actions}
          <button type="button" data-notes="${esc(id)}" aria-expanded="${open}">详情</button>
        </div>
      </div>
      ${taskHtml ? `<div class="ver-task">${taskHtml}</div>` : ''}
      <div class="ver-detail" ${open ? '' : 'hidden'}>
        <div class="form-hint" style="${error ? 'color:var(--danger)' : ''}">${esc(detail)}</div>
        ${latest?.body ? `<div class="release-notes">${esc(latest.body)}</div>` : ''}
        ${latest?.htmlUrl ? `<button type="button" data-open-url="${esc(latest.htmlUrl)}">查看 GitHub 发布页</button>` : ''}
      </div>
    </article>`;
  }

  function fallbackStatus(remote, latest) {
    if (state.checkingUpdates) return '检查中…';
    if (!remote) return '待检查';
    if (!remote.ok) return '<span class="ver-error">检查失败</span>';
    if (!latest) return '暂无发布';
    if (!canInstallRelease(latest)) return '缺少校验';
    return '待处理';
  }

  function renderSelfUpdateCard() {
    const su = state.selfUpdate || {};
    const rem = su.remote;
    const task = su.installTask;
    const latest = latestReleaseOf(su);
    const hasNew = hasSelfUpdateAvailable();
    const logoSrc = document.querySelector('.brand-logo')?.getAttribute('src') || '';

    let statusText = '点击「检查更新」获取 PASS Studio 最新 GitHub Release';
    if (rem) {
      if (!rem.ok) {
        statusText = `检查失败：${rem.error || '网络错误'}`;
      } else if (!latest) {
        statusText = '仓库暂未发布 GitHub Release';
      } else {
        const assetText = latest.asset
          ? `${latest.asset.name} (${formatBytes(latest.asset.size)})${(latest.shaAsset || latest.asset.digest) ? ' · SHA-256' : ' · 缺少校验，无法安装'}`
          : '无 Windows 可执行附件';
        statusText = `${latest.prerelease ? "预发布版" : "正式版"} · ${latest.tag} · ${(latest.publishedAt || '').slice(0, 10)} · ${assetText}`;
      }
    }

    let taskHtml = '';
    const busy = Boolean(task && ['downloading', 'verifying', 'installing'].includes(task.state));
    if (busy) {
      taskHtml = `
        <div>
          <div style="display:flex;justify-content:space-between;font-size:.8rem;margin-bottom:6px">
            <span>${esc(task.message)}</span>
            <span>${Math.round(task.percent || 0)}%</span>
          </div>
          <div class="update-progress-track"><div class="update-progress-fill" style="width:${Math.min(100, Math.max(4, task.percent || 0))}%"></div></div>
        </div>`;
    } else if (task && task.state === 'ready') {
      taskHtml = `<div class="form-hint" style="color:var(--success);font-weight:560">✓ ${esc(task.message)}</div>`;
    } else if (task && task.state === 'error') {
      taskHtml = `<div class="start-error">${esc(task.error)}</div>`;
    }

    const idle = !busy && task?.state !== 'ready' && !state.checkingUpdates && state.batch?.state !== 'running';
    const canDownload = idle && hasNew && canInstallRelease(latest);
    const canApply = Boolean(task && task.state === 'ready');

    const status = busy ? '下载中…' : canApply ? '等待重启'
      : (idle && versionStatus(latest, su.currentVersion || state.version)) ||
        (canDownload ? `<button type="button" class="primary" id="self-upd-dl" data-tag="${esc(latest.tag)}">下载升级 ${esc(latest.tag)}</button>` : fallbackStatus(rem, latest));
    const actions = canApply ? `<button type="button" class="primary" id="self-upd-apply">${su.frozen ? '重启升级' : '打开升级包'}</button>` : '';
    $('self-update-slot').innerHTML = versionRow('pass-studio',
      `<div class="tool-icon-frame tool-icon-sm is-fullbleed"><img src="${esc(logoSrc)}" alt=""></div>`,
      'PASS Studio', 'v' + (su.currentVersion || state.version), status, actions,
      statusText, latest, taskHtml, rem && !rem.ok);

    if ($('self-upd-dl')) {
      $('self-upd-dl').addEventListener('click', (e) => installSelfUpdate(e.currentTarget.dataset.tag));
    }
    if ($('self-upd-apply')) {
      $('self-upd-apply').addEventListener('click', applySelfUpdate);
    }
    $('self-update-slot').querySelectorAll('[data-open-url]').forEach((btn) => {
      btn.addEventListener('click', () => api('open_url', btn.dataset.openUrl).catch((e) => notify(e.message)));
    });
  }

  function runtimeUpdate() {
    const r = state.runtimeRemote?.releases?.[0];
    return Boolean(r && (state.runtime?.portableReady || state.tools.some(t => t.usesSharedPython && t.managed?.current)) &&
      (!state.runtime?.release || compareVersions(r.tag,state.runtime.release)>0));
  }

  function renderUpdates() {
    const busy = state.batch?.state === 'running';
    const rt = state.runtime || {}, latestRt = state.runtimeRemote?.releases?.[0];
    const taskRt = state.runtimeTask;
    const running = taskRt?.state === 'installing';
    const installed = state.tools.filter(t => t.repo && t.source === 'managed' && t.managed?.current);
    const remotes = [state.selfUpdate?.remote, ...installed.map(t => t.remote)];
    if (rt.portableReady) remotes.push(state.runtimeRemote);
    const failed = remotes.filter(r => r && !r.ok).length;
    const complete = remotes.every(r => r?.ok && r.releases?.length);
    const ahead = [state.selfUpdate, ...installed].some(t => compareVersions(latestReleaseOf(t)?.tag, t.activeVersion || t.currentVersion) === -1)
      || compareVersions(latestRt?.tag, rt.release) === -1;
    const count = Number(runtimeUpdate()) + Number(hasSelfUpdateAvailable()) + installed.filter(hasUpdateAvailable).length;
    const pending = state.checkingUpdates || busy || running;
    const preview = $('show-preview').checked;
    const last = state.prefs?.lastUpdateCheck;
    $('check-time').textContent = last ? '上次完整检查  ' + new Date(last).toLocaleString('zh-CN', {hour12:false}) : '工作台、托管插件与共享运行环境';
    $('updates-install-all').disabled = pending || (complete && !count && !preview);
    $('updates-install-all').textContent = busy ? '正在更新…' : preview ? '更新全部正式版' : count ? `一键更新 (${count})` : '一键更新';
    $('updates-check-all').disabled = busy || state.checkingUpdates;
    $('show-preview').disabled = busy || state.checkingUpdates;
    const summary = $('batch-status');
    const problem = failed || state.batch?.state === 'error';
    summary.className = 'ver-summary ' + (problem ? 'problem' : !pending && complete && !count ? 'current' : '');
    summary.textContent = state.checkingUpdates ? '正在检查版本…' : busy || state.batch?.state === 'error' ? state.batch.message
      : failed ? `${failed} 个组件检查失败，请展开详情查看原因` : count ? `发现 ${count} 个可用更新`
      : complete ? (ahead ? '没有可用更新，部分本地版本较新' : '已安装组件均为最新版本') : '点击「检查更新」获取最新版本';
    $('update-runtime').disabled = pending;
    $('update-runtime').textContent = running ? '正在部署…' : !rt.portableReady ? '安装' : runtimeUpdate() ? '更新共享环境' : '检查并修复';
    $('rt-version').textContent = rt.release || '未安装';
    $('runtime-status').textContent = running ? '部署中…' : !rt.portableReady ? '未部署' : state.checkingUpdates ? '检查中…'
      : state.runtimeRemote?.error ? '检查失败' : !latestRt ? '待检查' : runtimeUpdate() ? '可更新至 ' + latestRt.tag
      : compareVersions(latestRt.tag, rt.release) === 0 ? '已是最新版本' : '本地版本较新';
    $('runtime-status').classList.toggle('current', $('runtime-status').textContent === '已是最新版本');
    $('rt-note').textContent = taskRt?.error || taskRt?.message || state.runtimeRemote?.error || '';
    renderSelfUpdateCard();

    const repoTools = state.tools.filter((t) => Boolean(t.repo));
    const list = $('updates-list');

    list.innerHTML = repoTools.map((tool) => {
      const rem = tool.remote;
      const task = tool.installTask;
      const latest = latestReleaseOf(tool);


      let statusText = '点击「检查更新」获取最新 GitHub Release';
      if (rem) {
        if (!rem.ok) {
          statusText = `检查失败：${rem.error || '网络或认证错误'}`;
        } else if (!latest) {
          statusText = '该仓库暂未发布 GitHub Release';
        } else {
          const assetText = latest.asset
            ? `${latest.asset.name} (${formatBytes(latest.asset.size)})${(latest.shaAsset || latest.asset.digest) ? ' · SHA-256' : ' · 缺少校验，无法安装'}`
            : '仅含源码包（无 Windows 成品附件）';
          statusText = (latest.code && tool.managed?.current ? '业务包 ' + formatBytes(latest.code.asset.size) + ' · 依赖不匹配时使用完整包 ｜ ' : '') + `${latest.prerelease ? "预发布版" : "正式版"} · ${latest.tag} · ${(latest.publishedAt || '').slice(0, 10)} · ${assetText}`;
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

      const status = ['downloading','verifying','installing'].includes(task?.state) ? '安装中…'
        : pluginAction(tool, busy || state.checkingUpdates) || fallbackStatus(rem, latest);
      return versionRow(tool.id, renderIconFrame(tool, 'tool-icon-sm'), tool.name, tool.activeVersion || '未安装',
        status, `<button type="button" data-upd-manage="${esc(tool.id)}">管理</button>`,
        sourceShortLabel(tool) + ' · ' + statusText, latest, taskHtml, rem && !rem.ok);
    }).join('');
    $('view-updates').querySelectorAll('[data-notes]').forEach(btn => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.notes;
        const panel = btn.closest('article').querySelector('.ver-detail');
        panel.hidden = !panel.hidden;
        btn.setAttribute('aria-expanded', String(!panel.hidden));
        if (panel.hidden) expandedReleases.delete(id);
        else expandedReleases.add(id);
      });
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
    renderLayoutSettings();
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

  function renderLayoutSettings() {
    const prefs = state.prefs || {};
    $('pref-auto-check').checked = Boolean(prefs.autoCheckUpdates);
    const lastStr = prefs.lastUpdateCheck ? `上次检查：${prefs.lastUpdateCheck.replace('T', ' ').slice(0, 16)}` : '尚未执行过后台检查';
    $('auto-check-desc').textContent = `每 12 小时在后台自动检查 PASS Studio 与自研套件的 GitHub 新版本（${lastStr}）。`;

    $('reset-order-btn').disabled = !prefs.hasCustomOrder;
    $('order-status-desc').textContent = prefs.hasCustomOrder
      ? '已保存你的自定义拖拽顺序，随时可点击右侧恢复默认排序。'
      : '当前使用默认排列顺序；在工具箱主页直接拖拽任意卡片即可自由排序。';

    const hiddenTools = state.tools.filter((t) => t.hidden);
    $('restore-all-hidden-btn').hidden = hiddenTools.length < 2;
    const box = $('hidden-tools-box');
    if (!hiddenTools.length) {
      box.innerHTML = '<div class="form-hint">当前所有工具均已显示在工具箱中。如需隐藏不常用的软件，点击其卡片右上角 ⚙ 即可隐藏。</div>';
    } else {
      box.innerHTML = `<div class="hidden-tools-list">${hiddenTools.map((t) => `
        <div class="hidden-tool-row">
          <div class="hidden-tool-left">
            ${renderIconFrame(t, 'tool-icon-sm')}
            <div>
              <strong>${esc(t.name)}</strong>
              <small>${esc(t.category || '工具')} · ${esc(t.tagline || '')}</small>
            </div>
          </div>
          <button type="button" data-restore-tool="${esc(t.id)}">恢复显示</button>
        </div>
      `).join('')}</div>`;
      box.querySelectorAll('[data-restore-tool]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            const res = await api('set_tool_hidden', btn.dataset.restoreTool, false);
            applyStatePayload(res);
            renderLayoutSettings();
            setFeedback('已恢复显示该工具');
          } catch (err) {
            notify(err.message);
          }
        });
      });
    }
  }

  function renderEnginesSettings() {
    // 1. Unified Shared Portable Python 3.12 Runtime Card
    const rt = state.runtime || {};
    const rTask = state.runtimeTask;
    const rBusy = Boolean(rTask && rTask.state === 'installing');
    $('runtime-title').textContent = rt.portableReady
      ? `统一共享 Python ${rt.version || '3.12'} 运行时（便携就绪）`
      : '统一共享 Python 3.12 运行时（供 PRM PASS / Report PASS 共用）';
    $('runtime-detail').textContent = rt.detail || '正在检测…';
    const rtBtn = $('runtime-install-btn');
    rtBtn.disabled = rBusy;
    rtBtn.textContent = rBusy ? '部署中…' : rt.portableReady ? '重新部署 / 修复' : '一键部署便携 Python 3.12';
    rtBtn.classList.toggle('primary', !rt.portableReady);

    const pBox = $('runtime-progress-box');
    if (rBusy) {
      pBox.hidden = false;
      pBox.innerHTML = `
        <div>
          <div style="display:flex;justify-content:space-between;font-size:.8rem;margin-bottom:6px">
            <span>${esc(rTask.message)}</span>
            <span>${Math.round(rTask.percent || 0)}%</span>
          </div>
          <div class="update-progress-track"><div class="update-progress-fill" style="width:${Math.min(100, Math.max(4, rTask.percent || 0))}%"></div></div>
        </div>`;
    } else if (rTask && rTask.state === 'done') {
      pBox.hidden = false;
      pBox.innerHTML = `<div class="form-hint" style="color:var(--success);font-weight:540">✓ ${esc(rTask.message)}（路径：<code>${esc(rt.portableDir || '')}</code>）</div>`;
    } else if (rTask && rTask.state === 'error') {
      pBox.hidden = false;
      pBox.innerHTML = `<div class="start-error">${esc(rTask.error)}</div>`;
    } else if (rt.portableReady) {
      pBox.hidden = false;
      pBox.innerHTML = `<div class="form-hint">共享目录：<code>${esc(rt.portableDir || '')}</code>（不写系统注册表，随套件文件夹一起便携迁移）</div>`;
    } else {
      pBox.hidden = true;
    }

    // 2. External Shared Omics Engines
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
      $('gh-summary-text').textContent = '公开仓库可直接检查更新；访问私有仓库（访问受限的仓库）需登录 gh CLI 或填入 PAT。';
    }
  }

  // --- Polling when any process or install task (incl. self-update) is active ---
  function needsPolling() {
    if (state.batch?.state === 'running') return true;
    if (state.runtimeTask && state.runtimeTask.state === 'installing') return true;
    const selfTask = state.selfUpdate && state.selfUpdate.installTask;
    if (selfTask && ['downloading', 'verifying', 'installing'].includes(selfTask.state)) return true;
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
    else if (state.activeView === 'updates') renderUpdates();
    if (!$('settings').hidden) {
      renderEnginesSettings();
      renderLayoutSettings();
      renderGitHubSettings();
    }
  }

  // --- Resizable Cage Sidebar ---
  function initSidebarResize() {
    const handle = $('sidebar-resize');
    const shell = $('workbench-shell');
    let startX = 0;
    let startW = 236;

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
    $('nav-ai').onclick = () => {
      state.activeView = 'assistant';
      $('view-toolbox').hidden = true;
      $('view-updates').hidden = true;
      renderHeaderAndNav();
      window.openAssistant();
    };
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
    $('nav-layout').addEventListener('click', () => openSettings('layout'));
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

    $('header-add-tool').addEventListener('click', openAddToolModal);
    $('header-check-updates').addEventListener('click', async () => {
      await checkUpdates('');
      switchToUpdates();
    });
    $('notification-close').addEventListener('click', () => notify(''));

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

    $('show-preview').addEventListener('change', () => checkUpdates(''));
    $('updates-install-all').addEventListener('click', async () => {
      $('show-preview').checked = false;
      $('updates-install-all').disabled = true;
      try { applyStatePayload(await api('update_all')); }
      catch (err) { notify(err.message); renderUpdates(); }
    });
    $('update-runtime').addEventListener('click', () => $('runtime-install-btn').click());
    $('updates-check-all').addEventListener('click', () => checkUpdates(''));
    $('updates-auth-btn').addEventListener('click', () => openSettings('github'));

    $('sb-running').addEventListener('click', () => switchToToolbox('running'));
    $('sb-engines').addEventListener('click', () => openSettings('engines'));
    $('sb-auth').addEventListener('click', () => openSettings('github'));

    $('tm-close').addEventListener('click', closeToolModal);
    $('tool-modal-scrim').addEventListener('click', (e) => {
      if (e.target === $('tool-modal-scrim')) closeToolModal();
    });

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
    $('about-open-plugins').addEventListener('click', () => {
      if (state.suite && state.suite.pluginsDir) api('open_folder', state.suite.pluginsDir).catch((e) => notify(e.message));
    });
    $('runtime-install-btn').addEventListener('click', async () => {
      notify('');
      try {
        const res = await api('install_shared_runtime');
        applyStatePayload(res);
        setFeedback('正在部署统一便携 Python 3.12 运行时（含 matplotlib）…');
      } catch (err) {
        notify(err.message);
      }
    });

    // Layout & Auto-Check preferences
    $('pref-auto-check').addEventListener('change', async (e) => {
      try {
        const res = await api('set_preferences', { autoCheckUpdates: e.target.checked });
        applyStatePayload(res);
        setFeedback(e.target.checked ? '已开启启动后台自动检查更新' : '已关闭后台自动检查更新');
      } catch (err) {
        notify(err.message);
      }
    });
    $('reset-order-btn').addEventListener('click', async () => {
      try {
        const res = await api('reset_tool_order');
        applyStatePayload(res);
        setFeedback('已恢复默认卡片排列顺序');
      } catch (err) {
        notify(err.message);
      }
    });
    $('restore-all-hidden-btn').addEventListener('click', async () => {
      try {
        const res = await api('restore_all_hidden_tools');
        applyStatePayload(res);
        setFeedback('已恢复显示全部隐藏的工具');
      } catch (err) {
        notify(err.message);
      }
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

  function shouldRunAutoCheck() {
    const p = state.prefs || {};
    if (!p.autoCheckUpdates || p.previewMode) return false;
    if (!p.lastUpdateCheck) return true;
    const prev = Date.parse(p.lastUpdateCheck);
    if (Number.isNaN(prev)) return true;
    return (Date.now() - prev) > 12 * 3600 * 1000;
  }

  // --- Boot ---
  async function boot() {
    populatePresetSelects();
    bindEvents();
    try {
      const init = await api('studio_initialize');
      state.version = init.version || '0.7.4';
      state.home = init.home || '';
      state.suite = init.suite || state.suite;
      state.appearance = T.normalizeAppearance(init.appearance || {});
      state.engines = init.engines || [];
      state.runtime = init.runtime || state.runtime;
      state.batch = init.batch;
      state.runtimeRemote = init.runtimeRemote;
      state.runtimeTask = init.runtimeTask || null;
      state.tools = init.tools || [];
      state.auth = init.auth || state.auth;
      state.selfUpdate = init.selfUpdate || state.selfUpdate;
      state.prefs = init.prefs || state.prefs;

      $('about-version').textContent = `PASS Studio v${state.version} · ${state.suite.portable ? '便携单目录模式' : '用户目录模式'}`;
      $('about-mode-title').textContent = state.suite.portable ? '便携套件根目录' : '套件配置目录';
      $('about-home').textContent = state.suite.root || state.home;
      $('about-plugins').textContent = state.suite.pluginsDir || '';

      applyAppearance(false);
      renderAll();
      ensurePolling();
      const visCount = state.tools.filter((t) => !t.hidden).length;
      setFeedback(`就绪 · 共载入 ${visCount} 个组学工具，点击图标即开独立窗口`);

      if (shouldRunAutoCheck()) {
        setTimeout(() => checkUpdates('', true), 2200);
      }
    } catch (err) {
      notify(`初始化失败：${err.message}`);
    }
  }

  if (window.pywebview && window.pywebview.api) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded",boot,{once:true}); else boot();
  } else {
    window.addEventListener('pywebviewready', boot, { once: true });
  }
})();

// Shared ProSearch PASS workbench and themes, adapted for DIA-NN PASS.
const byId = id => document.getElementById(id);
const makeLight = (accent, surface, ink, colors = {}) => ({ accent, surface, ink, contrast: 45, colors });
const makeDark = (accent, surface, ink, colors = {}) => ({ accent, surface, ink, contrast: 60, colors });

const THEME_GROUPS = ['经典', '编辑器', '阅读', '无障碍'];
const THEME_PRESETS = [
  {
    id: 'codex', name: 'Codex', group: '经典',
    description: '中性背景与蓝色强调，保持 Cage 的默认清爽外观。',
    light: makeLight('#339cff', '#ffffff', '#1a1c1f'),
    dark: makeDark('#339cff', '#181818', '#ffffff'),
  },
  {
    id: 'solarized', name: 'Solarized', group: '经典',
    description: '暖米白与深青底色，使用低饱和度的经典阅读配色。',
    light: makeLight('#b58900', '#fdf6e3', '#657b83'),
    dark: makeDark('#b58900', '#002b36', '#93a1a1'),
  },
  {
    id: 'ayu', name: 'Ayu', group: '经典',
    description: '深蓝灰背景，搭配温暖的金色强调。',
    dark: makeDark('#e6b450', '#10141c', '#bfbdb6'),
  },
  {
    id: 'vscode-modern', name: 'VS Code Modern', group: '编辑器',
    description: '参考 VS Code Modern，区分工作区、侧栏和输入框层级。',
    light: makeLight('#005fb8', '#ffffff', '#3b3b3b', {
      chrome: '#f8f8f8', sidebar: '#f8f8f8', toolbar: '#f8f8f8', line: '#cecece',
      strong: '#1f1f1f', muted: '#616161', hover: '#f2f2f2', selected: '#e8e8e8',
      selection: '#add6ff', button: '#005fb8', buttonInk: '#ffffff',
    }),
    dark: makeDark('#0078d4', '#1f1f1f', '#cccccc', {
      chrome: '#181818', sidebar: '#181818', toolbar: '#181818', input: '#313131',
      line: '#3c3c3c', strong: '#ffffff', muted: '#9d9d9d', hover: '#2b2b2b',
      selected: '#353535', selection: '#264f78', button: '#0078d4', buttonInk: '#ffffff', link: '#4daafc',
    }),
  },
  {
    id: 'vscode-classic', name: 'VS Code Classic', group: '编辑器',
    description: '参考经典 Light+ / Dark+，蓝色强调与清晰面板分区。',
    light: makeLight('#0066b8', '#ffffff', '#202020', {
      chrome: '#f3f3f3', sidebar: '#f3f3f3', toolbar: '#f3f3f3', line: '#b8b8b8',
      muted: '#5a5a5a', selected: '#d6ebff', selection: '#add6ff', button: '#0066b8', buttonInk: '#ffffff',
    }),
    dark: makeDark('#569cd6', '#1e1e1e', '#d4d4d4', {
      chrome: '#252526', sidebar: '#252526', toolbar: '#252526', line: '#555555',
      muted: '#a0a0a0', selected: '#37373d', selection: '#264f78', button: '#0e639c', buttonInk: '#ffffff',
    }),
  },
  {
    id: 'github', name: 'GitHub', group: '编辑器',
    description: '清爽的蓝灰配色，提供白底与深色两套搭配。',
    light: makeLight('#0969da', '#ffffff', '#24292f', {
      chrome: '#f6f8fa', sidebar: '#f6f8fa', toolbar: '#f6f8fa', line: '#d0d7de',
      muted: '#57606a', selected: '#ddf4ff', button: '#1a7f37', buttonInk: '#ffffff',
      success: '#1a7f37', danger: '#cf222e', warning: '#9a6700',
    }),
    dark: makeDark('#58a6ff', '#0d1117', '#e6edf3', {
      chrome: '#161b22', sidebar: '#161b22', toolbar: '#161b22', line: '#484f58',
      muted: '#9da7b3', selected: '#253a52', button: '#238636', buttonInk: '#ffffff',
      success: '#7ee787', danger: '#ff7b72', warning: '#e3b341',
    }),
  },
  {
    id: 'nord', name: 'Nord', group: '编辑器',
    description: '冷调蓝灰与冰蓝强调，参考 Nord 极地色板。',
    light: makeLight('#375f88', '#eceff4', '#2e3440', {
      chrome: '#e5e9f0', sidebar: '#e5e9f0', toolbar: '#e5e9f0', line: '#9aa7b8',
      muted: '#4c566a', selected: '#cbd9e8', button: '#375f88', buttonInk: '#ffffff',
    }),
    dark: makeDark('#88c0d0', '#2e3440', '#eceff4', {
      chrome: '#3b4252', sidebar: '#3b4252', toolbar: '#3b4252', line: '#69778f',
      muted: '#bac5d6', selected: '#4c566a', button: '#88c0d0', buttonInk: '#2e3440',
      success: '#a3be8c', danger: '#e39aa3', warning: '#ebcb8b',
    }),
  },
  {
    id: 'dracula', name: 'Dracula', group: '编辑器',
    description: '紫灰底色，搭配粉、紫与青绿的鲜明色板。',
    dark: makeDark('#bd93f9', '#282a36', '#f8f8f2', {
      chrome: '#21222c', sidebar: '#21222c', toolbar: '#21222c', line: '#6272a4',
      muted: '#b5bfdc', selected: '#44475a', button: '#bd93f9', buttonInk: '#282a36',
      success: '#50fa7b', danger: '#ff8080', warning: '#f1fa8c',
    }),
  },
  {
    id: 'monokai', name: 'Monokai', group: '编辑器',
    description: '参考 VS Code Monokai，橄榄黑背景与温暖金色强调。',
    dark: makeDark('#f8c555', '#272822', '#f8f8f2', {
      chrome: '#1e1f1c', sidebar: '#1e1f1c', toolbar: '#1e1f1c', line: '#75715e',
      muted: '#c0bea8', selected: '#414339', button: '#f8c555', buttonInk: '#272822',
      success: '#a6e22e', danger: '#ff719c', warning: '#e6db74',
    }),
  },
  {
    id: 'paper', name: '纸白 · Typora 风格', group: '阅读',
    description: '参考 Typora GitHub 阅读主题，白纸、深灰文字与克制蓝链。',
    light: makeLight('#336da0', '#ffffff', '#333333', {
      chrome: '#f7f7f7', sidebar: '#f7f7f7', toolbar: '#fafafa', line: '#c8c8c8',
      muted: '#666666', strong: '#202020', button: '#333333', buttonInk: '#ffffff',
    }),
  },
  {
    id: 'sepia', name: '暖纸 · Sepia', group: '阅读',
    description: '参考 Typora 暖纸阅读风格，米色背景、棕色强调与柔和分区。',
    light: makeLight('#80552f', '#f8f0e3', '#514437', {
      chrome: '#eee3d1', sidebar: '#eee3d1', toolbar: '#f3e9da', line: '#b1a18b',
      muted: '#6d5a48', selected: '#e1d2bb', button: '#80552f', buttonInk: '#fffaf1', link: '#76502e',
    }),
  },
  {
    id: 'night', name: '夜间 · Typora 风格', group: '阅读',
    description: '参考 Typora Night，使用柔和蓝灰底色与较低饱和度强调色。',
    dark: makeDark('#a6c9ea', '#363b40', '#e0e4e8', {
      chrome: '#2b3035', sidebar: '#2b3035', toolbar: '#2b3035', line: '#75818b',
      muted: '#b8bfc6', selected: '#505b65', button: '#a6c9ea', buttonInk: '#263440',
      success: '#b1d0a7', danger: '#f0a5a5', warning: '#e7c78c',
    }),
  },
  {
    id: 'color-vision', name: '色觉友好 · 蓝橙', group: '无障碍',
    description: '用蓝色和橙色区分成功与错误，减少红绿依赖；状态辅以文字。',
    light: makeLight('#005a9c', '#ffffff', '#17212b', {
      chrome: '#f2f5f8', sidebar: '#f2f5f8', toolbar: '#f2f5f8', chromeDark: '#e8edf2',
      strong: '#0c1722', muted: '#46596b', line: '#6b7785', input: '#ffffff',
      hover: '#e5edf5', selected: '#c9dff2', selection: '#c9dff2',
      button: '#005a9c', buttonInk: '#ffffff', accentInk: '#ffffff', link: '#005a9c',
      focus: '#005a9c', success: '#005a9c', danger: '#a63b00', warning: '#735700', inactive: '#546477',
    }),
    dark: makeDark('#56b4e9', '#121b24', '#f1f5f9', {
      chrome: '#1b2835', sidebar: '#1b2835', toolbar: '#1b2835', chromeDark: '#233447',
      strong: '#ffffff', muted: '#b3c4d6', line: '#8197ab', input: '#121b24',
      hover: '#2b4056', selected: '#334c66', selection: '#334c66',
      button: '#56b4e9', buttonInk: '#0a1822', accentInk: '#0a1822', link: '#87cefa',
      focus: '#ffcc80', success: '#56b4e9', danger: '#ffad66', warning: '#e6d55a', inactive: '#a6b3c3',
    }),
  },
  {
    id: 'high-contrast', name: '高对比', group: '无障碍',
    description: '提高文字、边框与焦点的对比度；浅色纯白底，深色纯黑底。',
    light: makeLight('#002b66', '#ffffff', '#000000', {
      chrome: '#ffffff', sidebar: '#ffffff', toolbar: '#ffffff', chromeDark: '#f0f0f0',
      strong: '#000000', muted: '#333333', line: '#595959', input: '#ffffff',
      hover: '#ededed', selected: '#e0e0e0', selection: '#d4d4d4',
      button: '#000000', buttonInk: '#ffffff', accentInk: '#ffffff', link: '#002b66',
      focus: '#000000', success: '#003b73', danger: '#8a2800', warning: '#554000', inactive: '#3f3f3f',
    }),
    dark: makeDark('#00e5ff', '#000000', '#ffffff', {
      chrome: '#000000', sidebar: '#000000', toolbar: '#000000', chromeDark: '#151515',
      strong: '#ffffff', muted: '#dedede', line: '#a6a6a6', input: '#000000',
      hover: '#1c1c1c', selected: '#252525', selection: '#424242',
      button: '#ffffff', buttonInk: '#000000', accentInk: '#000000', link: '#64d8ff',
      focus: '#ffff00', success: '#75d8ff', danger: '#ffb86b', warning: '#ffea00', inactive: '#d0d0d0',
    }),
  },
];

const PRESET_MAP = Object.fromEntries(THEME_PRESETS.map(p => [p.id, p]));
const COLOR_VAR_MAP = {
  chrome: '--chrome', sidebar: '--sidebar', sidebarInk: '--sidebar-ink',
  toolbar: '--toolbar', toolbarInk: '--toolbar-ink', chromeDark: '--chrome-dark',
  strong: '--strong', muted: '--muted', line: '--line', input: '--input',
  button: '--button', buttonInk: '--button-ink', accentInk: '--accent-ink',
  link: '--link', focus: '--focus', hover: '--hover', selected: '--selected',
  selection: '--selection', success: '--success', warning: '--warning',
  danger: '--danger', inactive: '--inactive',
};

function parseHex(hex) {
  const clean = String(hex || '#000000').trim().replace(/^#/, '');
  const full = clean.length === 3 ? clean.split('').map(c => c + c).join('') : clean.padEnd(6, '0').slice(0, 6);
  return [parseInt(full.slice(0, 2), 16), parseInt(full.slice(2, 4), 16), parseInt(full.slice(4, 6), 16)];
}
function mixHex(aHex, bHex, ratio) {
  const a = parseHex(aHex);
  const b = parseHex(bHex);
  return '#' + a.map((v, i) => Math.round(v + (b[i] - v) * ratio).toString(16).padStart(2, '0')).join('');
}
function relativeLuminance(hex) {
  const [r, g, b] = parseHex(hex).map(v => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return r * 0.2126 + g * 0.7152 + b * 0.0722;
}
function contrastRatio(a, b) {
  const l1 = relativeLuminance(a);
  const l2 = relativeLuminance(b);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
function deriveMuted(ink, surface) {
  if (contrastRatio(ink, surface) <= 5.2) return mixHex(ink, surface, 0.14);
  for (const ratio of [0.34, 0.28, 0.22, 0.16, 0.12, 0.08]) {
    const candidate = mixHex(ink, surface, ratio);
    if (contrastRatio(candidate, surface) >= 4.6) return candidate;
  }
  return mixHex(ink, surface, 0.08);
}

function deriveTokens(theme, variant) {
  const { surface, ink, accent, contrast = variant === 'dark' ? 60 : 45, colors = {} } = theme;
  const chrome = mixHex(surface, ink, 0.05 + contrast * 0.00055);
  const line = mixHex(surface, ink, 0.145 + contrast * 0.0013);
  const tokens = {
    '--paper': surface,
    '--chrome': chrome,
    '--chrome-dark': mixHex(surface, ink, 0.10),
    '--ink': ink,
    '--strong': mixHex(ink, variant === 'light' ? '#000000' : '#ffffff', 0.15),
    '--muted': deriveMuted(ink, surface),
    '--accent': accent,
    '--focus': accent,
    '--input': surface,
    '--line': line,
    '--hover': mixHex(surface, ink, 0.065),
    '--selected': mixHex(surface, ink, 0.105),
    '--selection': mixHex(surface, accent, 0.28),
    '--button': ink,
    '--button-ink': surface,
    '--link': accent,
    '--success': variant === 'dark' ? '#70bf56' : '#27835c',
    '--danger': variant === 'dark' ? '#f26d78' : '#c43d3d',
    '--warning': variant === 'dark' ? '#e6b450' : '#af7a22',
    '--inactive': '#a3a3a3',
    '--accent-ink': relativeLuminance(accent) > 0.4 ? '#111111' : '#ffffff',
  };
  for (const [k, v] of Object.entries(colors || {})) {
    if (COLOR_VAR_MAP[k] && v) tokens[COLOR_VAR_MAP[k]] = v;
  }
  tokens['--sidebar'] = colors?.sidebar || tokens['--chrome'];
  tokens['--sidebar-ink'] = colors?.sidebarInk || ink;
  tokens['--toolbar'] = colors?.toolbar || surface;
  tokens['--toolbar-ink'] = colors?.toolbarInk || ink;
  tokens['--border'] = tokens['--line'];
  tokens['--surface'] = tokens['--paper'];
  return tokens;
}

function defaultAppearance() {
  return {
    mode: 'system',
    lightTheme: { preset: 'codex', ...structuredClone(PRESET_MAP.codex.light) },
    darkTheme: { preset: 'codex', ...structuredClone(PRESET_MAP.codex.dark) },
    uiFontSize: 14,
    codeFontSize: 13,
    pointerCursors: false,
    reducedMotion: false,
    sidebarWidth: 272,
    sidebarCollapsed: false,
    overrideStudio: false,
  };
}

function normalizeAppearance(raw) {
  const base = defaultAppearance();
  if (!raw || typeof raw !== 'object') return base;
  const out = { ...base, ...raw };
  if (!['system', 'light', 'dark'].includes(out.mode)) out.mode = 'system';
  for (const side of ['light', 'dark']) {
    const key = side + 'Theme';
    const incoming = raw[key];
    const presetId = incoming?.preset && PRESET_MAP[incoming.preset]?.[side] ? incoming.preset : 'codex';
    const presetDef = PRESET_MAP[presetId][side];
    out[key] = {
      preset: presetId,
      surface: incoming?.surface || presetDef.surface,
      ink: incoming?.ink || presetDef.ink,
      accent: incoming?.accent || presetDef.accent,
      contrast: typeof incoming?.contrast === 'number' ? incoming.contrast : presetDef.contrast,
      colors: incoming?.colors && typeof incoming.colors === 'object' ? { ...incoming.colors } : structuredClone(presetDef.colors),
    };
  }
  out.uiFontSize = Math.min(18, Math.max(12, Number(out.uiFontSize) || 14));
  out.codeFontSize = Math.min(16, Math.max(11, Number(out.codeFontSize) || 13));
  out.pointerCursors = Boolean(out.pointerCursors);
  out.reducedMotion = Boolean(out.reducedMotion);
  out.sidebarWidth = Math.min(420, Math.max(216, Number(out.sidebarWidth) || 272));
  out.sidebarCollapsed = Boolean(out.sidebarCollapsed);
  out.overrideStudio = Boolean(out.overrideStudio);
  return out;
}

let appearance=defaultAppearance(),studioContext={managed:false},connected=false,activeSettingsTab='engine';
const command=async (method,...args)=>window.pywebview.api[method](...args);
const systemDarkQuery = window.matchMedia('(prefers-color-scheme: dark)');
const systemReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
function currentVariant() {
  if (appearance.mode === 'light') return 'light';
  if (appearance.mode === 'dark') return 'dark';
  return systemDarkQuery.matches ? 'dark' : 'light';
}

function node(tag, text = '') {
  const el = document.createElement(tag);
  if (text) el.textContent = text;
  return el;
}
function applyAppearance(persist = false) {
  const variant = currentVariant();
  const activeTheme = variant === 'dark' ? appearance.darkTheme : appearance.lightTheme;
  const tokens = deriveTokens(activeTheme, variant);
  const root = document.documentElement;
  for (const [k, v] of Object.entries(tokens)) root.style.setProperty(k, v);
  root.style.setProperty('--ui-font-size', `${appearance.uiFontSize}px`);
  root.style.setProperty('--code-font-size', `${appearance.codeFontSize}px`);
  root.style.setProperty('--control-cursor', appearance.pointerCursors ? 'pointer' : 'default');
  root.style.colorScheme = variant;
  root.dataset.theme = variant;
  root.dataset.preset = activeTheme.preset || 'codex';
  root.dataset.fontSmoothing = 'true';
  root.dataset.reducedMotion = String(appearance.reducedMotion || systemReducedMotion.matches);

  // Sidebar width & collapse state
  const shell = byId('workbench-shell');
  shell.style.setProperty('--sidebar-width', `${appearance.sidebarWidth}px`);
  byId('sidebar-resize-handle').setAttribute('aria-valuenow', String(appearance.sidebarWidth));
  byId('app').classList.toggle('sidebar-collapsed', appearance.sidebarCollapsed);

  // Update theme labels
  const presetObj = PRESET_MAP[activeTheme.preset];
  const presetName = presetObj?.name || '自定义';
  const followingStudio = Boolean(studioContext.managed && !appearance.overrideStudio);
  byId('nav-theme-badge').textContent = followingStudio ? 'Studio 同步' : presetName.split('·')[0].trim();
  byId('status-theme-label').textContent = followingStudio
    ? `Studio · ${presetName.split('·')[0].trim()} · ${variant === 'dark' ? '深色' : '浅色'}`
    : `${presetName.split('·')[0].trim()} · ${variant === 'dark' ? '深色' : '浅色'}`;
  byId('theme-toggle-label').textContent = variant === 'dark' ? '深色外观' : '浅色外观';
  byId('theme-toggle-icon').innerHTML = variant === 'dark'
    ? '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>'
    : '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>';

  renderAppearanceControls(variant);

  try { localStorage.setItem('dia-nn-pass-appearance', JSON.stringify(appearance)); } catch {}
  if (connected) {

    if (persist) command('save_appearance', appearance);
  }
}

function renderMiniature(container, theme, variant) {
  const t = deriveTokens(theme, variant);
  container.style.background = t['--paper'];
  container.style.color = t['--ink'];
  container.innerHTML = `
    <div class="mini-sidebar" style="background:${t['--sidebar']};color:${t['--sidebar-ink']};border-right-color:${t['--line']}">
      <div class="mini-status-dots">
        <em style="background:${t['--danger']}"></em>
        <em style="background:${t['--warning']}"></em>
        <em style="background:${t['--success']}"></em>
      </div>
      <span class="mini-bar active" style="background:${t['--accent']}"></span>
      <span class="mini-bar"></span>
      <span class="mini-bar short"></span>
    </div>
    <div class="mini-content">
      <div class="mini-header-line">
        <span class="mini-title-bar"></span>
        <span class="mini-cta-pill" style="background:${t['--button']}"></span>
      </div>
      <div class="mini-card" style="background:${t['--paper']};border-color:${t['--line']}">
        <span class="mini-bar" style="width:74%;opacity:.35"></span>
        <span class="mini-bar" style="width:52%;opacity:.22"></span>
      </div>
    </div>
  `;
}

function populatePresetSelects() {
  for (const side of ['light', 'dark']) {
    const sel = byId(`preset-select-${side}`);
    sel.replaceChildren();
    for (const group of THEME_GROUPS) {
      const items = THEME_PRESETS.filter(p => p.group === group && p[side]);
      if (!items.length) continue;
      const og = document.createElement('optgroup');
      og.label = group;
      for (const item of items) og.append(new Option(item.name, item.id));
      sel.append(og);
    }
  }
}

function renderAppearanceControls(variant) {
  const studioCard = byId('studio-theme-card');
  const localControls = byId('local-appearance-controls');
  if (studioCard) {
    studioCard.hidden = !studioContext.managed;
    const override = Boolean(appearance.overrideStudio);
    byId('toggle-override-studio').checked = override;
    byId('studio-sync-title').textContent = override
      ? '已开启 DIA-NN PASS 独立外观覆盖'
      : '正在同步 PASS Studio 全局外观';
    byId('studio-sync-desc').textContent = override
      ? '当前使用本软件独立配色，不随 PASS Studio 切换；关闭此开关即可立即恢复跟随 Studio。'
      : '当前由 PASS Studio 启动，主题、强调色与字号自动与工作台保持一致；开启右侧开关可仅为本软件使用独立配色。';
    if (localControls) {
      localControls.classList.toggle('studio-locked', studioContext.managed && !override);
    }
  }
  document.querySelectorAll('[data-theme-mode]').forEach(btn => {
    btn.setAttribute('aria-pressed', String(btn.dataset.themeMode === appearance.mode));
  });
  for (const side of ['light', 'dark']) {
    const theme = appearance[side + 'Theme'];
    byId(`theme-card-${side}`).classList.toggle('current', variant === side);
    byId(`badge-active-${side}`).hidden = variant !== side;
    byId(`preset-select-${side}`).value = theme.preset;
    byId(`desc-${side}`).textContent = PRESET_MAP[theme.preset]?.description || '';
    byId(`accent-${side}`).value = theme.accent;
    byId(`contrast-${side}`).value = String(theme.contrast);
    renderMiniature(byId(`mini-preview-${side}`), theme, side);
  }
  byId('ui-font-val').textContent = `${appearance.uiFontSize}px`;
  byId('code-font-val').textContent = `${appearance.codeFontSize}px`;
  byId('toggle-pointer-cursors').checked = appearance.pointerCursors;
  byId('toggle-reduced-motion').checked = appearance.reducedMotion;
}
function selectSettingsTab(tab) {
  activeSettingsTab = tab;
  document.querySelectorAll('[data-settings-tab]').forEach(btn => {
    const active = btn.dataset.settingsTab === tab;
    btn.classList.toggle('selected', active);
    if (active) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
  document.querySelectorAll('[data-settings-panel]').forEach(panel => {
    panel.hidden = panel.dataset.settingsPanel !== tab;
  });
  byId('settings-content').scrollTop = 0;
}
function bindSidebarResize() {
  const handle = byId('sidebar-resize-handle');
  const shell = byId('workbench-shell');
  let dragging = false;
  let startX = 0;
  let startWidth = 272;

  const setWidth = (w, persist = false) => {
    const clamped = Math.round(Math.min(Math.min(420, window.innerWidth * 0.42), Math.max(216, w)));
    appearance.sidebarWidth = clamped;
    shell.style.setProperty('--sidebar-width', `${clamped}px`);
    handle.setAttribute('aria-valuenow', String(clamped));
    if (persist) applyAppearance(true);
  };

  handle.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    dragging = true;
    startX = e.clientX;
    startWidth = appearance.sidebarWidth;
    shell.classList.add('sidebar-resizing');
    handle.setPointerCapture(e.pointerId);
  });
  handle.addEventListener('pointermove', e => {
    if (!dragging) return;
    setWidth(startWidth + (e.clientX - startX), false);
  });
  const finish = () => {
    if (!dragging) return;
    dragging = false;
    shell.classList.remove('sidebar-resizing');
    applyAppearance(true);
  };
  handle.addEventListener('pointerup', finish);
  handle.addEventListener('pointercancel', finish);
  handle.addEventListener('dblclick', () => setWidth(272, true));
  handle.addEventListener('keydown', e => {
    if (e.key === 'ArrowLeft') { e.preventDefault(); setWidth(appearance.sidebarWidth - 16, true); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); setWidth(appearance.sidebarWidth + 16, true); }
    else if (e.key === 'Home') { e.preventDefault(); setWidth(216, true); }
  });
}
const toggleSidebar = () => {
  appearance.sidebarCollapsed = !appearance.sidebarCollapsed;
  applyAppearance(true);
};
byId('sidebar-collapse').addEventListener('click', toggleSidebar);
byId('sidebar-expand').addEventListener('click', toggleSidebar);
bindSidebarResize();

// Quick light/dark toggle in sidebar footer
byId('sidebar-quick-theme').addEventListener('click', () => {
  if (studioContext.managed && !appearance.overrideStudio) {
    appearance.overrideStudio = true;
    byId('footer-status').textContent = '已切换为 DIA-NN PASS 独立外观';
  }
  appearance.mode = currentVariant() === 'dark' ? 'light' : 'dark';
  applyAppearance(true);
});

async function syncAppearanceFromStudio() {
  if (!connected || !studioContext.managed || appearance.overrideStudio) return;
  const res = await command('get_studio_appearance');
  if (!res || !res.managed) return;
  const { sidebarWidth, sidebarCollapsed } = appearance;
  appearance = normalizeAppearance({ ...(res.appearance || {}), sidebarWidth, sidebarCollapsed, overrideStudio: false });
  applyAppearance(false);
}

byId('toggle-override-studio').addEventListener('change', async e => {
  const override = e.target.checked;
  appearance.overrideStudio = override;
  if (!override) {
    await syncAppearanceFromStudio();
  }
  applyAppearance(true);
});

window.addEventListener('focus', () => {
  syncAppearanceFromStudio();
});

// Appearance settings bindings
document.querySelectorAll('[data-theme-mode]').forEach(btn => {
  btn.addEventListener('click', () => {
    appearance.mode = btn.dataset.themeMode;
    applyAppearance(true);
  });
});
for (const side of ['light', 'dark']) {
  const key = side + 'Theme';
  byId(`preset-select-${side}`).addEventListener('change', e => {
    const id = e.target.value;
    const def = PRESET_MAP[id]?.[side];
    if (!def) return;
    appearance[key] = { preset: id, ...structuredClone(def) };
    applyAppearance(true);
  });
  byId(`accent-${side}`).addEventListener('input', e => {
    appearance[key].accent = e.target.value;
    if (appearance[key].colors) delete appearance[key].colors.focus;
    applyAppearance(false);
  });
  byId(`accent-${side}`).addEventListener('change', () => applyAppearance(true));
  byId(`contrast-${side}`).addEventListener('input', e => {
    appearance[key].contrast = Number(e.target.value);
    if (appearance[key].colors) {
      delete appearance[key].colors.chrome;
      delete appearance[key].colors.sidebar;
      delete appearance[key].colors.line;
    }
    applyAppearance(false);
  });
  byId(`contrast-${side}`).addEventListener('change', () => applyAppearance(true));
}

byId('ui-font-dec').addEventListener('click', () => {
  appearance.uiFontSize = Math.max(12, appearance.uiFontSize - 1);
  applyAppearance(true);
});
byId('ui-font-inc').addEventListener('click', () => {
  appearance.uiFontSize = Math.min(18, appearance.uiFontSize + 1);
  applyAppearance(true);
});
byId('code-font-dec').addEventListener('click', () => {
  appearance.codeFontSize = Math.max(11, appearance.codeFontSize - 1);
  applyAppearance(true);
});
byId('code-font-inc').addEventListener('click', () => {
  appearance.codeFontSize = Math.min(16, appearance.codeFontSize + 1);
  applyAppearance(true);
});
byId('toggle-pointer-cursors').addEventListener('change', e => {
  appearance.pointerCursors = e.target.checked;
  applyAppearance(true);
});
byId('toggle-reduced-motion').addEventListener('change', e => {
  appearance.reducedMotion = e.target.checked;
  applyAppearance(true);
});
byId('reset-appearance').addEventListener('click', () => {
  const { sidebarWidth, sidebarCollapsed, overrideStudio } = appearance;
  appearance = { ...defaultAppearance(), sidebarWidth, sidebarCollapsed, overrideStudio };
  applyAppearance(true);
});

systemDarkQuery.addEventListener('change', () => {
  if (appearance.mode === 'system') applyAppearance(false);
});
systemReducedMotion.addEventListener('change', () => applyAppearance(false));

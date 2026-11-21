export const labels = {
  name: '模板名称',
  version: '版本',
  instrument: '仪器型号',
  mode: '采集模式',
  lc_method: 'LC 方法',
  ms_method: 'MS 方法',
  scan_min: '采集 m/z 下限',
  scan_max: '采集 m/z 上限',
  product_min: 'MS2 m/z 下限',
  product_max: 'MS2 m/z 上限',
  q1_tolerance: 'Q1 容差 (Da)',
  analyzer: 'MS2 提取模式',
  resolution: 'MS2 分辨率 / ppm',
  rt_width: 'RT 窗宽 (min)',
  im_width: '淌度窗宽 (1/K0)',
  sky: '来源 .sky',
  library: '已验证离子对 CSV',
  sequence: '修饰肽序列',
  charge: '电荷',
  mz: 'Q1 m/z',
  calculated_mz: '理论 m/z',
  rt: '预期 RT (min)',
  im: '1/K0',
  external_id: '靶标 ID',
  sample: '样品',
  replicate: 'Replicate',
  precursor_mz: 'Q1 m/z',
  expected_rt: '预期 RT (min)',
  inverse_k0: '1/K0',
  template: '模板',
  template_version: '模板版本',
  ms2_area: 'MS2 峰面积和',
  detected_fragments: '检出数',
  total_fragments: '碎片数',
  qc: '质控',
  fragment: '碎片',
  product_mz: 'Q3 m/z',
  product_charge: 'Q3 电荷',
  source: '离子对来源',
  area: '峰面积',
  observed_rt: '峰顶 RT (min)',
  start_rt: '起始 RT (min)',
  end_rt: '结束 RT (min)',
  mass_error_ppm: '质量误差 (ppm)',
  truncated: '截断',
  path: '原始 .d',
  status: '文件检查',
  ionStatus: '离子对',
  scan_range: '采集 m/z',
  label: '轻/重标',
  route: '计算来源',
  quantitative: '定量离子',
  boundary_source: '积分来源',
  points_across: '采样点数',
  ms1_ratio: 'MS1 自动 L/H',
  ms2_auto_ratio: 'MS2 自动 L/H',
  ms1_integration_status: 'MS1 积分质控',
  ms2_integration_status: 'MS2 积分质控',
  ms1_screened_ratio: 'MS1 筛查通过 L/H',
  ms2_screened_ratio: 'MS2 筛查通过 L/H',
  ms1_selected_ions: 'MS1 入选同位素',
  ms2_selected_ions: 'MS2 入选碎片',
  selection_rank: '重标面积排名',
  description: '说明',
  rt_window: '采集 RT 窗口 (min)',
  rt_source: 'RT 来源',
  rt_start: '搜峰起点 (min)',
  rt_end: '搜峰终点 (min)',
  acquisition_im_range: '采集淌度范围 (1/K0)',
  precursor_use: '用途',
};

export const routes = {ms1: 'MS1 自动', ms2_auto: 'MS2 自动'};
for (const [route, title] of Object.entries(routes)) {
  for (const [label, isotope] of [
    ['light', '轻标'],
    ['heavy', '重标'],
  ]) {
    for (const [key, text] of Object.entries({
      area: '面积',
      rt: '峰顶 (min)',
      start: '起点 (min)',
      end: '终点 (min)',
      idotp: 'idotp',
    })) {
      labels[`${route}_${label}_${key}`] = `${title} ${isotope}${text}`;
    }
  }
}

export const pages = ['新建任务', '参数模板', '结果'];

export const statuses = {
  running: '运行中',
  complete: '完成',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
  unavailable: '目录不可用',
};

export const emptyPreview = {
  samples: [],
  targets: [],
  oxt_targets: [],
  groups: [],
  schedule: [],
  peptide_count: 0,
  target_error: '',
};

export const call = (name, ...args) => window.pywebview.api[name](...args);

export const numberKeys = new Set([
  'scan_min',
  'scan_max',
  'product_min',
  'product_max',
  'q1_tolerance',
  'resolution',
  'rt_width',
  'im_width',
]);

export const numericColumns = new Set([
  'charge',
  'mz',
  'calculated_mz',
  'rt',
  'im',
  'precursor_mz',
  'ms2_area',
  'detected_fragments',
  'total_fragments',
  'product_mz',
  'product_charge',
  'area',
  'observed_rt',
  'expected_rt',
  'inverse_k0',
  'start_rt',
  'end_rt',
  'rt_start',
  'rt_end',
  'mass_error_ppm',
]);

for (const key of Object.keys(labels)) {
  if (
    (/^(ms1_|ms2_auto_)/.test(key) && !/(?:_status|_selected_ions)$/.test(key)) ||
    key === 'ms2_screened_ratio' ||
    key === 'selection_rank'
  ) {
    numericColumns.add(key);
  }
}

export const resultColumns = {
  quant: [
    'sample',
    'sequence',
    'charge',
    'precursor_mz',
    'ms2_area',
    'detected_fragments',
    'total_fragments',
    'qc',
  ],
  fragments: [
    'sample',
    'sequence',
    'charge',
    'precursor_mz',
    'fragment',
    'product_charge',
    'product_mz',
    'area',
    'observed_rt',
    'qc',
  ],
};

export const oxtColumns = {
  quant: [
    'sample',
    'ms1_ratio',
    'ms1_selected_ions',
    'ms1_integration_status',
    'ms2_auto_ratio',
    'ms2_selected_ions',
    'ms2_integration_status',
    'qc',
  ],
  fragments: [
    'sample',
    'route',
    'label',
    'charge',
    'fragment',
    'product_charge',
    'product_mz',
    'quantitative',
    'selection_rank',
    'area',
    'observed_rt',
    'start_rt',
    'end_rt',
  ],
};

export const comparisonColumns = {
  sample: '样品',
  level: '级别',
  before: '原 L/H',
  after: '更新后 L/H',
  delta: 'L/H 变化',
  oldBounds: '原积分区间 (min)',
  newBounds: '更新后积分区间 (min)',
  light: '轻标面积（原 → 更新）',
  heavy: '重标面积（原 → 更新）',
  ions: '入选离子（原 → 更新）',
};

export const templateFields = [
  ['基本信息', ['name', 'version', 'instrument', 'mode']],
  ['采集方法', ['lc_method', 'ms_method', 'scan_min', 'scan_max']],
  [
    '色谱提取',
    ['product_min', 'product_max', 'q1_tolerance', 'analyzer', 'resolution', 'rt_width', 'im_width'],
  ],
];

export const ionLevels = [
  ['ms1', '同位素峰'],
  ['ms2', '碎片'],
];

export const ms1ExtractionLabels = {
  template: 'Centroided 10 ppm',
  tof30000: 'TOF 30,000',
};

export function ionSelectionLabel(level, quantitation) {
  const top = quantitation?.[`${level}_top`];
  if (top) return `重标面积前 ${top} 对`;
  if (level === 'ms2') return 'y3⁺、b6⁺';
  return quantitation?.ms1_fixed ? 'M' : (quantitation?.ms1_ions || ['M', 'M+1']).join('、');
}

export const rtInterval = (start, end) => `${start.toFixed(3)}–${end.toFixed(3)}`;

export function rtPreview(row) {
  if (row.rt_start != null) {
    const interval = rtInterval(row.rt_start, row.rt_end);
    return row.rt_window_source === '模板窗宽' ? `${interval}（模板窗宽）` : interval;
  }
  if (row.rt_width != null) {
    return rtInterval(Math.max(0, row.rt - row.rt_width / 2), row.rt + row.rt_width / 2);
  }
  return row.rt_source ? '按模板' : '—';
}

export function extractionLabel({mass_analyzer, res}) {
  const resolution = Number(res).toLocaleString('en-US');
  if (mass_analyzer === 'centroided') return `Centroided ${resolution} ppm`;
  return `${mass_analyzer.toUpperCase()} ${resolution}`;
}

export const shownNumber = (value, digits = 8) =>
  value == null || value === '' ? '—' : String(+Number(value).toPrecision(digits));

export function bounds(row, phase) {
  const window = label => {
    const start = row[`${phase}_${label}_start`];
    const end = row[`${phase}_${label}_end`];
    return start && end ? `${Number(start).toFixed(4)}–${Number(end).toFixed(4)}` : '—';
  };
  const light = window('light');
  const heavy = window('heavy');
  return light === heavy ? light : `轻 ${light} / 重 ${heavy}`;
}

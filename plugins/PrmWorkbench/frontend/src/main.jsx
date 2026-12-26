import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {version} from '../package.json';
import './style.css';

const labels = {
  name: '模板名称', version: '版本', instrument: '仪器型号', mode: '采集模式', lc_method: 'LC 方法',
  protein_name: '蛋白名称', peptide: '目标肽段',
  ms_method: 'MS 方法', scan_min: '采集 m/z 下限', scan_max: '采集 m/z 上限',
  product_min: 'MS2 m/z 下限', product_max: 'MS2 m/z 上限', q1_tolerance: 'Q1 容差 (Da)',
  analyzer: 'MS2 提取模式', resolution: 'MS2 分辨率 / ppm', rt_width: 'RT 窗宽 (min)',
  im_width: '淌度窗宽 (1/K0)', sky: '来源 .sky', library: '已验证离子对 CSV',
  sequence: '修饰肽序列', charge: '电荷', mz: 'Q1 m/z', calculated_mz: '理论 m/z',
  rt: '预期 RT (min)', im: '1/K0', external_id: '靶标 ID', sample: '样品', replicate: 'Replicate',
  precursor_mz: 'Q1 m/z', expected_rt: '预期 RT (min)', inverse_k0: '1/K0', template: '模板',
  template_version: '模板版本', ms2_area: 'MS2 峰面积和', detected_fragments: '检出数',
  total_fragments: '碎片数', qc: '质控', fragment: '碎片', product_mz: 'Q3 m/z',
  product_charge: 'Q3 电荷', source: '离子对来源', area: '峰面积', background: '背景面积', observed_rt: '峰顶 RT (min)',
  start_rt: '起始 RT (min)', end_rt: '结束 RT (min)', mass_error_ppm: '质量误差 (ppm)', truncated: '截断',
  path: '原始 .d', status: '文件检查', ionStatus: '离子对', scan_range: '采集 m/z',
  label: '轻/重标', route: '计算来源', quantitative: '定量离子', boundary_source: '积分来源',
  points_across: '采样点数', ms1_ratio: 'MS1 自动 L/H', ms2_auto_ratio: 'MS2 自动 L/H',
  ms1_rdotp: 'MS1 rdotp', ms2_auto_rdotp: 'MS2 自动 rdotp',
  ms1_integration_status: 'MS1 积分质控', ms2_integration_status: 'MS2 积分质控',
  ms1_screened_ratio: 'MS1 筛查通过 L/H', ms2_screened_ratio: 'MS2 筛查通过 L/H',
  ms1_selected_ions: 'MS1 入选同位素', ms2_selected_ions: 'MS2 入选碎片', selection_rank: '重标面积排名', description: '说明',
  rt_window: '采集 RT 窗口 (min)', rt_source: 'RT 来源', rt_start: '搜峰起点 (min)', rt_end: '搜峰终点 (min)',
  acquisition_im_range: '采集淌度范围 (1/K0)', precursor_use: '用途',
  target_id: '靶标编号', mod_note: '修饰说明',
  ms1_area: 'MS1 (M) 峰面积', ms1_background: 'MS1 背景面积', ms1_rt: 'MS1 峰顶 (min)',
  ms1_start: 'MS1 起点 (min)', ms1_end: 'MS1 终点 (min)', ms1_ppm: 'MS1 误差 (ppm)',
  ms2_background: 'MS2 背景面积', ms2_rt: 'MS2 峰顶 (min)', ms2_start: 'MS2 起点 (min)',
  ms2_end: 'MS2 终点 (min)', ms2_ppm: 'MS2 误差 (ppm)',
  ms2_detected_fragments: 'MS2 检出数', ms2_total_fragments: 'MS2 碎片数',
};
const routes = {ms1: 'MS1 自动', ms2_auto: 'MS2 自动'};
for (const [route, title] of Object.entries(routes)) {
  for (const [label, isotope] of [['light', '轻标'], ['heavy', '重标']]) {
    for (const [key, text] of Object.entries({area: '面积', rt: '峰顶 (min)', start: '起点 (min)', end: '终点 (min)', idotp: 'idotp'})) {
      labels[`${route}_${label}_${key}`] = `${title} ${isotope}${text}`;
    }
  }
}
const pages = ['新建任务', '参数模板', '结果'];
const statuses = {running: '运行中', complete: '完成', failed: '失败', cancelled: '已取消',
  interrupted: '已中断', unavailable: '目录不可用'};
const emptyPreview = {samples: [], targets: [], oxt_targets: [], groups: [], schedule: [], peptide_count: 0, target_error: ''};
const call = (name, ...args) => window.pywebview.api[name](...args);
const numberKeys = new Set(['scan_min', 'scan_max', 'product_min', 'product_max',
  'q1_tolerance', 'resolution', 'rt_width', 'im_width']);
const numericColumns = new Set(['charge', 'mz', 'calculated_mz', 'rt', 'im', 'precursor_mz',
  'ms2_area', 'detected_fragments', 'total_fragments', 'product_mz', 'product_charge',
  'area', 'background', 'observed_rt', 'expected_rt', 'inverse_k0', 'start_rt', 'end_rt', 'rt_start', 'rt_end', 'mass_error_ppm']);
const resultColumns = {
  quant: ['sample', 'sequence', 'charge', 'precursor_mz', 'ms2_area', 'detected_fragments', 'total_fragments', 'qc'],
  fragments: ['sample', 'sequence', 'charge', 'precursor_mz', 'fragment', 'product_charge', 'product_mz',
    'area', 'observed_rt', 'points_across', 'mass_error_ppm', 'qc'],
};
const oxtColumns = {
  quant: ['sample', 'ms1_ratio', 'ms1_rdotp', 'ms1_selected_ions', 'ms1_integration_status', 'ms2_auto_ratio',
    'ms2_auto_rdotp', 'ms2_selected_ions', 'ms2_integration_status', 'qc'],
  fragments: ['sample', 'route', 'label', 'charge', 'fragment', 'product_charge', 'product_mz',
    'quantitative', 'selection_rank', 'area', 'observed_rt', 'start_rt', 'end_rt'],
};
const labelFreeColumns = {
  quant: ['target_id', 'protein_name', 'sample', 'sequence', 'charge', 'ms1_area', 'ms1_integration_status',
    'ms2_area', 'ms2_selected_ions', 'ms2_detected_fragments', 'ms2_integration_status', 'mod_note', 'qc'],
  fragments: ['target_id', 'protein_name', 'sample', 'route', 'sequence', 'charge', 'fragment', 'product_charge',
    'product_mz', 'selection_rank', 'area', 'background', 'observed_rt', 'start_rt', 'end_rt',
    'mass_error_ppm', 'points_across'],
};
for (const key of Object.keys(labels)) {
  if ((/^(ms1_|ms2_auto_|ms2_)/.test(key) && !/(?:_status|_selected_ions)$/.test(key))
      || key === 'ms2_screened_ratio' || key === 'selection_rank') numericColumns.add(key);
}
const templateFields = [
  ['基本信息', ['name', 'version', 'instrument', 'mode']],
  ['采集方法', ['lc_method', 'ms_method', 'scan_min', 'scan_max']],
  ['色谱提取', ['product_min', 'product_max', 'q1_tolerance', 'analyzer', 'resolution', 'rt_width', 'im_width']],
];

const ionLevels = [['ms1', '同位素峰'], ['ms2', '碎片']];
function ionSelectionLabel(level, quantitation, workflow = 'oxt') {
  if (workflow === 'label_free') {
    if (level === 'ms1') return '固定 M（单同位素峰）';
    const top = quantitation?.ms2_top || 6;
    return `批次一致前 ${top} 个碎片`;
  }
  const top = quantitation?.[`${level}_top`];
  if (top) return `重标面积前 ${top} 对`;
  if (level === 'ms2') return 'y3⁺、b6⁺';
  return quantitation?.ms1_fixed ? 'M' : (quantitation?.ms1_ions || ['M', 'M+1']).join('、');
}

const ms1ExtractionLabels = {template: 'Centroided 10 ppm', tof30000: 'TOF 30,000'};
const emptyQcForm = {
  min_idotp: '', min_rdotp: '', min_fragments: '', rt_tolerance_min: '', max_ppm: '', min_points: '',
};
const defaultImForm = {mode: 'fixed_width', width: '0.1', resolving_power: '50', width_zero: '0.05', width_max: '0.25'};
const defaultIonRanks = {ms1_top: 2, ms2_top: 2};

function isPositiveNumber(value) {
  return value !== '' && value != null && Number.isFinite(Number(value)) && Number(value) > 0;
}
function isNonNegativeNumber(value) {
  return value !== '' && value != null && Number.isFinite(Number(value)) && Number(value) >= 0;
}
function isIntegerValue(value, min = 0) {
  return value !== '' && value != null && Number.isFinite(Number(value)) && Number.isInteger(Number(value)) && Number(value) >= min;
}
function templateDefaults(template) {
  if (!template) return null;
  if (template.workflow === 'oxt' || template.workflow === 'label_free') {
    return {
      ms1: {mass_analyzer: template.ms1_analyzer || 'centroided', res: template.ms1_resolution ?? 10},
      ms2: {mass_analyzer: template.analyzer || 'centroided', res: template.resolution ?? 10},
      im: {mode: template.im_mode || 'fixed_width', width: template.im_width ?? 0.1},
      integrate_all: template.integrate_all ?? true,
      rt_width: null,
    };
  }
  return {
    ms1: null,
    ms2: {mass_analyzer: template.analyzer || 'tof', res: template.resolution ?? 50000},
    im: {mode: template.im_mode || 'fixed_width', width: template.im_width ?? 0.3},
    integrate_all: template.integrate_all ?? true,
    rt_width: template.rt_width ?? null,
  };
}
function qcDefaults(template) {
  if (!template) return {...emptyQcForm};
  if (template.workflow === 'oxt') {
    return {
      min_idotp: String(template.review_idotp ?? 0.9),
      min_rdotp: String(template.review_rdotp ?? 0.9),
      min_fragments: String(template.min_fragments ?? 2),
      rt_tolerance_min: String(template.review_rt_radius ?? 0.5),
      max_ppm: '',
      min_points: '',
    };
  }
  if (template.workflow === 'label_free') {
    return {
      min_idotp: '',
      min_rdotp: '',
      min_fragments: String(template.min_fragments ?? 3),
      rt_tolerance_min: String(template.review_rt_radius ?? 0.5),
      max_ppm: '',
      min_points: '',
    };
  }
  return {min_idotp: '', min_rdotp: '', min_fragments: '3', rt_tolerance_min: '', max_ppm: '', min_points: ''};
}
function extractionSpecLabel(spec, fallback) {
  if (!spec || spec === 'template' || spec.mode === 'template') return fallback ? extractionLabel(fallback) : '按模板';
  if (spec === 'tof30000') return 'TOF 30,000';
  if (!isPositiveNumber(spec.res)) return '请填写正数';
  return extractionLabel({mass_analyzer: spec.mode || spec.mass_analyzer, res: spec.res});
}
function imFilterLabel(spec, fallback) {
  if (!spec || spec === 'template' || spec.mode === 'template') {
    return fallback ? `固定 ${fallback.width} 1/K0（模板）` : '按模板';
  }
  if (spec.mode === 'none') return '不启用';
  if (spec.mode === 'fixed_width') return isPositiveNumber(spec.width) ? `固定 ${spec.width} 1/K0` : '请填写正数';
  if (spec.mode === 'resolving_power') return isPositiveNumber(spec.resolving_power) ? `分辨率 ${spec.resolving_power}` : '请填写正数';
  if (spec.mode === 'linear_range') {
    return isNonNegativeNumber(spec.width_zero) && isPositiveNumber(spec.width_max)
      ? `线性 ${spec.width_zero}–${spec.width_max} 1/K0` : '请填写有效范围';
  }
  return '按模板';
}
function buildExtractionPayload(spec) {
  if (!spec || spec.mode === 'template') return {mode: 'template'};
  return {mode: spec.mode, res: Number(spec.res)};
}
function buildImPayload(spec) {
  if (!spec || spec.mode === 'template') return {mode: 'template'};
  if (spec.mode === 'none') return {mode: 'none'};
  if (spec.mode === 'fixed_width') return {mode: 'fixed_width', width: Number(spec.width)};
  if (spec.mode === 'resolving_power') return {mode: 'resolving_power', resolving_power: Number(spec.resolving_power)};
  return {mode: 'linear_range', width_zero: Number(spec.width_zero), width_max: Number(spec.width_max)};
}
function integrateAllLabel(value) {
  if (value == null) return '按模板';
  return value ? '开启（Integrate All）' : '关闭';
}
function rtFilterLabel(spec, {template, hasSchedule} = {}) {
  if (!spec || spec === 'template' || spec.mode === 'template') {
    if (template?.workflow === 'oxt') return hasSchedule ? '按采集预设窗' : '全梯度扫描（模板）';
    if (template?.workflow === 'label_free') return hasSchedule ? '全梯度提取 + 按 CSV RT 搜峰' : '全梯度扫描（模板）';
    if (template?.rt_width != null) return `按模板 ±${template.rt_width / 2} min（全宽 ${template.rt_width} min）`;
    return '按模板 / 采集预设';
  }
  if (spec.mode === 'none') return '全部扫描（不限 RT）';
  if (spec.mode === 'scheduling_windows') {
    return isPositiveNumber(spec.half_width)
      ? `预期 RT ± ${spec.half_width} min（全宽 ${Number(spec.half_width) * 2} min）`
      : '请填写正数';
  }
  return '按模板 / 采集预设';
}
function buildRtFilterPayload(spec) {
  if (!spec || spec.mode === 'template') return {mode: 'template'};
  if (spec.mode === 'none') return {mode: 'none'};
  return {mode: 'scheduling_windows', half_width: Number(spec.half_width)};
}
function buildQcPayload(form, isOxt) {
  const optFloat = v => (v === '' || v == null ? null : Number(v));
  const optInt = v => (v === '' || v == null ? null : Number(v));
  const minFrags = optInt(form.min_fragments);
  return {
    min_idotp: isOxt ? optFloat(form.min_idotp) : null,
    min_rdotp: isOxt ? optFloat(form.min_rdotp) : null,
    min_fragments: minFrags === 0 ? null : minFrags,
    rt_tolerance_min: optFloat(form.rt_tolerance_min),
    max_ppm: optFloat(form.max_ppm),
    min_points: optInt(form.min_points),
  };
}
const AUTO_INTEGRATION = {ms1: 'skyline', ms2: 'skyline'};
const DEFAULT_OXT_INTEGRATION = {ms1: 'custom2_smooth_ms1', ms2: 'custom2_smooth_ms2'};

function quantitationForm(template, settings = template?.quantitation_defaults || {}) {
  const isOxt = template?.workflow === 'oxt';
  const isLabelFree = template?.workflow === 'label_free';
  const isDual = isOxt || isLabelFree;
  const defaults = templateDefaults(template);
  const rawMs1 = settings.ms1_extraction;
  const ms1Ext = !isDual ? {mode: 'centroided', res: ''}
    : rawMs1 === 'tof30000' ? {mode: 'tof', res: '30000'}
    : rawMs1?.mode && rawMs1.mode !== 'template' ? {mode: rawMs1.mode, res: String(rawMs1.res ?? '')}
    : {mode: defaults.ms1.mass_analyzer, res: String(defaults.ms1.res)};
  const rawMs2 = settings.ms2_extraction;
  const ms2Ext = !template ? {mode: 'centroided', res: ''}
    : rawMs2?.mode && rawMs2.mode !== 'template' ? {mode: rawMs2.mode, res: String(rawMs2.res ?? '')}
    : settings.ms2_ppm != null ? {mode: 'centroided', res: String(settings.ms2_ppm)}
    : {mode: defaults.ms2.mass_analyzer, res: String(defaults.ms2.res)};
  const rawIm = settings.ion_mobility;
  const imFilter = {...defaultImForm, width: String(template?.im_width ?? 0.1),
    mode: (rawIm?.mode && rawIm.mode !== 'template' ? rawIm.mode : defaults?.im?.mode) || 'fixed_width'};
  for (const key of ['width', 'resolving_power', 'width_zero', 'width_max']) {
    if (rawIm?.[key] != null) imFilter[key] = String(rawIm[key]);
  }
  const qcForm = qcDefaults(template);
  for (const key of Object.keys(qcForm)) {
    if (settings.qc && Object.hasOwn(settings.qc, key)) {
      qcForm[key] = settings.qc[key] == null ? '' : String(settings.qc[key]);
    }
  }
  const savedRanks = settings.ion_ranks || {};
  const ionRanks = isOxt ? {
    ms1_fixed: Boolean(savedRanks.ms1_fixed),
    ms1_top: savedRanks.ms1_fixed ? 0 : Number(savedRanks.ms1_top ?? defaultIonRanks.ms1_top),
    ms2_top: Number(savedRanks.ms2_top) || defaultIonRanks.ms2_top,
  } : isLabelFree ? {
    ms1_fixed: true,
    ms1_top: 0,
    ms2_top: Number(savedRanks.ms2_top) || template?.default_ms2_top || 6,
  } : {};
  const algorithmIds = isDual
    ? Object.fromEntries(Object.entries(DEFAULT_OXT_INTEGRATION).map(([level, fallback]) => {
      const saved = settings.algorithms?.[level];
      return [level, !saved || saved === 'skyline' ? fallback : saved];
    }))
    : AUTO_INTEGRATION;
  return {
    algorithmIds, ms1Ext, ms2Ext, imFilter, ionRanks, qcForm,
    integrateAll: settings.integrate_all ?? defaults?.integrate_all ?? true,
    rtFilter: {
      mode: settings.rt_filter?.mode || 'template',
      half_width: String(settings.rt_filter?.half_width ?? (template?.rt_width != null ? template.rt_width / 2 : 2.5)),
    },
  };
}

function quantitationErrors(template, form) {
  if (!template) return {};
  const {ms1Ext, ms2Ext, imFilter, qcForm, rtFilter} = form;
  const isDual = template.workflow === 'oxt' || template.workflow === 'label_free';
  const validDotp = value => value === '' || (isPositiveNumber(value) && Number(value) <= 1);
  return {
    ms1: isDual && ms1Ext.mode !== 'template' && !isPositiveNumber(ms1Ext.res),
    ms2: ms2Ext.mode !== 'template' && !isPositiveNumber(ms2Ext.res),
    im: (imFilter.mode === 'fixed_width' && !isPositiveNumber(imFilter.width)) ||
      (imFilter.mode === 'resolving_power' && !isPositiveNumber(imFilter.resolving_power)) ||
      (imFilter.mode === 'linear_range' && (!isNonNegativeNumber(imFilter.width_zero) || !isPositiveNumber(imFilter.width_max))),
    rt: rtFilter.mode === 'scheduling_windows' && !isPositiveNumber(rtFilter.half_width),
    min_idotp: template.workflow === 'oxt' && !validDotp(qcForm.min_idotp),
    min_rdotp: template.workflow === 'oxt' && !validDotp(qcForm.min_rdotp),
    min_fragments: qcForm.min_fragments !== '' && !isIntegerValue(qcForm.min_fragments),
    rt_tolerance_min: qcForm.rt_tolerance_min !== '' && !isPositiveNumber(qcForm.rt_tolerance_min),
    max_ppm: qcForm.max_ppm !== '' && !isPositiveNumber(qcForm.max_ppm),
    min_points: qcForm.min_points !== '' && !isIntegerValue(qcForm.min_points, 1),
  };
}

function quantitationPayload(template, form) {
  const isOxt = template.workflow === 'oxt';
  const isLabelFree = template.workflow === 'label_free';
  const isDual = isOxt || isLabelFree;
  const ms2Spec = buildExtractionPayload(form.ms2Ext);
  return {
    format: 'PrmWorkbench.quantitation.v1', template_id: template.id,
    algorithms: isDual ? form.algorithmIds : AUTO_INTEGRATION,
    ion_ranks: isOxt ? form.ionRanks : isLabelFree ? {ms1_fixed: true, ms1_top: 0, ms2_top: Number(form.ionRanks.ms2_top) || 6} : {},
    ms1_extraction: isDual ? buildExtractionPayload(form.ms1Ext) : {mode: 'template'},
    ms2_extraction: ms2Spec,
    ion_mobility: buildImPayload(form.imFilter),
    integrate_all: form.integrateAll,
    rt_filter: buildRtFilterPayload(form.rtFilter),
    qc: buildQcPayload(form.qcForm, isOxt),
    ms2_ppm: ms2Spec.mode === 'centroided' ? ms2Spec.res : null,
  };
}

function IntegrationMethods({run}) {
  const methods = run?.integration_algorithms;
  if (!methods) {
    const previous = run?.integration_algorithm;
    return previous ? <div><dt>积分算法</dt><dd>{previous.name}</dd></div> : null;
  }
  const levels = (run.workflow === 'oxt' || run.workflow === 'label_free') ? ['ms1', 'ms2'] : ['ms2'];
  return levels.map(level => <div key={level}>
    <dt>{level.toUpperCase()} 积分算法</dt><dd>{methods[level].name}</dd>
  </div>);
}

function qcSummaryText(qc, {isOxt, algorithmId} = {}) {
  if (!qc) return '默认规则';
  const items = [];
  if (isOxt && qc.min_idotp != null) {
    items.push(`MS1 idotp ≥ ${qc.min_idotp}${algorithmId && algorithmId !== 'skyline' ? '（仅手调）' : ''}`);
  }
  if (isOxt && qc.min_rdotp != null) items.push(`rdotp ≥ ${qc.min_rdotp}`);
  if (qc.min_fragments != null && qc.min_fragments > 0) items.push(`MS2 碎片 ≥ ${qc.min_fragments}`);
  if (qc.rt_tolerance_min != null) items.push(`RT 偏差 ≤ ±${qc.rt_tolerance_min} min`);
  if (qc.max_ppm != null) items.push(`质量误差 ≤ ${qc.max_ppm} ppm`);
  if (qc.min_points != null) items.push(`采样点 ≥ ${qc.min_points}`);
  return items.length ? items.join(' · ') : '无额外阈值限制';
}

const rtInterval = (start, end) => `${start.toFixed(3)}–${end.toFixed(3)}`;
function rtPreview(row) {
  if (row.rt_start != null) {
    const interval = rtInterval(row.rt_start, row.rt_end);
    return row.rt_window_source === '模板窗宽' ? `${interval}（模板窗宽）` : interval;
  }
  if (row.rt_width != null) return rtInterval(Math.max(0, row.rt - row.rt_width / 2), row.rt + row.rt_width / 2);
  return row.rt_source ? '按模板' : '—';
}

function Table({rows, columns, empty = '暂无数据', columnLabels = {}, routeLabels = routes}) {
  return <div className="table-scroll" tabIndex={0}>
    <table><thead><tr>{columns.map(key => <th key={key} scope="col"
      className={numericColumns.has(key) ? 'numeric' : undefined}>{columnLabels[key] || labels[key] || key}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{columns.map(key => {
        const value = row[key];
        const display = key === 'route' ? routeLabels[value] || value : key === 'label'
          ? {light: '轻标', heavy: '重标'}[value] || value : value;
        const tone = key === 'status' ? (value === '齐全' ? 'valid' : 'error') : '';
        const classes = [numericColumns.has(key) ? 'numeric' : '', key === 'sequence' ? 'sequence' : '',
          key === 'qc' && value?.includes('待复核') ? 'warning' : '', value === '手动删除' ? 'manual-deletion' : '', tone].filter(Boolean).join(' ');
        return <td key={key} title={String(value ?? '')} className={classes}>
          {numericColumns.has(key) && value != null && value !== '' && Number.isFinite(Number(value))
            ? Number(Number(value).toPrecision(8)).toString() : display}
        </td>;
      })}</tr>)}</tbody>
    </table>
    {!rows.length && <p className="empty">{empty}</p>}
  </div>;
}

function PathField({name, value, change, pick, multi, disabled, placeholder = '选择文件或粘贴完整路径'}) {
  return <div className="path-field">
    <label><span>{name}</span>
      {multi ? <textarea rows={3} value={value} disabled={disabled} onChange={e => change(e.target.value)}
        placeholder="每行一个 .d 文件夹路径" spellCheck={false} />
        : <input value={value} disabled={disabled} onChange={e => change(e.target.value)}
          placeholder={placeholder} spellCheck={false} />}
    </label>
    <button type="button" onClick={pick} disabled={disabled} aria-label={`浏览${name}`}>浏览…</button>
  </div>;
}

function Pane({title, detail, className = '', children}) {
  return <section className={`pane ${className}`}>
    <div className="pane-heading"><h2>{title}</h2>{detail && <span>{detail}</span>}</div>
    {children}
  </section>;
}

function extractionLabel({mass_analyzer, res}) {
  const resolution = Number(res).toLocaleString('en-US');
  if (mass_analyzer === 'centroided') return `Centroided ${resolution} ppm`;
  return `${mass_analyzer.toUpperCase()} ${resolution}`;
}

function ExtractionControl({label, spec, templateSpec, disabled, unsupportedLabel, invalid, onChange}) {
  const active = !!templateSpec;
  const mode = active ? (spec.mode === 'template' ? templateSpec.mass_analyzer : spec.mode) : '';
  const shownRes = active ? (spec.mode === 'template' ? templateSpec.res : spec.res) : '';
  return <div className="task-option-field task-option-wide">
    <span>{label}</span>
    <div className="task-option-pair">
      <select aria-label={`${label}类型`} value={mode} disabled={disabled || !active}
        onChange={e => {
          const nextMode = e.target.value;
          const fallbackRes = nextMode === 'tof'
            ? (templateSpec?.mass_analyzer === 'tof' ? templateSpec.res : 30000)
            : (templateSpec?.mass_analyzer === 'centroided' ? templateSpec.res : 10);
          onChange({mode: nextMode, res: nextMode === mode ? spec.res : String(fallbackRes)});
        }}>
        {!active && <option value="">{unsupportedLabel || '请先选择模板'}</option>}
        <option value="centroided">Centroided (ppm)</option>
        <option value="tof">TOF (分辨率)</option>
      </select>
      <input type="number" step="any" aria-label={`${label}数值`}
        value={shownRes} placeholder={mode === 'tof' ? '分辨率' : mode === 'centroided' ? 'ppm' : '—'}
        disabled={disabled || !active} aria-invalid={active && invalid}
        onChange={e => onChange({mode, res: e.target.value})} />
    </div>
  </div>;
}

function IonMobilityControl({spec, templateIm, disabled, invalid, onChange}) {
  const active = !!templateIm;
  const mode = active ? (spec.mode === 'template' ? (templateIm.mode || 'fixed_width') : spec.mode) : '';
  const linear = mode === 'linear_range';
  return <div className="task-option-field task-option-wide">
    <span>离子淌度过滤</span>
    <div className={linear ? 'task-option-triple' : 'task-option-pair'}>
      <select aria-label="离子淌度过滤模式" value={mode} disabled={disabled || !active}
        onChange={e => onChange({...spec, mode: e.target.value})}>
        {!active && <option value="">请先选择模板</option>}
        <option value="none">不启用</option>
        <option value="fixed_width">固定窗宽 (1/K0)</option>
        <option value="resolving_power">分辨率 (RP)</option>
        <option value="linear_range">线性范围 (1/K0)</option>
      </select>
      {(!active || mode === 'none') && <input type="text" aria-label="离子淌度过滤参数"
        value={!active ? '' : '不启用'}
        placeholder="—" disabled />}
      {active && mode === 'fixed_width' && <input type="number" step="any" aria-label="固定淌度窗宽"
        value={spec.width} placeholder="1/K0" disabled={disabled} aria-invalid={invalid}
        onChange={e => onChange({...spec, width: e.target.value})} />}
      {active && mode === 'resolving_power' && <input type="number" step="any" aria-label="淌度分辨率"
        value={spec.resolving_power} placeholder="如 50" disabled={disabled} aria-invalid={invalid}
        onChange={e => onChange({...spec, resolving_power: e.target.value})} />}
      {active && linear && <>
        <input type="number" step="any" aria-label="0 处淌度窗宽" title="IM = 0 处窗宽 (1/K0)"
          value={spec.width_zero} placeholder="0 处" disabled={disabled} aria-invalid={invalid}
          onChange={e => onChange({...spec, width_zero: e.target.value})} />
        <input type="number" step="any" aria-label="最大处淌度窗宽" title="最大 IM 处窗宽 (1/K0)"
          value={spec.width_max} placeholder="最大处" disabled={disabled} aria-invalid={invalid}
          onChange={e => onChange({...spec, width_max: e.target.value})} />
      </>}
    </div>
  </div>;
}

function RtFilterControl({spec, template, hasSchedule, disabled, invalid, onChange}) {
  const active = !!template;
  const mode = active ? (spec.mode || 'template') : '';
  const defaultHint = !active ? ''
    : template.workflow === 'oxt' ? (hasSchedule ? '按采集预设' : '全梯度')
    : template.workflow === 'label_free' ? (hasSchedule ? '全梯度 + CSV RT' : '全梯度')
    : template.rt_width != null ? (hasSchedule ? `CSV / ±${template.rt_width / 2} min` : `±${template.rt_width / 2} min`)
    : '按模板';
  return <div className="task-option-field task-option-wide">
    <span>提取 RT 范围</span>
    <div className="task-option-pair">
      <select aria-label="提取 RT 范围模式" value={mode} disabled={disabled || !active}
        onChange={e => {
          const nextMode = e.target.value;
          const fallbackHalf = String(template?.rt_width != null ? template.rt_width / 2 : 2.5);
          onChange({mode: nextMode, half_width: spec.half_width || fallbackHalf});
        }}>
        {!active && <option value="">请先选择模板</option>}
        <option value="template">按模板 / 采集预设</option>
        <option value="none">全部扫描（不限 RT）</option>
        <option value="scheduling_windows">预期 RT ± (min)</option>
      </select>
      {(!active || mode !== 'scheduling_windows') && <input type="text" aria-label="提取 RT 范围说明"
        value={!active ? '' : mode === 'none' ? '全梯度' : defaultHint}
        placeholder="—" disabled />}
      {active && mode === 'scheduling_windows' && <input type="number" step="any" min="0" aria-label="提取 RT 半宽"
        value={spec.half_width} placeholder="±min" disabled={disabled} aria-invalid={invalid}
        onChange={e => onChange({...spec, half_width: e.target.value})} />}
    </div>
  </div>;
}

function QuantitationFields({template: manualTemplate, form, change, integrationAlgorithms, ionRankLimits,
  disabled: controlsDisabled, hasSchedule = false}) {
  const {algorithmIds, ms1Ext, ms2Ext, ionRanks, imFilter, integrateAll, rtFilter, qcForm} = form;
  const oxtOptions = manualTemplate?.workflow === 'oxt';
  const labelFreeOptions = manualTemplate?.workflow === 'label_free';
  const dualOptions = oxtOptions || labelFreeOptions;
  const tplDefaults = templateDefaults(manualTemplate);
  const errors = quantitationErrors(manualTemplate, form);
  const field = (key, value) => change(current => ({...current, [key]: value}));
  const lfMs2Max = ionRankLimits.label_free_ms2_top || 10;
  return <>
    <div className="task-option-grid">
      {dualOptions && ['ms1', 'ms2'].map(level => <label key={level}>
        <span>{level.toUpperCase()} 积分边界算法</span>
        <select value={algorithmIds[level]} disabled={controlsDisabled}
          onChange={e => field('algorithmIds', {...algorithmIds, [level]: e.target.value})}>
          {integrationAlgorithms.filter(item => item.level === level && (!item.label_free_only || labelFreeOptions))
            .map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>)}
      <ExtractionControl label="MS1 色谱提取" spec={ms1Ext}
        templateSpec={dualOptions ? tplDefaults?.ms1 : null}
        unsupportedLabel={manualTemplate ? '不适用（仅 MS2 模板）' : '请先选择模板'}
        disabled={controlsDisabled || !dualOptions} invalid={errors.ms1}
        onChange={value => field('ms1Ext', value)} />
      <ExtractionControl label="MS2 色谱提取" spec={ms2Ext}
        templateSpec={tplDefaults?.ms2}
        disabled={controlsDisabled || !manualTemplate} invalid={errors.ms2}
        onChange={value => field('ms2Ext', value)} />
      <label title="Skyline Integrate All：强制所有定量与定性离子对按同一峰边界积分，避免低丰度碎片跳过积分">
        <span>全离子对共同积分</span>
        <select value={manualTemplate ? String(integrateAll) : ''}
          disabled={controlsDisabled || !manualTemplate}
          onChange={e => field('integrateAll', e.target.value === 'true')}>
          {!manualTemplate && <option value="">请先选择模板</option>}
          <option value="true">开启（推荐）</option>
          <option value="false">关闭</option>
        </select>
      </label>
      <RtFilterControl spec={rtFilter} template={manualTemplate}
        hasSchedule={hasSchedule}
        disabled={controlsDisabled || !manualTemplate} invalid={errors.rt}
        onChange={value => field('rtFilter', value)} />
      <IonMobilityControl spec={imFilter} templateIm={tplDefaults?.im}
        disabled={controlsDisabled || !manualTemplate} invalid={errors.im}
        onChange={value => field('imFilter', value)} />
      {ionLevels.map(([level, type]) => {
        const key = `${level}_top`;
        if (labelFreeOptions) {
          if (level === 'ms1') {
            return <label key={key}><span>MS1 定量同位素峰</span>
              <select value="M" disabled>
                <option value="M">固定 M（仅单同位素峰）</option>
              </select>
            </label>;
          }
          return <label key={key}><span>MS2 定量碎片</span>
            <select value={ionRanks.ms2_top || 6} disabled={controlsDisabled}
              onChange={e => field('ionRanks', {...ionRanks, ms1_fixed: true, ms1_top: 0, ms2_top: Number(e.target.value)})}>
              {Array.from({length: lfMs2Max}, (_, i) => i + 1).map(count =>
                <option key={count} value={count}>批次一致前 {count} 个碎片</option>)}
            </select>
          </label>;
        }
        const selectedValue = !oxtOptions ? ''
          : level === 'ms1' && ionRanks.ms1_fixed ? 'M'
          : ionRanks[key];
        return <label key={key}><span>{level.toUpperCase()} 定量{type}</span>
          <select value={selectedValue}
            disabled={controlsDisabled || !oxtOptions}
            onChange={e => {
                const raw = e.target.value;
                const next = {...ionRanks, [key]: raw === 'M' ? 0 : Number(raw)};
                if (level === 'ms1') next.ms1_fixed = raw === 'M';
                field('ionRanks', next);
              }}>
            {!oxtOptions && <option value="">{level === 'ms1' ? '不适用' : '按靶标和采集方法选取'}</option>}
            {level === 'ms1' && <option value="M">固定 M</option>}
            {oxtOptions && level === 'ms1' && <option value={0}>固定 M、M+1</option>}
            {Array.from({length: ionRankLimits[key] || 0}, (_, i) => i + 1).map(count =>
              <option key={count} value={count}>重标面积前 {count} 对</option>)}
          </select>
        </label>;
      })}
    </div>
    <fieldset className="task-qc-fieldset">
      <legend>质控阈值</legend>
      <div className="task-qc-grid">
        <label><span>MS1 最低 idotp{oxtOptions ? '（仅手调）' : ''}</span>
          <input type="number" step="any" min="0" max="1"
            value={oxtOptions ? qcForm.min_idotp : ''}
            placeholder={oxtOptions ? '不限' : '不适用'}
            disabled={controlsDisabled || !oxtOptions}
            aria-invalid={errors.min_idotp}
            onChange={e => field('qcForm', {...qcForm, min_idotp: e.target.value})} />
        </label>
        <label><span>最低 rdotp</span>
          <input type="number" step="any" min="0" max="1"
            value={oxtOptions ? qcForm.min_rdotp : ''}
            placeholder={oxtOptions ? '不限' : '不适用'}
            disabled={controlsDisabled || !oxtOptions}
            aria-invalid={errors.min_rdotp}
            onChange={e => field('qcForm', {...qcForm, min_rdotp: e.target.value})} />
        </label>
        <label><span>最少 MS2 碎片数</span>
          <input type="number" step="1" min="0"
            value={manualTemplate ? qcForm.min_fragments : ''}
            placeholder={manualTemplate ? '不限' : '请先选择模板'}
            disabled={controlsDisabled || !manualTemplate}
            aria-invalid={errors.min_fragments}
            onChange={e => field('qcForm', {...qcForm, min_fragments: e.target.value})} />
        </label>
        <label><span>RT 允许偏差 (±min)</span>
          <input type="number" step="any" min="0"
            value={manualTemplate ? qcForm.rt_tolerance_min : ''}
            placeholder={manualTemplate ? '按 RT 窗' : '请先选择模板'}
            disabled={controlsDisabled || !manualTemplate}
            aria-invalid={errors.rt_tolerance_min}
            onChange={e => field('qcForm', {...qcForm, rt_tolerance_min: e.target.value})} />
        </label>
        <label><span>最大质量误差 (ppm)</span>
          <input type="number" step="any" min="0"
            value={manualTemplate ? qcForm.max_ppm : ''}
            placeholder={manualTemplate ? '不限' : '请先选择模板'}
            disabled={controlsDisabled || !manualTemplate}
            aria-invalid={errors.max_ppm}
            onChange={e => field('qcForm', {...qcForm, max_ppm: e.target.value})} />
        </label>
        <label><span>最少采样点数</span>
          <input type="number" step="1" min="1"
            value={manualTemplate ? qcForm.min_points : ''}
            placeholder={manualTemplate ? '不限' : '请先选择模板'}
            disabled={controlsDisabled || !manualTemplate}
            aria-invalid={errors.min_points}
            onChange={e => field('qcForm', {...qcForm, min_points: e.target.value})} />
        </label>
      </div>
    </fieldset>
  </>;
}

function OxtTemplateParameters({template, algorithms}) {
  const {algorithmIds, ms1Ext, ms2Ext, ionRanks, imFilter, integrateAll, rtFilter} = quantitationForm(template);
  const algorithmName = level => algorithms.find(item => item.id === algorithmIds[level])?.name || '—';
  const workflow = template.workflow;
  return <>
    <div><dt>分析模式</dt><dd>{workflow === 'label_free' ? '无重标（输出净峰面积）' : '重标（输出 L/H 比值）'}</dd></div>
    <div><dt>MS1 色谱提取</dt><dd>{extractionSpecLabel(ms1Ext)}</dd></div>
    <div><dt>MS2 色谱提取</dt><dd>{extractionSpecLabel(ms2Ext)}</dd></div>
    <div><dt>MS1 积分边界</dt><dd>{algorithmName('ms1')}</dd></div>
    <div><dt>MS2 积分边界</dt><dd>{algorithmName('ms2')}</dd></div>
    <div><dt>离子淌度过滤</dt><dd>{imFilterLabel(imFilter)}</dd></div>
    {workflow === 'oxt' && <div><dt>模板淌度中心 (1/K0)</dt><dd>{Object.entries(template.im_centers || {})
      .map(([charge, center]) => `${charge}+ ${center}`).join(' / ') || '—'}</dd></div>}
    <div><dt>提取 RT 范围</dt><dd>{rtFilterLabel(rtFilter, {template})}</dd></div>
    <div><dt>共同积分</dt><dd>{integrateAllLabel(integrateAll)}</dd></div>
    <div><dt>MS1 定量</dt><dd>{ionSelectionLabel('ms1', ionRanks, workflow)}</dd></div>
    <div><dt>MS2 定量</dt><dd>{ionSelectionLabel('ms2', ionRanks, workflow)}</dd></div>
  </>;
}

const boundedMs1Descriptions = {
  custom8_preset_rt_ms1: '直接选择峰顶最接近采集预设 RT 的候选峰，积分窗口不超过 14 秒。相邻双峰以谷底定界并标记待复核。',
  custom7_rt_corrected_ms1: '直接选择峰顶最接近采集预设 RT 的候选峰，积分窗口不超过 10 秒。相邻双峰以谷底定界并标记待复核。',
  custom5_smooth_ms1: '积分窗口不超过 10 秒。孤立单峰优先选原始色谱支持的峰脚，相邻双峰以谷底定界。',
  custom4_smooth_ms1: '优先 8 秒。孤立单峰有原始峰脚支持时可扩至 10 秒，相邻双峰以谷底定界。',
  custom3_smooth_ms1: '按批次 RT 选择候选峰，峰间谷底定界，积分窗口不超过 8 秒。',
};

function LabelFreeRunSettings({settings, template, targets, algorithms, ms1Ext, ms2Ext, imFilter, integrateAll, rtFilter, qcPayload, ionRanks}) {
  const {extraction, rt_search_half_width_s: searchHw, smooth_ms1_window: ms1Smoothing,
    smooth_ms2_window: ms2Smoothing, custom_ms1_window: ms1Rules, custom_window: windowRules,
    custom_review: review} = settings;
  const defaults = templateDefaults(template);
  const smoothMs1 = algorithms.ms1 === 'custom2_smooth_ms1';
  const smoothMs2 = algorithms.ms2 === 'custom2_smooth_ms2';
  const ms1Label = extractionSpecLabel(ms1Ext, defaults?.ms1 || extraction.ms1);
  const ms2Label = extractionSpecLabel(ms2Ext, defaults?.ms2 || extraction.ms2);
  const imLabel = imFilterLabel(imFilter, defaults?.im);
  const modCount = targets.filter(t => t.mod_note).length;
  const pepCount = new Set(targets.map(t => t.sequence)).size;
  return <Pane title="本次无重标定量核对">
    <div className="pane-body">
      <dl className="properties">
        <div><dt>输出模式</dt><dd>无重标 · 直接输出扣背景净峰面积（不计算 L/H）</dd></div>
        <div><dt>目标前体</dt><dd>{targets.length
          ? `${pepCount} 条肽段 / ${targets.length} 个前体${modCount ? `（含 ${modCount} 个自动识别修饰）` : ''}`
          : '载入采集预设 CSV 后显示'}</dd></div>
        <div><dt>搜峰窗口</dt><dd>各前体 CSV 预期 RT ± {searchHw} s</dd></div>
        <div><dt>色谱提取</dt><dd>{`MS1 ${ms1Label}\nMS2 ${ms2Label}`}</dd></div>
        <div><dt>定量离子</dt><dd>{`MS1 固定 M（单同位素峰）\nMS2 批次一致前 ${ionRanks.ms2_top || 6} 个碎片`}</dd></div>
      </dl>
      <p className="task-note muted">全批样品共用同一组 Top-N 碎片，确保样本间面积可直接横向比较。</p>
      <section className="task-settings-details" aria-label="无重标积分与复核规则">
        <dl className="properties">
          <div><dt>共同积分</dt><dd>{integrateAllLabel(integrateAll)}</dd></div>
          <div><dt>离子淌度过滤</dt><dd>{imLabel}</dd></div>
          <div><dt>提取 RT 范围</dt><dd>{rtFilterLabel(rtFilter, {template, hasSchedule: targets.length > 0})}</dd></div>
          <div><dt>质控阈值</dt><dd>{qcSummaryText(qcPayload, {isOxt: false})}</dd></div>
          <div><dt>MS1 边界规则</dt><dd>{boundedMs1Descriptions[algorithms.ms1] || (smoothMs1 && ms1Smoothing
            ? `对 M 峰做 ${ms1Smoothing.points} 点 Savitzky–Golay 平滑，降至净峰高 ${ms1Smoothing.baseline_return_fraction * 100}% 以内定界，并启用 ≤${Math.round((ms1Smoothing.max_snap_fraction || 0.03) * 100)}% 峰脚贴靠防过冲；未回基线时取低谷并标待复核。`
            : '按原始色谱寻找峰脚，单点回升用后续低信号确认。')}至少 {ms1Rules.minimum_scans} 个采样点。</dd></div>
          <div><dt>MS2 边界规则</dt><dd>{algorithms.ms2 === 'custom6_follow_ms1_ms2'
            ? '同一靶标、同一针沿用 MS1 保存的积分起止 RT，全部入选碎片共同积分；MS1 无有效窗口时 MS2 留空。'
            : algorithms.ms2 === 'custom5_smooth_ms2'
            ? '使用入选碎片的合成色谱，积分窗口不超过 10 秒。孤立峰核对原始峰脚，相邻峰在谷底定界。'
            : smoothMs2 && ms2Smoothing
            ? `筛选共洗脱且非近同质 (≥0.025 Da) 的前 ${ionRanks.ms2_top || 6} 碎片合成色谱，${ms2Smoothing.points} 点 SG 平滑 + ≤${Math.round((ms2Smoothing.max_snap_fraction || 0.03) * 100)}% 峰脚贴靠定界。`
            : '合并入选碎片色谱按原始峰脚规则定界。'}至少 {windowRules.minimum_scans} 个采样点。</dd></div>
          <div><dt>复核提示</dt><dd>边界净信号超过阈值（MS1 {ms1Rules.preferred_max_edge_fraction * 100}%，MS2 {windowRules.preferred_max_edge_fraction * 100}%），或边界移动 {review.boundary_perturbation_scans} 点后面积变化超过 {review.maximum_neighbor_ratio_change * 100}%。</dd></div>
        </dl>
      </section>
    </div>
  </Pane>;
}

function MethodExtraction({template, ms2Ext, imFilter, integrateAll, rtFilter, qcPayload, scheduledWidths}) {
  const defaults = templateDefaults(template);
  const effectiveMs2 = extractionSpecLabel(ms2Ext, defaults.ms2);
  const effectiveIm = imFilterLabel(imFilter, defaults.im);
  const effectiveRt = rtFilterLabel(rtFilter, {template}) +
    ((!rtFilter || rtFilter.mode === 'template') && scheduledWidths ? ' · 有采集窗宽的前体按 CSV' : '');
  return <dl className="properties">
    <div><dt>MS2 色谱提取</dt><dd>{effectiveMs2} · m/z {template.product_min}–{template.product_max}</dd></div>
    <div><dt>提取 RT 范围</dt><dd>{effectiveRt}</dd></div>
    <div><dt>共同积分</dt><dd>{integrateAllLabel(integrateAll)}</dd></div>
    <div><dt>离子淌度过滤</dt><dd>{effectiveIm}</dd></div>
    <div><dt>质控阈值</dt><dd>{qcSummaryText(qcPayload, {isOxt: false})}</dd></div>
  </dl>;
}

function OxtRunSettings({settings, template, targets, algorithms, ms1Ext, ms2Ext, imFilter, integrateAll, rtFilter, qcPayload, ionRanks, rtError}) {
  const {extraction, rt_search_window: scheduledWindow, custom_apex_window: apexWindow,
    custom_ms1_window: ms1Rules, smooth_ms1_window: ms1Smoothing, smooth_ms2_window: ms2Smoothing,
    custom_window: windowRules, custom_review: review} = settings;
  const defaults = templateDefaults(template);
  const customMs1 = algorithms.ms1 !== 'skyline';
  const smoothMs1 = algorithms.ms1 === 'custom2_smooth_ms1';
  const customMs2 = algorithms.ms2 !== 'skyline';
  const smoothMs2 = algorithms.ms2 === 'custom2_smooth_ms2';
  const boundedMs1 = boundedMs1Descriptions[algorithms.ms1];
  const boundedMs2 = algorithms.ms2 === 'custom5_smooth_ms2';
  const followsMs1 = algorithms.ms2 === 'custom6_follow_ms1_ms2';
  const custom = customMs1 || customMs2;
  const onePlus = targets.filter(target => target.charge === 1);
  const light = onePlus.find(target => target.label === 'light');
  const heavy = onePlus.find(target => target.label === 'heavy');
  const ms1Label = extractionSpecLabel(ms1Ext, defaults?.ms1 || extraction.ms1);
  const ms2Label = extractionSpecLabel(ms2Ext, defaults?.ms2 || extraction.ms2);
  const imLabel = imFilterLabel(imFilter, defaults?.im);
  const imCenters = [1, 2].flatMap(charge => {
    const centers = [...new Set(targets.filter(t => t.charge === charge && t.im != null).map(t => t.im))];
    return centers.length ? [`${charge}+ ${centers.join(' / ')}`] : [];
  }).join(' · ');
  const rtMode = rtFilter?.mode || 'template';
  const customRtWindow = rtMode === 'scheduling_windows' && isPositiveNumber(rtFilter?.half_width) && heavy?.rt != null
    ? [Math.max(0, heavy.rt - Number(rtFilter.half_width)), heavy.rt + Number(rtFilter.half_width)] : null;
  const effectiveWindow = rtMode === 'none' ? null : rtMode === 'scheduling_windows' ? customRtWindow : scheduledWindow;
  const effectiveApex = rtMode === 'template' ? apexWindow
    : heavy?.rt == null ? apexWindow
    : effectiveWindow ? [Math.max(effectiveWindow[0], heavy.rt - 0.3), Math.min(effectiveWindow[1], heavy.rt + 0.3)]
    : [Math.max(0, heavy.rt - 0.3), heavy.rt + 0.3];
  const searchWindowText = rtError ? '—'
    : rtMode === 'none' ? '按预期 RT 搜峰'
    : rtMode === 'scheduling_windows'
      ? (effectiveWindow ? `${rtInterval(...effectiveWindow)} min（预期 RT ± ${rtFilter.half_width} min）` : '请填写正数')
    : scheduledWindow ? `${rtInterval(...scheduledWindow)} min（轻、重标 RT 窗交集）`
    : '载入采集预设 CSV 后显示';
  return <Pane title="本次定量核对">
    <div className="pane-body">
      <dl className="properties">
        <div><dt>预期 RT</dt><dd>{rtError ? '请核对采集预设' : light && heavy
          ? `轻标 ${light.rt} / 重标 ${heavy.rt} min（${heavy.rt_source}）` : '载入采集预设 CSV 后显示'}</dd></div>
        <div><dt>搜峰 RT 范围</dt><dd>{searchWindowText}</dd></div>
        <div><dt>自定义找峰顶</dt><dd>{!custom || rtError ? '—' : effectiveApex[0] < effectiveApex[1]
          ? `${rtInterval(...effectiveApex)} min` : '与提取 RT 窗口无有效重叠'}</dd></div>
        <div><dt>色谱提取</dt><dd>{`MS1 ${ms1Label}\nMS2 ${ms2Label}`}</dd></div>
        <div><dt>定量前体</dt><dd>{light && heavy
          ? `1+ 轻、重标${targets.some(t => t.charge === 2) ? ' · 2+ 供诊断' : ''}` : '—'}</dd></div>
        <div><dt>定量离子</dt><dd>{ionLevels.map(([level]) =>
          `${level.toUpperCase()} ${ionRanks[`${level}_top`] ? '' : '固定 '}${ionSelectionLabel(level, ionRanks)}`).join('\n')}</dd></div>
      </dl>
      <p className="task-note muted">按排名定量时，每针以重标净面积选离子，轻标使用对应离子。</p>
      <section className="task-settings-details" aria-label="面积、比值与复核规则">
        <dl className="properties">
          <div><dt>共同积分</dt><dd>{integrateAllLabel(integrateAll)}</dd></div>
          <div><dt>离子淌度过滤</dt><dd>{imCenters ? `${imLabel}\n中心值：${imCenters} 1/K0` : imLabel}</dd></div>
          <div><dt>质控阈值</dt><dd>{qcSummaryText(qcPayload, {isOxt: true, algorithmId: algorithms.ms1})}</dd></div>
          <div><dt>面积与 L/H</dt><dd>使用 Skyline 扣背景后的净面积。L/H = 轻标面积和 ÷ 重标面积和。</dd></div>
          <div><dt>缺峰</dt><dd>{ionRanks.ms1_top
            ? '缺峰会列入质控。按重标面积排名定量时，配对数不足或任一入选面积缺失、非正，L/H 留空。'
            : '缺峰会列入质控。MS1 固定离子按可用面积求和。MS2 配对数不足或任一入选面积缺失、非正，L/H 留空。'}</dd></div>
          {customMs1 && ms1Rules && <div><dt>MS1 候选边界</dt><dd>在重标峰顶前后 {ms1Rules.light_search_radius_s} s 寻找轻标峰。
            {boundedMs1 || (smoothMs1 && ms1Smoothing
              ? `对轻、重标 M 色谱做 ${ms1Smoothing.points} 点 Savitzky–Golay 平滑。分别从峰顶向两边找，取净信号首次降至净峰高 ${ms1Smoothing.baseline_return_fraction * 100}% 以内的点；未回到基线时可用低谷定界并标为待复核。`
              : '轻、重标分别找峰脚，遇到单点回升时用后续低信号确认。')}
            各至少 {ms1Rules.minimum_scans} 个采样点。</dd></div>}
          {customMs2 && <div><dt>MS2 候选边界</dt><dd>{followsMs1
            ? '轻标、重标分别沿用同一针对应的 Skyline MS1 实际积分起止 RT。MS1 无有效配对窗口时，MS2 留空。'
            : boundedMs2
            ? '按重标净面积选定配对碎片，轻、重标各自用入选碎片的合成色谱找峰脚，积分窗口不超过 10 秒。'
            : smoothMs2 && ms2Smoothing
            ? `按临时窗口内的重标净面积选碎片。轻、重标分别合并入选碎片并做 ${ms2Smoothing.points} 点 Savitzky–Golay 平滑，在净信号首次降至净峰高 ${ms2Smoothing.baseline_return_fraction * 100}% 以内处定界。未回到基线时可用低谷定界并标为待复核。最终积分后沿用同一组碎片。`
            : '分别按轻标、重标的碎片合成色谱找峰脚。'}
              {!followsMs1 && `同一标记的碎片使用该标记的起止线，至少 ${windowRules.minimum_scans} 个采样点。`}</dd></div>}
          {custom && <div><dt>自定义复核</dt><dd>边界净信号超过峰高阈值
              （{[customMs1 && ms1Rules && `MS1 ${ms1Rules.preferred_max_edge_fraction * 100}%`,
                customMs2 && `MS2 ${windowRules.preferred_max_edge_fraction * 100}%`].filter(Boolean).join('，')}），
              或边界移动 {review.boundary_perturbation_scans} 个采样点后 L/H 最大相对变化超过 {review.maximum_neighbor_ratio_change * 100}%。</dd></div>}
        </dl>
      </section>
    </div>
  </Pane>;
}

const PLOT_PAD = 16;
const PLOT_MIN_SCALE = 0.5;
const PLOT_MAX_SCALE = 14;

function RatioPlot({id, status, updated, revision, isLabelFree = false,
  kind = 'plot', peakLevel = 'ms1', onChangePeakLevel,
  targets = [], targetId = '', onChangeTarget, onExportPlot, waitingTargets = false}) {
  const [source, setSource] = useState('');
  const [error, setError] = useState('');
  const [imgSize, setImgSize] = useState({w: 0, h: 0});
  const [viewSize, setViewSize] = useState({w: 0, h: 0});
  const [viewScale, setViewScale] = useState(1);
  const [dragging, setDragging] = useState(false);
  const viewportRef = useRef(null);
  const imgRef = useRef(null);
  const canvasRef = useRef(null);
  const tilesRef = useRef(new Map());
  const tileSourceRef = useRef(null);
  const dragRef = useRef(null);
  const initializedRef = useRef(false);
  const metricsRef = useRef({imgSize: {w: 0, h: 0}, viewSize: {w: 0, h: 0}, fitScale: 1});
  const viewRef = useRef({scale: 1, x: 0, y: 0});
  const frameRef = useRef(null);
  const isPeaks = kind === 'peaks';

  const paintTiles = (scale, x, y) => {
    const canvas = canvasRef.current;
    const tileSource = tileSourceRef.current;
    if (!canvas || !tileSource) return;
    const {viewSize: vp, fitScale: base} = metricsRef.current;
    if (!vp.w || !vp.h) return;
    const pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.round(vp.w * pixelRatio), height = Math.round(vp.h * pixelRatio);
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    ctx.clearRect(0, 0, vp.w, vp.h);
    const imageScale = base * scale;
    const {levels, tileSize, url} = tileSource;
    const level = Math.max(0, Math.min(levels.length - 1, Math.round(Math.log2(1 / (imageScale * pixelRatio)))));
    const cache = tilesRef.current;
    const loadTile = (index, col, row) => {
      const key = `${index}-${col}-${row}`;
      let tile = cache.get(key);
      if (!tile) {
        tile = new Image();
        tile.decoding = 'async';
        tile.onload = () => {
          if (tileSourceRef.current === tileSource && frameRef.current === null)
            frameRef.current = requestAnimationFrame(paintView);
        };
        tile.src = `${url}${key}.png`;
      } else cache.delete(key);
      cache.set(key, tile);
      return tile.complete && tile.naturalWidth ? tile : null;
    };
    const imageWidth = tileSource.width * imageScale, imageHeight = tileSource.height * imageScale;
    ctx.fillStyle = '#fff';
    ctx.fillRect(x, y, imageWidth, imageHeight);
    const preview = loadTile(levels.length - 1, 0, 0);
    if (preview) ctx.drawImage(preview, x, y, imageWidth, imageHeight);
    // Preserve already loaded detail during continuous zoom while the new
    // resolution arrives, rather than falling back to the tiny overview.
    const fallback = [];
    for (const [key, tile] of cache) {
      const [index, col, row] = key.split('-').map(Number);
      if (index === level || index === levels.length - 1 || !tile.complete || !tile.naturalWidth) continue;
      const scaleX = imageWidth / levels[index].width, scaleY = imageHeight / levels[index].height;
      const tx = x + col * tileSize * scaleX, ty = y + row * tileSize * scaleY;
      const tw = tile.naturalWidth * scaleX, th = tile.naturalHeight * scaleY;
      if (tx >= vp.w || ty >= vp.h || tx + tw <= 0 || ty + th <= 0) continue;
      fallback.push({index, tile, tx, ty, tw, th});
    }
    fallback.sort((a, b) => b.index - a.index);
    for (const {tile, tx, ty, tw, th} of fallback) ctx.drawImage(tile, tx, ty, tw, th);
    const {width: lw, height: lh} = levels[level];
    const sx = imageWidth / lw, sy = imageHeight / lh;
    const minCol = Math.max(0, Math.floor(-x / (tileSize * sx)));
    const maxCol = Math.min(Math.ceil(lw / tileSize) - 1, Math.floor((vp.w - x) / (tileSize * sx)));
    const minRow = Math.max(0, Math.floor(-y / (tileSize * sy)));
    const maxRow = Math.min(Math.ceil(lh / tileSize) - 1, Math.floor((vp.h - y) / (tileSize * sy)));
    for (let row = minRow; row <= maxRow; row++) {
      for (let col = minCol; col <= maxCol; col++) {
        const tile = loadTile(level, col, row);
        if (!tile) continue;
        const tx = x + col * tileSize * sx, ty = y + row * tileSize * sy;
        ctx.drawImage(tile, tx, ty, tile.naturalWidth * sx, tile.naturalHeight * sy);
      }
    }
    while (cache.size > 96) cache.delete(cache.keys().next().value);
  };

  const paintView = () => {
    frameRef.current = null;
    const {scale, x, y} = viewRef.current;
    const image = imgRef.current;
    if (canvasRef.current) {
      paintTiles(scale, x, y);
    } else if (image) {
      const imageScale = metricsRef.current.fitScale * scale;
      image.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${imageScale})`;
    }
    setViewScale(scale);
  };

  const updateView = updater => {
    const previous = viewRef.current;
    const next = typeof updater === 'function' ? updater(previous) : updater;
    if (next.scale === previous.scale && next.x === previous.x && next.y === previous.y) return;
    viewRef.current = next;
    // Keep all input deltas, but paint at most once per display frame.
    if (frameRef.current === null) frameRef.current = requestAnimationFrame(paintView);
  };

  const cancelPaint = () => {
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    frameRef.current = null;
  };

  useEffect(() => {
    if (status !== 'complete' || waitingTargets) return;
    let active = true;
    initializedRef.current = false;
    tileSourceRef.current = null;
    tilesRef.current.clear();
    setSource('');
    setError('');
    setImgSize({w: 0, h: 0});
    cancelPaint();
    viewRef.current = {scale: 1, x: 0, y: 0};
    dragRef.current = null;
    setViewScale(1);
    setDragging(false);
    const req = isPeaks
      ? call('peak_grid', id, peakLevel, updated, revision, targetId || null)
      : call('ratio_plot', id, updated, revision, targetId || null);
    req.then(data => {
      if (active) {
        if (isPeaks) {
          tileSourceRef.current = data;
          setImgSize({w: data.width, h: data.height});
        }
        setSource(data);
      }
    })
      .catch(e => { if (active) setError(e.message || String(e)); });
    return () => { active = false; };
  }, [id, status, updated, revision, isPeaks, peakLevel, targetId, waitingTargets]);

  useLayoutEffect(() => () => cancelPaint(), []);

  useEffect(() => {
    const node = viewportRef.current;
    if (!node) return;
    const updateSize = () => {
      const rect = node.getBoundingClientRect();
      setViewSize(prev => (prev.w === rect.width && prev.h === rect.height
        ? prev : {w: rect.width, h: rect.height}));
    };
    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(node);
    return () => observer.disconnect();
  }, [source]);

  useEffect(() => {
    const img = imgRef.current;
    if (source && img && img.complete && img.naturalWidth > 0) {
      setImgSize({w: img.naturalWidth, h: img.naturalHeight});
    }
  }, [source]);

  const ready = imgSize.w > 0 && imgSize.h > 0 && viewSize.w > 0 && viewSize.h > 0;
  const fitScale = ready
    ? Math.min(
      Math.max(1, viewSize.w - PLOT_PAD * 2) / imgSize.w,
      Math.max(1, viewSize.h - PLOT_PAD * 2) / imgSize.h,
    )
    : 1;
  metricsRef.current = {imgSize, viewSize, fitScale};

  const clampPos = (x, y, scale, metrics = metricsRef.current) => {
    const {imgSize: img, viewSize: vp, fitScale: base} = metrics;
    if (!img.w || !vp.w) return {x, y};
    const rw = img.w * base * scale;
    const rh = img.h * base * scale;
    const cx = (vp.w - rw) / 2;
    const cy = (vp.h - rh) / 2;
    const edgePad = 40;
    const slack = 80;
    const minX = Math.min(vp.w - rw - edgePad, cx - slack);
    const maxX = Math.max(edgePad, cx + slack);
    const minY = Math.min(vp.h - rh - edgePad, cy - slack);
    const maxY = Math.max(edgePad, cy + slack);
    return {
      x: Math.min(maxX, Math.max(minX, x)),
      y: Math.min(maxY, Math.max(minY, y)),
    };
  };

  const centerAt = (scale, {alignLeft = false, alignTop = false} = {}) => {
    const {imgSize: img, viewSize: vp, fitScale: base} = metricsRef.current;
    if (!img.w || !vp.w) return;
    const clampedScale = Math.min(PLOT_MAX_SCALE, Math.max(PLOT_MIN_SCALE, scale));
    const rw = img.w * base * clampedScale;
    const rh = img.h * base * clampedScale;
    const rawX = alignLeft && rw > vp.w - PLOT_PAD * 2 ? PLOT_PAD : (vp.w - rw) / 2;
    const rawY = alignTop && rh > vp.h - PLOT_PAD * 2 ? PLOT_PAD : (vp.h - rh) / 2;
    updateView({scale: clampedScale, ...clampPos(rawX, rawY, clampedScale)});
  };

  const zoomAt = (nextScale, anchorX, anchorY) => {
    const clampedScale = Math.min(PLOT_MAX_SCALE, Math.max(PLOT_MIN_SCALE, nextScale));
    updateView(prev => {
      const ratio = clampedScale / prev.scale;
      const nx = anchorX - (anchorX - prev.x) * ratio;
      const ny = anchorY - (anchorY - prev.y) * ratio;
      return {scale: clampedScale, ...clampPos(nx, ny, clampedScale)};
    });
  };

  const fitWidthScale = ready
    ? Math.min(PLOT_MAX_SCALE, Math.max(1, Math.max(1, viewSize.w - PLOT_PAD * 2) / (imgSize.w * fitScale)))
    : 1;

  useLayoutEffect(() => {
    if (!ready) return;
    const rw = imgSize.w * fitScale;
    const rh = imgSize.h * fitScale;
    if (!initializedRef.current) {
      initializedRef.current = true;
      if (fitWidthScale > 1.35 && imgSize.h > imgSize.w * 1.15) {
        const s = fitWidthScale;
        const sw = imgSize.w * fitScale * s;
        const rawX = (viewSize.w - sw) / 2;
        viewRef.current = {scale: s, ...clampPos(rawX, PLOT_PAD, s)};
      } else {
        viewRef.current = {scale: 1, x: (viewSize.w - rw) / 2, y: (viewSize.h - rh) / 2};
      }
    } else {
      const prev = viewRef.current;
      viewRef.current = Math.abs(prev.scale - 1) < 0.001
        ? {scale: 1, x: (viewSize.w - rw) / 2, y: (viewSize.h - rh) / 2}
        : {scale: prev.scale, ...clampPos(prev.x, prev.y, prev.scale)};
    }
    cancelPaint();
    paintView();
  }, [ready, imgSize.w, imgSize.h, viewSize.w, viewSize.h, fitScale, fitWidthScale]);

  useEffect(() => {
    const node = viewportRef.current;
    if (!node) return;
    const onWheel = event => {
      const metrics = metricsRef.current;
      if (!metrics.imgSize.w || !metrics.viewSize.w) return;
      event.preventDefault();
      if (event.shiftKey || (Math.abs(event.deltaX) > Math.abs(event.deltaY) && !event.ctrlKey)) {
        const dx = event.shiftKey && !event.deltaX ? -event.deltaY : -event.deltaX;
        const dy = event.shiftKey ? 0 : -event.deltaY;
        updateView(prev => ({scale: prev.scale, ...clampPos(prev.x + dx, prev.y + dy, prev.scale, metrics)}));
        return;
      }
      const rect = node.getBoundingClientRect();
      const anchorX = event.clientX - rect.left;
      const anchorY = event.clientY - rect.top;
      const factor = Math.max(0.75, Math.min(1.35, Math.exp(-event.deltaY * 0.0018)));
      updateView(prev => {
        const nextScale = Math.min(PLOT_MAX_SCALE, Math.max(PLOT_MIN_SCALE, prev.scale * factor));
        const ratio = nextScale / prev.scale;
        const nx = anchorX - (anchorX - prev.x) * ratio;
        const ny = anchorY - (anchorY - prev.y) * ratio;
        return {scale: nextScale, ...clampPos(nx, ny, nextScale, metrics)};
      });
    };
    node.addEventListener('wheel', onWheel, {passive: false});
    return () => node.removeEventListener('wheel', onWheel);
  }, [source]);

  const fitHeightScale = ready
    ? Math.min(PLOT_MAX_SCALE, Math.max(1, Math.max(1, viewSize.h - PLOT_PAD * 2) / (imgSize.h * fitScale)))
    : 1;

  const onPointerDown = event => {
    if (!ready || (event.pointerType === 'mouse' && event.button !== 0)) return;
    event.preventDefault();
    event.currentTarget.focus({preventScroll: true});
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      originX: viewRef.current.x,
      originY: viewRef.current.y,
    };
    setDragging(true);
  };

  const onPointerMove = event => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    updateView(prev => ({scale: prev.scale, ...clampPos(drag.originX + dx, drag.originY + dy, prev.scale)}));
  };

  const endDrag = event => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const onDoubleClick = event => {
    if (!ready) return;
    if (Math.abs(viewRef.current.scale - 1) > 0.05) {
      centerAt(1);
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    zoomAt(Math.max(2, fitHeightScale), event.clientX - rect.left, event.clientY - rect.top);
  };

  const onKeyDown = event => {
    if (!ready) return;
    const step = event.shiftKey ? 160 : 80;
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      updateView(prev => ({scale: prev.scale, ...clampPos(prev.x + step, prev.y, prev.scale)}));
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      updateView(prev => ({scale: prev.scale, ...clampPos(prev.x - step, prev.y, prev.scale)}));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      updateView(prev => ({scale: prev.scale, ...clampPos(prev.x, prev.y + step, prev.scale)}));
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      updateView(prev => ({scale: prev.scale, ...clampPos(prev.x, prev.y - step, prev.scale)}));
    } else if (event.key === '+' || event.key === '=') {
      event.preventDefault();
      zoomAt(viewRef.current.scale * 1.25, viewSize.w / 2, viewSize.h / 2);
    } else if (event.key === '-' || event.key === '_') {
      event.preventDefault();
      zoomAt(viewRef.current.scale / 1.25, viewSize.w / 2, viewSize.h / 2);
    } else if (event.key === '0') {
      event.preventDefault();
      centerAt(1);
    }
  };

  const plotName = isPeaks ? `${peakLevel.toUpperCase()} 积分峰形图` : isLabelFree ? '面积图' : '比值图';
  if (status !== 'complete') return <p className="empty">
    {status === 'running' ? `任务完成后显示${plotName}。` : `此运行暂无${plotName}。`}
  </p>;
  const levelSwitcher = isPeaks && <span className="peak-level-toggle" role="group" aria-label="峰形图级别">
    {[['ms1', 'MS1 峰形'], ['ms2', 'MS2 峰形']].map(([lvl, text]) =>
      <button key={lvl} type="button" aria-pressed={peakLevel === lvl}
        onClick={() => onChangePeakLevel?.(lvl)}>{text}</button>)}
  </span>;
  const targetOptions = ['', ...targets.map(t => t.target_id)];
  const currentTargetIdx = Math.max(0, targetOptions.indexOf(targetId || ''));
  const stepTarget = delta => {
    const nextIdx = (currentTargetIdx + delta + targetOptions.length) % targetOptions.length;
    onChangeTarget?.(targetOptions[nextIdx]);
  };
  const targetSwitcher = isLabelFree && targets.length > 1 && (
    <span className="plot-target-switcher" role="group" aria-label="目标前体切换">
      <button type="button" title="上一个前体" aria-label="上一个前体" onClick={() => stepTarget(-1)}>◀</button>
      <select aria-label="选择目标前体" value={targetId || ''} onChange={e => onChangeTarget?.(e.target.value)}>
        <option value="">全部前体总览 ({targets.length})</option>
        {targets.map((t, idx) => {
          const seq = t.sequence.length > 16 ? t.sequence.slice(0, 15) + '…' : t.sequence;
          const pname = (t.protein_name || '').trim();
          const showName = pname && pname !== t.target_id && !/^\d+$/.test(pname);
          return <option key={t.target_id} value={t.target_id}>
            {`${t.target_id}${showName ? ' · ' + pname : ''} · ${seq} (${t.charge}+) [${idx + 1}/${targets.length}]`}
          </option>;
        })}
      </select>
      <button type="button" title="下一个前体" aria-label="下一个前体" onClick={() => stepTarget(1)}>▶</button>
    </span>
  );
  if (error) return <div className="result-plot-viewer">
    {(levelSwitcher || targetSwitcher) && <div className="command-bar plot-toolbar">{levelSwitcher}{targetSwitcher}</div>}
    <p className="pane-alert error" role="alert">{error}</p>
  </div>;
  if (waitingTargets || !source) return <div className="result-plot-viewer">
    {(levelSwitcher || targetSwitcher) && <div className="command-bar plot-toolbar">{levelSwitcher}{targetSwitcher}</div>}
    <p className="empty" role="status">{waitingTargets ? '正在载入靶标列表…' : `正在生成/读取${plotName}…`}</p>
  </div>;
  return <div className="result-plot-viewer">
    <div className="command-bar plot-toolbar" role="toolbar" aria-label={`${plotName}视图控制`}>
      {levelSwitcher}
      {targetSwitcher}
      {onExportPlot && <button type="button" disabled={!ready} onClick={onExportPlot}>
        {targetId ? '导出当前前体图…' : isPeaks ? '导出峰形图…' : '导出面积图…'}
      </button>}
      <button type="button" disabled={!ready || viewScale <= PLOT_MIN_SCALE + 0.01}
        aria-label="缩小" onClick={() => zoomAt(viewRef.current.scale / 1.25, viewSize.w / 2, viewSize.h / 2)}>−</button>
      <span className="plot-zoom-value">{Math.round(viewScale * 100)}%</span>
      <button type="button" disabled={!ready || viewScale >= PLOT_MAX_SCALE - 0.01}
        aria-label="放大" onClick={() => zoomAt(viewRef.current.scale * 1.25, viewSize.w / 2, viewSize.h / 2)}>+</button>
      <button type="button" disabled={!ready} onClick={() => centerAt(1)}>适应窗口</button>
      {fitWidthScale > 1.05 && <button type="button" disabled={!ready}
        onClick={() => centerAt(fitWidthScale, {alignTop: true})}>铺满宽度</button>}
      {fitHeightScale > 1.05 && <button type="button" disabled={!ready}
        onClick={() => centerAt(fitHeightScale, {alignLeft: true})}>铺满高度</button>}
      <button type="button" disabled={!ready} onClick={() => centerAt(2, {alignLeft: true})}>200%</button>
      <span className="plot-hint muted">左键拖动阅览 · 滚轮缩放 · 双击放大/复位</span>
    </div>
    <div ref={viewportRef} className={'result-plot' + (dragging ? ' dragging' : '')}
      tabIndex={0} role="region" aria-label={`可拖动缩放的${plotName}画布`}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove}
      onPointerUp={endDrag} onPointerCancel={endDrag}
      onDoubleClick={onDoubleClick} onKeyDown={onKeyDown}>
      {isPeaks ? <canvas ref={canvasRef} className="plot-tile-canvas" role="img"
        aria-label={`${peakLevel.toUpperCase()} 各靶标积分峰形与边界总览`} /> : <img ref={imgRef} src={source} alt={isLabelFree ? '各目标前体的 MS1 (M) 和 MS2 碎片净峰面积' : '各样本的 MS1 和 MS2 轻标／重标峰面积比'} draggable={false} decoding="async"
        style={ready ? {
          width: `${imgSize.w}px`,
          height: `${imgSize.h}px`,
        } : {visibility: 'hidden'}}
        onLoad={e => setImgSize({w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight})}
        onError={() => setError(`无法显示此任务的${plotName}。`)} />}
    </div>
  </div>;
}

const comparisonColumns = {
  sample: '样品', level: '级别', before: '原 L/H', after: '更新后 L/H', delta: 'L/H 变化',
  oldBounds: '原积分区间 (min)', newBounds: '更新后积分区间 (min)', light: '轻标面积（原 → 更新）',
  heavy: '重标面积（原 → 更新）', ions: '入选离子（原 → 更新）',
};
const lfComparisonColumns = {
  target_id: '靶标', sample: '样品', level: '级别', before: '原净面积', after: '更新后净面积',
  delta: '面积变化', pct: '变化 (%)', oldBounds: '原积分区间 (min)', newBounds: '更新后积分区间 (min)',
  ions: '入选离子', status: '积分状态',
};
const shownNumber = (value, digits = 8) => value == null || value === '' ? '—' : String(+Number(value).toPrecision(digits));

function bounds(row, phase) {
  const window = label => {
    const start = row[`${phase}_${label}_start`], end = row[`${phase}_${label}_end`];
    return start && end ? `${Number(start).toFixed(4)}–${Number(end).toFixed(4)}` : '—';
  };
  const light = window('light'), heavy = window('heavy');
  return light === heavy ? light : `轻 ${light} / 重 ${heavy}`;
}

function singleBounds(row, phase) {
  const start = row[`${phase}_start`], end = row[`${phase}_end`];
  return start && end ? `${Number(start).toFixed(4)}–${Number(end).toFixed(4)}` : '—';
}

function IntegrationComparison({update, showPlot, isLabelFree = false}) {
  const rows = isLabelFree
    ? (update?.rows || []).map(row => ({
      target_id: row.target_id,
      sample: row.sample,
      level: row.level,
      before: shownNumber(row.before_area),
      after: shownNumber(row.after_area),
      delta: (Number(row.area_change) > 0 ? '+' : '') + shownNumber(row.area_change),
      pct: row.area_change_pct != null && row.area_change_pct !== ''
        ? `${Number(row.area_change_pct) > 0 ? '+' : ''}${Number(row.area_change_pct).toFixed(2)}%` : '—',
      oldBounds: singleBounds(row, 'before'),
      newBounds: singleBounds(row, 'after'),
      ions: row.after_ions || row.before_ions || '—',
      status: row.after_status || '—',
    }))
    : (update?.rows || []).map(row => ({
      sample: row.sample,
      level: row.level,
      before: shownNumber(row.before_ratio),
      after: shownNumber(row.after_ratio),
      delta: (Number(row.ratio_change) > 0 ? '+' : '') + shownNumber(row.ratio_change),
      oldBounds: bounds(row, 'before'),
      newBounds: bounds(row, 'after'),
      light: `${shownNumber(row.before_light_area)} → ${shownNumber(row.after_light_area)}`,
      heavy: `${shownNumber(row.before_heavy_area)} → ${shownNumber(row.after_heavy_area)}`,
      ions: row.before_ions === row.after_ions ? row.after_ions || '—'
        : `${row.before_ions || '—'} → ${row.after_ions || '—'}`,
    }));
  const cols = isLabelFree ? lfComparisonColumns : comparisonColumns;
  const detail = update && `${rows.length} 项有变化 · ${new Date(update.saved_at).toLocaleString('zh-CN')}`;
  return <Pane title="积分改动对比" detail={detail} className={`integration-comparison ${update ? 'has-update' : ''}`}>
    {update ? <>
      <Table rows={rows} columns={Object.keys(cols)} columnLabels={cols}
        empty="更新后的积分与初次积分一致。" />
      <div className="command-bar comparison-actions">
        <button type="button" onClick={showPlot}>查看更新后的{isLabelFree ? '面积图' : '比值图'}</button>
      </div>
    </> : <p className="empty">在 Skyline 保存积分边界后，点击右侧对应工程的「更新积分」。</p>}
  </Pane>;
}

function IntegrationHistory({id, isLabelFree, close, onChanged}) {
  const ref = useRef(null);
  const [data, setData] = useState(null);
  const [revision, setRevision] = useState('');
  const [chosen, setChosen] = useState([]);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [allRecords, setAllRecords] = useState(true);
  const [levelFilter, setLevelFilter] = useState('all');
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    let active = true;
    call('integration_history', id).then(result => {
      if (active) {
        setData(result);
        setRevision(result.records[0]?.revision || '');
      }
    }).catch(e => { if (active) setError(e.message || String(e)); });
    return () => { active = false; dialog.close(); };
  }, [id]);
  const records = data?.records || [];
  const record = records.find(item => item.revision === revision);
  const rows = record?.rows || [];
  const matchesLevel = row => levelFilter === 'all' || row.level === levelFilter;
  const available = (record?.action === 'update' ? rows : []).filter(row => !row.deleted && matchesLevel(row));
  const encodeKey = row => JSON.stringify(row.key);
  const chooseRecord = value => { setRevision(value); setChosen([]); setConfirming(false); setAllRecords(false); };
  const selectRow = (row, checked) => setChosen(previous => checked
    ? [...previous, encodeKey(row)] : previous.filter(key => key !== encodeKey(row)));
  const requestDelete = () => { if (chosen.length) setConfirming(true); };
  const deleteSelected = async () => {
    setBusy(true); setConfirming(false); setError('');
    try {
      const result = await call('delete_integration_changes', id, revision, chosen.map(key => JSON.parse(key)), data.current_revision);
      setData(result.history); setChosen([]); onChanged(result.update, result.removed);
    } catch (e) { setError(e.message || String(e)); }
    finally { setBusy(false); }
  };
  const eventLabel = event => `${new Date(event.saved_at).toLocaleString('zh-CN')} · ${event.level} · ${event.action === 'delete'
    ? `删除 ${event.removed_count} 项修改` : `更新 ${event.rows.length} 项（已删除 ${event.rows.filter(row => row.deleted).length} 项）`}`;
  const allRows = records.flatMap(event => event.rows.map(row => ({...row, event})));
  const visibleRows = (allRecords ? allRows : rows.map(row => ({...row, event: record}))).filter(matchesLevel);
  const countLevel = level => allRows.filter(row => row.event.action === 'update' && row.level === level).length;
  return <dialog ref={ref} className="integration-history-dialog" aria-labelledby="integration-history-title"
    onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <header className="history-dialog-header">
      <h2 id="integration-history-title">积分更新历史</h2>
      <button type="button" onClick={close} disabled={busy}>关闭</button>
    </header>
    <div className="command-bar history-controls">
      <label>积分级别 <select value={levelFilter} disabled={busy} onChange={event => {
        setLevelFilter(event.target.value); setChosen([]); setConfirming(false);
      }}>
        <option value="all">MS1 ({countLevel('MS1')}) + MS2 ({countLevel('MS2')})</option>
        <option value="MS1">MS1 ({countLevel('MS1')})</option>
        <option value="MS2">MS2 ({countLevel('MS2')})</option>
      </select></label>
      <label>更新记录 <select value={revision} disabled={!records.length || busy}
        onChange={event => chooseRecord(event.target.value)}>
        {!records.length && <option value="">暂无更新记录</option>}
        {records.map(event => <option key={event.revision} value={event.revision}>{eventLabel(event)}</option>)}
      </select></label>
      <label><input type="checkbox" checked={allRecords} disabled={!records.length || busy}
        onChange={event => {setAllRecords(event.target.checked); setChosen([]); setConfirming(false);}} /> 所有记录</label>
      {!allRecords && <>
        <button type="button" disabled={!available.length || busy} onClick={() => setChosen(available.map(encodeKey))}>全选本次修改</button>
        <button type="button" className="danger" disabled={!chosen.length || busy} onClick={requestDelete}>删除选中修改 ({chosen.length})</button>
      </>}
    </div>
    {confirming && <div className="history-confirm">
      <span>删除选中的 {chosen.length} 项修改，恢复此前保留的积分数据？</span>
      <button type="button" onClick={() => setConfirming(false)}>取消</button>
      <button type="button" className="danger" onClick={deleteSelected}>确认删除</button>
    </div>}
    {error && <p className="pane-alert error" role="alert">{error}</p>}
    <div className="table-scroll history-table" tabIndex={0}>
      <table><thead><tr>{!allRecords && <th scope="col">选择</th>}{allRecords && <th scope="col">更新时间</th>}
        {isLabelFree && <th scope="col">靶标</th>}<th scope="col">样品</th><th scope="col">级别</th>
        <th scope="col">修改前{isLabelFree ? '面积' : '比值'}</th><th scope="col">修改后{isLabelFree ? '面积' : '比值'}</th>
        <th scope="col">修改前 RT 区间</th><th scope="col">修改后 RT 区间</th><th scope="col">状态</th>
      </tr></thead><tbody>{visibleRows.map(row => {
        const deletable = row.event.action === 'update' && !row.deleted;
        return <tr key={`${row.event.revision}-${encodeKey(row)}`}>
          {!allRecords && <td><input type="checkbox" aria-label={`选择 ${row.target_id || ''} ${row.sample} ${row.level}`}
            checked={chosen.includes(encodeKey(row))} disabled={!deletable || busy}
            onChange={event => selectRow(row, event.target.checked)} /></td>}
          {allRecords && <td>{new Date(row.event.saved_at).toLocaleString('zh-CN')}</td>}
          {isLabelFree && <td>{row.target_id}</td>}<td title={row.sample}>{row.sample}</td><td>{row.level}</td>
          <td className="numeric">{shownNumber(row[isLabelFree ? 'before_area' : 'before_ratio'])}</td>
          <td className="numeric">{shownNumber(row[isLabelFree ? 'after_area' : 'after_ratio'])}</td>
          <td>{isLabelFree ? singleBounds(row, 'before') : bounds(row, 'before')}</td>
          <td>{isLabelFree ? singleBounds(row, 'after') : bounds(row, 'after')}</td>
          <td className={row.after_status === '手动删除' && !row.deleted && row.event.action === 'update' ? 'manual-deletion' : undefined}>{row.event.action === 'delete' ? '删除后恢复' : row.deleted ? '已删除记录'
            : row.after_status === '手动删除' ? '手动删除'
              : row.before_status === '手动删除' ? '恢复肽段' : '已记录'}</td>
        </tr>;
      })}</tbody></table>
      {!visibleRows.length && <p className="empty">{busy || !data ? '正在读取积分历史…' : allRecords
        ? `暂无${levelFilter === 'all' ? '' : levelFilter + ' '}已同步的积分修改记录。` : '所选版本和级别没有积分数值变化。'}</p>}
    </div>
    <p className="muted history-note">MS1 和 MS2 各自在 Skyline 保存后，通过对应工程的「更新积分」同步。选择单次更新记录可删除其中的修改。</p>
  </dialog>;
}

function SkylineProject({id, project, showSelected, openGeneric, revision, action, sync, updating, isLabelFree = false}) {
  const [groups, setGroups] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [replicate, setReplicate] = useState('');
  const [opening, setOpening] = useState(false);
  const path = project.path;
  const chosen = groups?.find(group => group.replicate === replicate) || groups?.[0];
  const describe = group => {
    const suffix = !isLabelFree && path.replaceAll('\\', '/').startsWith('ms2/') ? '⁺' : '';
    return `${group.ions.map(ion => ion + suffix).join('、')} · ${group.samples.length} 针`;
  };
  useEffect(() => {
    if (!showSelected) return;
    let active = true;
    setGroups(null);
    setLoadError('');
    call('skyline_ion_groups', id, path).then(value => { if (active) setGroups(value); })
      .catch(error => { if (active) setLoadError(error.message || String(error)); });
    return () => { active = false; };
  }, [id, path, showSelected, revision]);
  const open = () => action(async () => {
    setOpening(true);
    try {
      await call('open_skyline_ions', id, path, chosen.replicate);
    } finally {
      setOpening(false);
    }
  });
  return <div className="method">
    <strong>{project.title || `${project.template.name} v${project.template.version}`}</strong>
    <p className="muted">{project.replicates.length} 针 · {path}</p>
    {showSelected && <div className="project-ion-groups">
      {groups && groups.length > 1
        ? <label>入选离子组合 <select value={chosen.replicate} onChange={event => setReplicate(event.target.value)}>
          {groups.map(group => <option key={group.replicate} value={group.replicate}>
            {describe(group)} · {group.samples.join('、')}
          </option>)}
        </select></label>
        : <p className={loadError ? 'error' : 'muted'}>{loadError || (chosen ? describe(chosen)
          : groups ? '暂无入选离子' : '正在读取入选离子…')}</p>}
    </div>}
    <div className="project-actions">
      {showSelected && <button type="button" disabled={!chosen || opening || !!updating} onClick={open}>
        {opening ? '正在生成工程…' : '查看入选离子'}
      </button>}
      {openGeneric && <button type="button" onClick={() => action(() => call('open_result', id, path))}>
        在 Skyline 中打开
      </button>}
      {showSelected && <>
        <button type="button" disabled={!chosen || opening || !!updating} onClick={() => sync(path, chosen.replicate)}>
          {updating === path ? '更新并缓存图谱…' : '更新积分'}
        </button>
        <button type="button" disabled={!chosen || opening || !!updating} onClick={() => sync(path, chosen.replicate, true)}
          title="读取在 Skyline 中另存的入选离子工程">选择 .sky…</button>
      </>}
    </div>
  </div>;
}

function DeleteDialog({title, description, item, confirmLabel, cancel, confirm}) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="delete-result-dialog" aria-labelledby="delete-result-title"
    aria-describedby="delete-result-description" onCancel={event => { event.preventDefault(); cancel(); }}>
    <h2 id="delete-result-title">{title}</h2>
    <p id="delete-result-description">{description}</p>
    <p className="delete-result-path">{item}</p>
    <div className="inline-actions">
      <button type="button" autoFocus onClick={cancel}>取消</button>
      <button type="button" className="danger" onClick={confirm}>{confirmLabel}</button>
    </div>
  </dialog>;
}

function ReportVersionDialog({project, update, mode, cancel, selectVersion}) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  const opening = mode === 'folder';
  return <dialog ref={ref} className="report-export-dialog" aria-labelledby="report-export-title"
    onCancel={event => { event.preventDefault(); cancel(); }}>
    <h2 id="report-export-title">{opening ? '选择打开结果目录' : '选择导出报告版本'}</h2>
    <p className="muted">{project} · 最新更新 {new Date(update.saved_at).toLocaleString('zh-CN')}</p>
    <div className="report-export-options">
      <button type="button" onClick={() => selectVersion('initial')}>{opening ? '打开初次积分目录' : '导出初次积分 ZIP'}</button>
      <button type="button" autoFocus className="primary" onClick={() => selectVersion('updated')}>{opening ? '打开最新更新目录' : '导出最新更新 ZIP'}</button>
    </div>
    <div className="inline-actions"><button type="button" onClick={cancel}>取消</button></div>
  </dialog>;
}

function RunPanel({job, analysisPercent, cancel, results}) {
  const importedLabel = job ? `${job.completed} / ${job.total} 针` : '—';
  return <Pane title="当前运行">
    <div className="pane-body">
      <dl className="properties">
        <div><dt>状态</dt><dd className={job?.status === 'failed' ? 'error' : ''}>{job ? statuses[job.status] : '空闲'}</dd></div>
        {job?.project_name && <div><dt>项目名称</dt><dd>{job.project_name}</dd></div>}
        <div><dt>{job?.route_progress ? '已完成' : '已导入'}</dt><dd>{importedLabel}</dd></div>
        {job && <div><dt>阶段</dt><dd>{job.stage}</dd></div>}
        {Object.entries(job?.route_progress || {}).map(([level, route]) => <div key={level}>
          <dt>{level.toUpperCase()}</dt><dd className={route.status === 'failed' ? 'error' : ''}>{route.stage}</dd>
        </div>)}
        <IntegrationMethods run={job} />
        {job?.output_folder && <div><dt>结果目录</dt><dd>{job.output_folder}</dd></div>}
      </dl>
      {job && <>
        <progress max={100} value={analysisPercent} aria-label="当前运行进度" />
        {job.error && <p role="alert" className="error">{job.error}</p>}
        <div className="inline-actions">
          {job.status === 'running' ? <button onClick={cancel}>取消运行</button>
            : <button onClick={results}>查看运行记录</button>}
        </div>
      </>}
    </div>
  </Pane>;
}

function LogDock({open, setOpen, log, live}) {
  const content = useRef(null);
  useEffect(() => {
    if (open && live && content.current) content.current.scrollTop = content.current.scrollHeight;
  }, [open, live, log]);
  return <section className="log-dock">
    <button className="dock-heading" type="button" aria-expanded={open} aria-controls="skyline-log"
      onClick={() => setOpen(!open)}>
      <span className={open ? 'chevron expanded' : 'chevron'} aria-hidden="true" />运行日志
    </button>
    <pre id="skyline-log" aria-label="运行日志" tabIndex={0} ref={content} hidden={!open}>
      {log || (live ? '等待命令输出…' : '暂无日志')}
    </pre>
  </section>;
}

function App() {
  const [ready, setReady] = useState(Boolean(window.pywebview?.api));
  const [page, setPage] = useState('新建任务');
  const [projectName, setProjectName] = useState('');
  const [pathsText, setPaths] = useState('');
  const [rtSchedule, setRtSchedule] = useState('');
  const [outputDirectory, setOutputDirectory] = useState('');
  const [defaultOutput, setDefaultOutput] = useState('');
  const [integrationAlgorithms, setIntegrationAlgorithms] = useState([]);
  const [ionRankLimits, setIonRankLimits] = useState({});
  const [taskPreset, setTaskPreset] = useState(() => ({templateId: '', file: '', form: quantitationForm()}));
  const [preview, setPreview] = useState(emptyPreview);
  const [job, setJob] = useState(null);
  const [logs, setLogs] = useState('');
  const [historyLog, setHistoryLog] = useState('');
  const [showLog, setShowLog] = useState(false);
  const [skylinePath, setSkylinePath] = useState('');
  const [skylineInfo, setSkylineInfo] = useState(null);
  const [savingSkyline, setSavingSkyline] = useState(false);
  const [templates, setTemplates] = useState([]);
  const [defaults, setDefaults] = useState({});
  const [form, setForm] = useState({});
  const [editingTemplateId, setEditingTemplateId] = useState('');
  const [templateForm, setTemplateForm] = useState(null);
  const [history, setHistory] = useState([]);
  const [selected, setSelected] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [templateToDelete, setTemplateToDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [requestedResultMode, setResultMode] = useState('quant');
  const [peakGridLevel, setPeakGridLevel] = useState('ms1');
  const [runTargets, setRunTargets] = useState([]);
  const [targetsLoadedFor, setTargetsLoadedFor] = useState('');
  const [plotTarget, setPlotTarget] = useState('');
  const [peakTarget, setPeakTarget] = useState('');
  const [result, setResult] = useState({rows: [], columns: [], more: false});
  const [offset, setOffset] = useState(0);
  const [savedUpdates, setSavedUpdates] = useState({});
  const [historyOpen, setHistoryOpen] = useState(null);
  const [reportExport, setReportExport] = useState(null);
  const [exportingReport, setExportingReport] = useState(false);
  const [updatingProject, setUpdatingProject] = useState('');
  const [originalView, setOriginalView] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);
  const [saving, setSaving] = useState(false);
  const running = job?.status === 'running';
  const analysisPercent = job?.status === 'complete' ? 100 : job?.progress_total
    ? Math.min(99, Math.floor(100 * ((job.progress_steps || 0) + (job.progress_active || 0)) / job.progress_total)) : 0;
  const skylineVersion = skylineInfo?.version;
  const skylineStatus = !skylineInfo ? '正在检索 Skyline 版本…'
    : skylineVersion ? skylineVersion.split('\n')[0]
    : skylineInfo.error ? 'Skyline 版本读取失败' : '未找到 SkylineCmd';
  const current = history.find(item => item.id === selected);
  const canDelete = current?.output_folder && ['complete', 'failed', 'cancelled'].includes(current.status);
  const isOxtResult = current?.workflow === 'oxt';
  const isLabelFreeResult = current?.workflow === 'label_free';
  const hasRatioPlot = isOxtResult || isLabelFreeResult;
  const resultMode = (requestedResultMode === 'plot' || requestedResultMode === 'peaks') && !hasRatioPlot ? 'quant' : requestedResultMode;
  const integrationUpdate = current?.status === 'complete' && hasRatioPlot ? savedUpdates[selected] : null;
  const useUpdated = !!integrationUpdate && !originalView;
  const targetVersion = `${selected}-${useUpdated ? integrationUpdate.revision : 'initial'}`;
  const visiblePeakTargets = runTargets.filter(target => target[`${peakGridLevel}_visible`] !== false);
  const visibleAreaTargets = runTargets.filter(target => target.ms1_visible !== false || target.ms2_visible !== false);
  const activePeakTarget = visiblePeakTargets.some(target => target.target_id === peakTarget) ? peakTarget : '';
  const activeAreaTarget = visibleAreaTargets.some(target => target.target_id === plotTarget) ? plotTarget : '';
  const peakCache = useUpdated ? integrationUpdate?.peak_grid_cache : current?.peak_grid_cache;
  const activeLog = page === '结果' && current?.id !== job?.id ? historyLog : logs;
  const paths = pathsText.split(/\r?\n/).map(p => p.trim().replace(/^"(.*)"$/, '$1')).filter(Boolean);
  const rtPath = rtSchedule.trim().replace(/^"(.*)"$/, '$1');
  const invalid = preview.samples.some(sample => sample.missing.length || sample.error);
  const {templateId: manualTemplateId, file: presetFile, form: taskForm} = taskPreset;
  const {algorithmIds, ionRanks, ms1Ext, ms2Ext, imFilter, integrateAll, rtFilter, qcForm} = taskForm;
  const manualTemplate = templates.find(template => template.id === manualTemplateId && template.enabled !== false);
  const editingTemplate = templates.find(template => template.id === editingTemplateId);
  const editingDual = editingTemplate?.workflow === 'oxt' || editingTemplate?.workflow === 'label_free';
  const invalidTemplate = editingDual && Object.values(quantitationErrors(editingTemplate, templateForm)).some(Boolean);
  const oxtOptions = manualTemplate?.workflow === 'oxt';
  const labelFreeOptions = manualTemplate?.workflow === 'label_free';
  const dualOptions = oxtOptions || labelFreeOptions;
  const activeAlgorithmIds = dualOptions ? algorithmIds : AUTO_INTEGRATION;
  const invalidSettings = Object.values(quantitationErrors(manualTemplate, taskForm)).some(Boolean);
  const qcPayload = manualTemplate ? buildQcPayload(qcForm, oxtOptions) : null;
  const controlsDisabled = !ready || running || starting;
  const resultAlgorithm = current?.integration_algorithm;
  const resultQuantitation = current?.quantitation || resultAlgorithm;
  const resultMs1 = current?.integration_algorithms?.ms1 || resultAlgorithm;
  const resultMs2 = current?.integration_algorithms?.ms2 || resultAlgorithm;
  const customMs1 = resultMs1 && resultMs1.id !== 'skyline';
  const customMs2 = resultMs2 && resultMs2.id !== 'skyline';
  const routeLabels = {...routes,
    ...(isLabelFreeResult ? {ms1: 'MS1 (M)', ms2_auto: 'MS2 (Top-N)'} : {}),
    ...(!isLabelFreeResult && customMs1 ? {ms1: resultMs1.name} : {}),
    ...(!isLabelFreeResult && customMs2 ? {ms2_auto: resultMs2.name} : {}),
  };
  const customColumns = isLabelFreeResult ? {protein_name: '名称', selection_rank: '碎片排名'} : {
    ...(customMs1 ? {ms1_ratio: 'MS1 试算 L/H'} : {}),
    ...(customMs2 ? {ms2_auto_ratio: 'MS2 试算 L/H'} : {}),
  };
  const showOxtTargets = oxtOptions;
  const hasCsvPreview = !!rtPath && !checking;
  const targetRows = !hasCsvPreview ? [] : showOxtTargets ? preview.oxt_targets : preview.targets;
  const rtError = hasCsvPreview && (preview.rt_error || (showOxtTargets && preview.oxt_rt_error));
  const showScheduleOnly = hasCsvPreview && !targetRows.length && !!preview.schedule.length;
  const targetColumns = showScheduleOnly
    ? ['external_id', 'description', 'peptide', 'mz', 'charge', 'rt', 'rt_window', 'acquisition_im_range']
    : labelFreeOptions
      ? ['target_id', 'protein_name', 'sequence', 'charge', 'mz', 'rt', 'im', 'rt_window', 'acquisition_im_range', 'mod_note']
      : ['protein_name', 'sequence', 'label', 'charge', 'mz', 'rt', 'im',
        ...(preview.schedule.length ? ['rt_window', 'acquisition_im_range'] : []),
        ...(showOxtTargets ? ['rt_source', 'precursor_use'] : ['calculated_mz', 'ionStatus'])];
  const canStart = ready && !running && !checking && !starting && preview.samples.length &&
    manualTemplate && preview.groups[0]?.choice === manualTemplate.id &&
    targetRows.length && !invalid && !rtError && (oxtOptions || !preview.target_error) && !invalidSettings;
  const preferredColumns = (isLabelFreeResult ? labelFreeColumns : isOxtResult ? oxtColumns : resultColumns)[resultMode] || [];
  const resultOrder = preferredColumns.filter(key => result.columns.includes(key));
  const orderedColumns = resultOrder.length ? [...resultOrder, ...result.columns.filter(key => !resultOrder.includes(key))]
    : preferredColumns;

  const action = async fn => {
    setError(''); setMessage('');
    try { return await fn(); }
    catch (e) { setError(e.message || String(e)); }
  };
  const exportReport = async (runId, version, update = null) => action(async () => {
    setExportingReport(true);
    try {
      const path = await call('export', runId, version, update?.revision || null);
      if (path) setMessage(`${version === 'updated' ? '更新后' : '初次积分'}报告已导出至 ` + path);
    } finally {
      setExportingReport(false);
    }
  });
  const chooseReportVersion = (mode = 'export') => action(async () => {
    const update = hasRatioPlot ? await call('integration_update', selected) : null;
    if (update) {
      setReportExport({id: selected, name: current.project_name || selected, update, mode});
    } else if (mode === 'folder') {
      await call('open_result', selected, 'folder', false, null);
    } else {
      await exportReport(selected, 'initial');
    }
  });
  const syncIntegrations = (project, replicate, chooseFile = false) => action(async () => {
    setUpdatingProject(project);
    try {
      const response = await call('refresh_integrations', selected, project, chooseFile, replicate);
      if (!response) return;
      setSavedUpdates(previous => ({...previous, [selected]: response.update}));
      const cache = response.peak_grid_cache || response.update?.peak_grid_cache;
      const cacheSummary = cache ? ` 已预生成 ${cache.ready}/${cache.total} 张峰形图缓存。` : '';
      if (response.changed) {
        setOriginalView(false);
        const unit = isLabelFreeResult ? '项' : '针';
        const plotTitle = isLabelFreeResult ? '面积图' : '比值图';
        setMessage(`已同步 ${response.update.level} 的 ${response.changed} ${unit}积分并生成新${plotTitle}。${cacheSummary}`);
      } else {
        const level = project.replaceAll('\\', '/').startsWith('ms2/') ? 'MS2' : 'MS1';
        setMessage(`已保存的 ${level} 工程中没有新的积分改动。${cacheSummary}`);
      }
    } finally {
      setUpdatingProject('');
    }
  });
  const refreshHistory = async id => {
    const history = await call('history');
    setHistory(history);
    setSelected(previous => history.some(h => h.id === id) ? id
      : history.some(h => h.id === previous) ? previous : history[0]?.id || '');
  };
  const deleteResult = target => action(async () => {
    setDeleteTarget(null);
    setDeleting(true);
    try {
      await call('delete_result', target.id, target.output_folder);
      setJob(previous => previous?.id === target.id ? null : previous);
      setSavedUpdates(previous => {
        const remaining = {...previous};
        delete remaining[target.id];
        return remaining;
      });
      await refreshHistory();
      setMessage('结果已移入回收站。');
    } finally {
      setDeleting(false);
    }
  });
  const navigate = (page, id) => {
    setPage(page);
    if (page === '结果' && ready) {
      setShowLog(true);
      action(() => refreshHistory(id));
    }
  };
  useEffect(() => {
    const listener = () => setReady(true);
    window.addEventListener('pywebviewready', listener);
    return () => window.removeEventListener('pywebviewready', listener);
  }, []);
  useEffect(() => {
    if (!ready) return;
    action(async () => {
      const state = await call('state');
      setTemplates(state.templates); setDefaults(state.defaults);
      setForm(state.defaults); setJob(state.job);
      setDefaultOutput(state.default_output_dir);
      setIntegrationAlgorithms(state.integration_algorithms);
      setIonRankLimits(state.ion_rank_limits || {});
    });
    call('skyline_info').then(info => {
      setSkylinePath(info.path);
      setSkylineInfo(info);
    }).catch(e => setSkylineInfo({path: '', version: '', error: e.message || String(e)}));
  }, [ready]);

  useEffect(() => {
    if (!ready) return;
    let live = true;
    setChecking(true);
    const timer = setTimeout(async () => {
      try {
        const next = await call('preview', paths, '', rtPath, manualTemplate?.id || '');
        if (live) { setPreview(next); setError(''); }
      } catch (e) {
        if (live) { setPreview(emptyPreview); setError(e.message || String(e)); }
      } finally {
        if (live) setChecking(false);
      }
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [ready, pathsText, rtPath, templates, manualTemplate]);
  useEffect(() => {
    if (!ready || !job?.id) return;
    let live = true;
    let timer;
    async function poll() {
      try {
        const next = await call('status');
        const log = await call('log', job.id);
        if (!live || next?.id !== job.id) return;
        setJob(next); setLogs(log);
        if (next.status === 'running') timer = setTimeout(poll, 600);
        else if (page === '结果') await refreshHistory(next.id);
      } catch (e) {
        if (live) setError(e.message || String(e));
      }
    }
    poll();
    return () => { live = false; clearTimeout(timer); };
  }, [ready, job?.id, page]);

  useEffect(() => {
    setOffset(0);
  }, [selected, resultMode, useUpdated]);
  useEffect(() => {
    setOriginalView(false);
  }, [selected]);
  useEffect(() => {
    if (!ready || page !== '结果' || !selected || !isLabelFreeResult || current?.status !== 'complete') {
      setRunTargets([]);
      setTargetsLoadedFor('');
      setPlotTarget('');
      setPeakTarget('');
      return;
    }
    let active = true;
    setTargetsLoadedFor('');
    call('run_targets', selected, useUpdated, useUpdated ? integrationUpdate.revision : null).then(list => {
      if (!active) return;
      const items = Array.isArray(list) ? list : [];
      setRunTargets(items);
      setPlotTarget(previous => items.some(t => t.target_id === previous) ? previous : '');
      setPeakTarget(previous => items.some(t => t.target_id === previous) ? previous
        : items.length > 1 && (current.quant_rows || 0) > 48 ? items.find(t => t.ms1_visible !== false)?.target_id || '' : '');
      setTargetsLoadedFor(targetVersion);
    }).catch(e => {
      if (active) {
        setRunTargets([]);
        setTargetsLoadedFor(targetVersion);
        setError(e.message || String(e));
      }
    });
    return () => { active = false; };
  }, [ready, page, selected, isLabelFreeResult, current?.status, current?.quant_rows, targetVersion]);
  useEffect(() => {
    if (!ready || page !== '结果' || !hasRatioPlot || current?.status !== 'complete') return;
    let active = true;
    call('integration_update', selected)
      .then(update => {
        if (active) setSavedUpdates(previous => Object.hasOwn(previous, selected) ? previous
          : {...previous, [selected]: update});
      }).catch(e => { if (active) setError(e.message || String(e)); });
    return () => { active = false; };
  }, [ready, page, selected, hasRatioPlot, current?.status]);
  useEffect(() => {
    if (!ready || page !== '结果' || !selected) return;
    let live = true;
    setHistoryLog('');
    call('log', selected).then(log => { if (live) setHistoryLog(log); })
      .catch(e => { if (live) setError(e.message || String(e)); });
    return () => { live = false; };
  }, [ready, page, selected, current?.status]);
  useEffect(() => {
    let live = true;
    if (!current || current.status !== 'complete' || resultMode === 'plot' || resultMode === 'peaks') return;
    setResult({rows: [], columns: [], more: false});
    call('table', selected, resultMode, offset, useUpdated).then(data => { if (live) setResult(data); })
      .catch(e => { if (live) setError(e.message || String(e)); });
    return () => { live = false; };
  }, [selected, resultMode, offset, current?.status, useUpdated, useUpdated && integrationUpdate?.revision]);

  const pick = (kind, setter) => action(async () => {
    const found = await call('pick', kind);
    if (found.length) setter(kind === 'samples' ? [...new Set([...paths, ...found])].join('\n') : found[0]);
  });
  const field = (key, value) => setForm(previous => ({...previous, [key]: value}));
  const cancelTemplateEdit = () => {
    setEditingTemplateId('');
    setTemplateForm(null);
    setForm(defaults);
  };
  const useTemplate = template => {
    setEditingTemplateId('');
    setTemplateForm(null);
    setForm({...template, sky: template.template_sky, version: '', library: template.verified_csv});
    setMessage('已复制参数。请填写新的版本号。');
  };
  const editTemplate = template => {
    setEditingTemplateId(template.id);
    setTemplateForm(template.workflow === 'oxt' || template.workflow === 'label_free' ? quantitationForm(template) : null);
    setForm({...template, sky: template.template_sky, library: template.verified_csv});
    setMessage(''); setError('');
  };
  const saveTemplate = event => {
    event.preventDefault();
    return action(async () => {
      setSaving(true);
      try {
        if (editingTemplate) {
          const fields = editingDual ? quantitationPayload(editingTemplate, templateForm) : form;
          const saved = await call('update_template', editingTemplate.id, fields);
          setTemplates(previous => previous.map(item => item.id === saved.id ? saved : item));
          setTaskPreset(previous => {
            if (previous.templateId !== saved.id || previous.file) return previous;
            if (JSON.stringify(previous.form) !== JSON.stringify(quantitationForm(editingTemplate))) return previous;
            return {...previous, form: quantitationForm(saved)};
          });
          setMessage(`已保存 ${saved.name} v${saved.version} 的模板参数。`);
        } else {
          await call('add_template', form);
          setTemplates((await call('state')).templates);
          setMessage('模板版本已保存。');
        }
        cancelTemplateEdit();
      } finally {
        setSaving(false);
      }
    });
  };
  const loadPreset = (templateId, settings, name = '') => {
    const template = templates.find(item => item.id === templateId);
    setTaskPreset({templateId, file: name, form: quantitationForm(template, settings)});
  };
  const changeTaskForm = change => setTaskPreset(previous => ({...previous, form: change(previous.form)}));
  const importPreset = () => action(async () => {
    const file = await call('import_preset');
    if (file) loadPreset(file.settings.template_id, file.settings, file.name);
  });
  const deleteTemplate = () => action(async () => {
    const template = templateToDelete;
    setTemplateToDelete(null);
    setDeleting(true);
    try {
      await call('delete_template', template.id);
      setTemplates(previous => previous.filter(t => t.id !== template.id));
      if (manualTemplateId === template.id) loadPreset('');
      if (editingTemplateId === template.id) cancelTemplateEdit();
      setMessage(`已删除模板 ${template.name} v${template.version}。`);
    } finally {
      setDeleting(false);
    }
  });
  const savePreset = () => action(async () => {
    const path = await call('save_preset', quantitationPayload(manualTemplate, taskForm));
    if (path) setMessage('定量预设已保存至 ' + path);
  });
  const start = () => action(async () => {
    setStarting(true);
    try {
      const output = outputDirectory.trim().replace(/^"(.*)"$/, '$1');
      const options = quantitationPayload(manualTemplate, taskForm);
      const next = await call('start', paths, '', manualTemplate.id, output,
        options.algorithms, rtPath, options.ion_ranks, options.ms1_extraction, options.ms2_ppm,
        null, options.ms2_extraction, options.ion_mobility, options.qc,
        options.integrate_all, options.rt_filter, projectName.trim());
      setLogs(''); setJob(next); setShowLog(true);
    }
    finally { setStarting(false); }
  });
  const saveSkyline = () => action(async () => {
    setSavingSkyline(true);
    try {
      const info = await call('set_skyline', skylinePath.trim());
      setSkylinePath(info.path);
      setSkylineInfo(info);
      if (info.version) setMessage('Skyline 路径已保存，版本已更新。');
    } finally {
      setSavingSkyline(false);
    }
  });

  return <div className="shell">
    {reportExport && <ReportVersionDialog project={reportExport.name} update={reportExport.update} mode={reportExport.mode}
      cancel={() => setReportExport(null)} selectVersion={version => {
        const {id, update, mode} = reportExport;
        setReportExport(null);
        if (mode === 'folder') {
          action(() => call('open_result', id, 'folder', version === 'updated', version === 'updated' ? update.revision : null));
        } else {
          exportReport(id, version, update);
        }
      }} />}
    {historyOpen && <IntegrationHistory id={historyOpen.id} isLabelFree={historyOpen.isLabelFree}
      close={() => setHistoryOpen(null)} onChanged={(update, removed) => {
        setSavedUpdates(previous => ({...previous, [historyOpen.id]: update}));
        setOriginalView(false); setMessage(`已删除 ${removed} 项积分修改并更新结果。`);
      }} />}
    {deleteTarget && <DeleteDialog title="删除这次运行结果？" item={deleteTarget.output_folder}
      description="此结果目录和对应的 Skyline 查看副本将移入回收站。" confirmLabel="移入回收站"
      cancel={() => setDeleteTarget(null)} confirm={() => deleteResult(deleteTarget)} />}
    {templateToDelete && <DeleteDialog title="删除这个模板版本？"
      item={`${templateToDelete.name} v${templateToDelete.version}`}
      description="引用此版本的定量预设将无法载入。历史任务仍可查看。"
      confirmLabel="删除模板" cancel={() => setTemplateToDelete(null)} confirm={deleteTemplate} />}
    <header className="workspace-header">
      <nav className="workspace-tabs" aria-label="主导航">
        {pages.map(label => <button key={label} onClick={() => navigate(label)}
          aria-current={page === label ? 'page' : undefined}>{label}</button>)}
      </nav>
    </header>
    {(error || message) && <div className={'notification' + (error ? ' error' : '')} role={error ? 'alert' : 'status'}>
      <span>{error || message}</span>
      <button type="button" aria-label="关闭提示" onClick={() => { setError(''); setMessage(''); }}>×</button>
    </div>}
    <main className={'workspace ' + (page === '参数模板' ? 'settings-workspace' : '')} aria-label={page}>
      {page === '新建任务' && <>
        <div className="data-panes">
          <Pane title="输入文件" className="input-pane">
            <div className="pane-body">
              <div className="mode-row">
                <span>分析模式</span>
                <div className="mode-switcher" role="group" aria-label="定量分析模式">
                  <button type="button" disabled={controlsDisabled}
                    aria-pressed={Boolean(manualTemplate && manualTemplate.workflow !== 'label_free')}
                    onClick={() => {
                      const oxtTpl = templates.find(t => t.workflow === 'oxt' && t.enabled !== false)
                        || templates.find(t => t.workflow !== 'label_free' && t.enabled !== false);
                      if (oxtTpl) loadPreset(oxtTpl.id);
                    }}>重标模式（输出轻/重比值）</button>
                  <button type="button" disabled={controlsDisabled}
                    aria-pressed={Boolean(labelFreeOptions)}
                    onClick={() => {
                      const lfTpl = templates.find(t => t.workflow === 'label_free' && t.enabled !== false);
                      if (lfTpl) loadPreset(lfTpl.id);
                    }}>无重标模式（直接输出面积）</button>
                </div>
              </div>
              <div className="preset-row">
                <label htmlFor="task-preset">载入预设</label>
                <select id="task-preset" value={manualTemplate && presetFile ? 'file:' + manualTemplate.id : manualTemplate?.id || ''}
                  disabled={controlsDisabled} onChange={e => loadPreset(e.target.value)}>
                  <option value="">请选择预设</option>
                  {manualTemplate && presetFile && <option value={'file:' + manualTemplate.id}>
                    {presetFile} · {manualTemplate.name} v{manualTemplate.version}
                  </option>}
                  {templates.filter(t => t.enabled !== false).map(t =>
                    <option key={t.id} value={t.id}>{t.name} v{t.version}</option>)}
                </select>
                <button type="button" onClick={importPreset} disabled={controlsDisabled}>从文件导入…</button>
              </div>
              <div className="mode-row">
                <label htmlFor="project-name">项目名称（可选）</label>
                <input id="project-name" type="text" maxLength={100} value={projectName}
                  onChange={event => setProjectName(event.target.value)} placeholder="例如 CSF · PRM 验证批次"
                  disabled={!ready || running || starting} />
              </div>
              <PathField name="Bruker .d 文件夹" value={pathsText} change={setPaths}
                pick={() => pick('samples', setPaths)} multi disabled={!ready || running || starting} />
              <PathField name="采集预设 CSV" value={rtSchedule} change={setRtSchedule}
                pick={() => pick('targets', setRtSchedule)}
                placeholder={labelFreeOptions
                  ? '选择靶标 CSV / TSV（自动识别 M/Z、Charge、RT、Gene/Protein、Peptide/Description 等常见列名）'
                  : '选择含 Peptide / Sequence 列的采集预设 CSV / TSV'}
                disabled={!ready || running || starting} />
              {rtError && <p className="pane-alert error" role="alert">{rtError}</p>}
              {showOxtTargets && <p className="muted">此预设要求 CSV 包含 OXT 一价轻、重标前体。其他无重标肽段请切换「无重标模式」。</p>}
              {labelFreeOptions && <p className="muted">无重标模式：直接输出 MS1（固定 M 峰）与 MS2（批次一致 Top-N 碎片）扣背景净峰面积，不计算比值；自动识别单 M 氧化 (+15.9949 Da)。</p>}
              <PathField name="结果输出文件夹" value={outputDirectory} change={setOutputDirectory}
                placeholder={defaultOutput} pick={() => pick('output', setOutputDirectory)}
                disabled={!ready || running || starting} />
              <details className="task-options">
                <summary>定量设置</summary>
                <QuantitationFields template={manualTemplate} form={taskForm} change={changeTaskForm}
                  integrationAlgorithms={integrationAlgorithms} ionRankLimits={ionRankLimits}
                  hasSchedule={!!preview.schedule.length} disabled={controlsDisabled} />
                <button type="button" onClick={savePreset}
                  disabled={controlsDisabled || !manualTemplate || invalidSettings}>另存为预设…</button>
              </details>
              {invalidSettings && <p className="error" role="alert">请检查定量设置中的数值：提取参数和误差/RT 阈值须大于零，dotp 须在 (0, 1] 内，计数须为有效整数。</p>}
            </div>
            <div className="command-bar">
              <button className="primary" type="button" onClick={start} disabled={!canStart}>
                <span className="play" aria-hidden="true" />开始批量定量
              </button>
              <button type="button" disabled={running || starting || (!projectName && !pathsText && !rtSchedule && !outputDirectory)}
                onClick={() => { setProjectName(''); setPaths(''); setRtSchedule(''); setOutputDirectory(''); setError(''); }}>清空输入</button>
              {checking && <span className="muted" role="status">正在检查输入…</span>}
            </div>
          </Pane>
          <Pane title="样品列表" detail={preview.samples.length + ' 针'} className="sample-pane">
            {invalid && <div className="pane-alert error" role="alert">
              {preview.samples.filter(s => s.missing.length || s.error).map(s =>
                <div key={s.path}>{s.name} · {s.error || ('缺失 ' + s.missing.join('、'))}</div>)}
            </div>}
            <Table rows={preview.samples.map(s => ({...s, sample: s.name,
              status: s.error || (s.missing.length ? '缺失 ' + s.missing.join('、') : '齐全'),
              scan_range: s.scan_min == null ? '' : s.scan_min + '–' + s.scan_max}))}
              columns={['sample', 'status', 'instrument', 'mode', 'scan_range', 'lc_method', 'path']}
              empty="请选择 Bruker .d 文件夹。" />
          </Pane>
          <Pane title={showScheduleOnly ? '采集预设预览' : '靶标列表'}
            detail={showScheduleOnly ? `${preview.schedule.length} 个前体`
              : (showOxtTargets && targetRows.length ? 1 : new Set(targetRows.map(t => t.sequence)).size) + ' 条肽段 / ' + targetRows.length + ' 个前体'}
            className="fill-pane">
            {!showOxtTargets && hasCsvPreview && preview.target_error && <div role="alert" className="pane-alert error">{preview.target_error}</div>}
            <Table rows={(showScheduleOnly ? preview.schedule : targetRows).map(t => ({
              ...t, rt_window: rtPreview(t),
              mz: t.acquisition_mz ?? t.mz,
              acquisition_im_range: t.acquisition_im_range?.join('–') || '—',
              rt_source: t.rt_source || (t.rt != null ? '模板' : '—'),
              precursor_use: t.charge === 1 ? '定量' : '诊断',
              ionStatus: t.products?.length ? t.products.length + ' 个指定碎片' : '按模板选取',
            }))}
              columns={targetColumns}
              columnLabels={showScheduleOnly ? {external_id: 'External ID', description: 'Description'} : {}}
              empty={manualTemplate ? '载入采集预设 CSV 后显示靶标。' : '请先载入预设。'} />
          </Pane>
        </div>
        <aside className="inspector" aria-label="采集与运行">
          <RunPanel job={job} analysisPercent={analysisPercent} cancel={() => action(() => call('cancel'))}
            results={() => navigate('结果', job.id)} />
          {oxtOptions && preview.oxt_settings && <OxtRunSettings settings={preview.oxt_settings} template={manualTemplate}
            targets={targetRows} algorithms={activeAlgorithmIds} ms1Ext={ms1Ext} ms2Ext={ms2Ext}
            imFilter={imFilter} integrateAll={integrateAll} rtFilter={rtFilter} qcPayload={qcPayload}
            ionRanks={ionRanks} rtError={rtError} />}
          {labelFreeOptions && preview.label_free_settings && <LabelFreeRunSettings settings={preview.label_free_settings}
            template={manualTemplate} targets={targetRows} algorithms={activeAlgorithmIds} ms1Ext={ms1Ext}
            ms2Ext={ms2Ext} imFilter={imFilter} integrateAll={integrateAll} rtFilter={rtFilter}
            qcPayload={qcPayload} ionRanks={ionRanks} />}
          {manualTemplate && !manualTemplate.workflow && <Pane title="本次定量核对">
            <div className="pane-body">
              <MethodExtraction template={manualTemplate} ms2Ext={ms2Ext} imFilter={imFilter}
                integrateAll={integrateAll} rtFilter={rtFilter} qcPayload={qcPayload}
                scheduledWidths={preview.targets.some(t => t.rt_width != null)} />
            </div>
          </Pane>}
        </aside>
      </>}
      {page === '参数模板' && <>
        <Pane title="本机 Skyline" className="runtime-pane">
          <div className="pane-body">
            <div className="runtime-path">
              <PathField name="SkylineCmd.exe" value={skylinePath} change={setSkylinePath}
                pick={() => pick('skyline', setSkylinePath)} disabled={!skylineInfo || savingSkyline || running} />
              <button type="button" disabled={!skylineInfo || savingSkyline || running} onClick={saveSkyline}>
                {savingSkyline ? '正在检查…' : '检查并保存路径'}
              </button>
            </div>
            <dl className="runtime-version">
              <dt>已配置版本</dt>
              <dd className={skylineInfo?.error ? 'error' : undefined}>
                {skylineVersion || skylineInfo?.error || skylineStatus}
              </dd>
            </dl>
          </div>
        </Pane>
        <div className="settings-panes">
          <Pane title="已保存模板" detail={templates.length + ' 个版本'} className="template-library">
            <div className="template-list">{ready && !templates.length && <p className="empty">暂无已保存模板。</p>}
            {templates.map(t => <details key={t.id}>
              <summary>
                <strong>{t.name}</strong>
                <span>v{t.version} · {t.instrument}{t.enabled === false ? ' · 已停用' : ''}</span>
              </summary>
              <div className="pane-body">
                <dl className="properties">
                  {templateFields.slice(0, (t.workflow === 'oxt' || t.workflow === 'label_free') ? 2 : 3).flatMap(([, keys]) => keys)
                    .filter(key => key !== 'name' && key !== 'version')
                    .map(key => <div key={key}><dt>{labels[key]}</dt><dd>{t[key] || '—'}</dd></div>)}
                  {(t.workflow === 'oxt' || t.workflow === 'label_free')
                    ? <OxtTemplateParameters template={t} algorithms={integrationAlgorithms} /> : <>
                    <div><dt>共同积分</dt><dd>{integrateAllLabel(t.integrate_all ?? true)}</dd></div>
                    <div><dt>已验证离子对</dt><dd>{t.has_library ? '已附加' : '—'}</dd></div>
                    <div><dt>来源项目</dt><dd>{t.source_sky}</dd></div>
                  </>}
                </dl>
                <div className="inline-actions">
                  <button type="button" disabled={saving || deleting} onClick={() => editTemplate(t)}>编辑模板</button>
                  {!t.workflow && <button type="button" disabled={saving || deleting}
                    onClick={() => useTemplate(t)}>复制为新版本</button>}
                  <button type="button" disabled={saving || deleting} onClick={() => action(async () => {
                    await call('set_template_enabled', t.id, t.enabled === false);
                    setTemplates((await call('state')).templates);
                  })}>{t.enabled === false ? '启用模板' : '停用模板'}</button>
                  <button type="button" className="danger" disabled={saving || deleting || (running && job.template_ids?.includes(t.id))}
                    onClick={() => setTemplateToDelete(t)}>删除模板…</button>
                </div>
              </div>
            </details>)}</div>
          </Pane>
          <Pane title={editingTemplate ? '编辑模板' : '新建模板版本'} className="template-edit"
            detail={editingTemplate && `${editingTemplate.name} v${editingTemplate.version}`}>
            <form onSubmit={saveTemplate}>
              <div className="pane-body form-body">
                {editingDual ? <>
                  <QuantitationFields template={editingTemplate} form={templateForm} change={setTemplateForm}
                    integrationAlgorithms={integrationAlgorithms} ionRankLimits={ionRankLimits} disabled={saving} />
                  {invalidTemplate && <p className="error" role="alert">请检查标出的定量参数。</p>}
                </> : <>
                  <PathField name="来源 .sky" value={form.sky || ''} change={v => field('sky', v)}
                    pick={() => pick('template', v => field('sky', v))} disabled={saving} />
                  <PathField name="已验证离子对 CSV（可选）" value={form.library || ''} change={v => field('library', v)}
                    pick={() => pick('library', v => field('library', v))} disabled={saving} />
                  {templateFields.map(([title, keys]) => <fieldset key={title}>
                    <legend>{title}</legend>
                    <div className="form-grid">{keys.map(key => <label key={key}>
                      <span>{labels[key]}</span>
                      {key === 'analyzer' ? <select value={form[key] || 'tof'} disabled={saving}
                        onChange={e => field(key, e.target.value)}>
                        <option value="tof">TOF</option><option value="centroided">Centroided</option>
                      </select> : <input value={form[key] ?? ''} readOnly={key === 'mode'} disabled={saving}
                        required={!['lc_method','ms_method'].includes(key)} type={numberKeys.has(key) ? 'number' : 'text'}
                        step="any" onChange={e => field(key, e.target.value)} />}
                    </label>)}</div>
                  </fieldset>)}
                  <label className="task-option-field"><span>全离子对共同积分</span>
                    <select value={String(form.integrate_all ?? true)} disabled={saving}
                      onChange={e => field('integrate_all', e.target.value === 'true')}>
                      <option value="true">开启（Integrate All）</option>
                      <option value="false">关闭</option>
                    </select>
                  </label>
                </>}
              </div>
              <div className="command-bar">
                <button className="primary" type="submit"
                  disabled={!ready || saving || (editingDual ? invalidTemplate : !form.sky)}>
                  {saving ? '正在保存…' : editingTemplate ? '保存模板' : '保存新版本'}
                </button>
                {editingTemplate && <button type="button" disabled={saving} onClick={cancelTemplateEdit}>取消编辑</button>}
              </div>
            </form>
          </Pane>
        </div>
      </>}
      {page === '结果' && <>
        <div className="data-panes">
          <Pane title="历史任务" className="history-pane">
            <div className="command-bar">
              <label className="history-selector"><span>选择运行</span>
                <select value={selected} onChange={e => setSelected(e.target.value)} disabled={!history.length}>
                  {!history.length && <option value="">暂无运行记录</option>}
                  {history.map(h => <option key={h.id} value={h.id}>
                    {h.project_name ? `${h.project_name} · ` : ''}{h.id} · {statuses[h.status]}{h.status !== 'unavailable' && ` · ${h.completed}/${h.total} 针`}
                  </option>)}
                </select>
              </label>
              <button type="button" disabled={!current || deleting || !!updatingProject}
                onClick={() => chooseReportVersion('folder')}>打开结果目录</button>
              {hasRatioPlot && <button type="button" disabled={current.status !== 'complete' || deleting || !!updatingProject}
                onClick={() => setHistoryOpen({id: selected, isLabelFree: isLabelFreeResult})}>更新历史…</button>}
              <button type="button" disabled={!canDelete || deleting || !!updatingProject}
                onClick={() => setDeleteTarget(current)}>{deleting ? '正在删除…' : '删除结果…'}</button>
              <button type="button" disabled={current?.status !== 'complete' || deleting || !!updatingProject || exportingReport}
                onClick={() => chooseReportVersion('export')}>{exportingReport ? '正在导出…' : '导出报告…'}</button>
              {hasRatioPlot && <button type="button" disabled={current.status !== 'complete' || deleting}
                onClick={() => action(async () => {
                  const targetArg = isLabelFreeResult && resultMode === 'plot' ? (activeAreaTarget || null) : null;
                  const path = await call('export_ratio_plot', selected, !!integrationUpdate && (resultMode !== 'plot' || useUpdated), targetArg);
                  if (path) setMessage(`${isLabelFreeResult ? '面积图' : '比值图'}已导出至 ` + path);
                })}>导出{isLabelFreeResult ? '面积图' : '比值图'}…</button>}
              {hasRatioPlot && <button type="button" disabled={current.status !== 'complete' || deleting}
                onClick={() => action(async () => {
                  const targetArg = isLabelFreeResult && resultMode === 'peaks' ? (activePeakTarget || null) : null;
                  const path = await call('export_peak_grid', selected, peakGridLevel, !!integrationUpdate && (resultMode !== 'peaks' || useUpdated), targetArg);
                  if (path) setMessage(`${peakGridLevel.toUpperCase()} 积分峰形图已导出至 ` + path);
                })}>导出峰形图…</button>}
            </div>
            {current?.error && <div className="pane-alert error" role="alert">{current.error}</div>}
            {current?.ratio_plot_error && <div className="pane-alert warning" role="status">
              {isLabelFreeResult ? '面积图' : '比值图'}生成失败。{current.ratio_plot_error}
            </div>}
          </Pane>
          <section className="pane fill-pane results-pane" aria-label="定量结果">
            <div className="grid-tabs" role="tablist" aria-label="结果视图">
              {(isLabelFreeResult ? [['quant', '峰面积汇总'], ['fragments', '离子峰面积'], ['plot', '面积图'], ['peaks', '积分峰形图']]
                : isOxtResult ? [['quant', '轻/重比值'], ['fragments', '离子峰面积'], ['plot', '比值图'], ['peaks', '积分峰形图']]
                : [['quant', '前体定量'], ['fragments', '碎片峰面积']]).map(([key, label]) =>
                <button key={key} id={'result-tab-' + key} role="tab" aria-selected={resultMode === key}
                  aria-controls="result-grid" onClick={() => setResultMode(key)}>{label}</button>)}
            </div>
            <div className="result-grid" id="result-grid" role="tabpanel" aria-labelledby={'result-tab-' + resultMode}>
              {integrationUpdate && <div className="command-bar revision-view"
                role="group" aria-label="积分版本">
                <button type="button" aria-pressed={originalView} onClick={() => setOriginalView(true)}>初次积分</button>
                <button type="button" aria-pressed={!originalView} onClick={() => setOriginalView(false)}>更新后</button>
              </div>}
              {resultMode === 'plot' || resultMode === 'peaks' ? <RatioPlot
                key={`${selected}-${resultMode}-${useUpdated ? integrationUpdate.revision : 'initial'}`}
                id={selected} status={current.status} updated={useUpdated} isLabelFree={isLabelFreeResult}
                kind={resultMode} peakLevel={peakGridLevel} onChangePeakLevel={setPeakGridLevel}
                targets={resultMode === 'peaks' ? visiblePeakTargets : visibleAreaTargets}
                targetId={resultMode === 'peaks' ? activePeakTarget : activeAreaTarget}
                onChangeTarget={resultMode === 'peaks' ? setPeakTarget : setPlotTarget}
                waitingTargets={isLabelFreeResult && current.status === 'complete' && targetsLoadedFor !== targetVersion}
                onExportPlot={() => action(async () => {
                  if (resultMode === 'peaks') {
                    const path = await call('export_peak_grid', selected, peakGridLevel, useUpdated, activePeakTarget || null);
                    if (path) setMessage(`${peakGridLevel.toUpperCase()} 积分峰形图已导出至 ` + path);
                  } else {
                    const path = await call('export_ratio_plot', selected, useUpdated, isLabelFreeResult ? (activeAreaTarget || null) : null);
                    if (path) setMessage(`${isLabelFreeResult ? '面积图' : '比值图'}已导出至 ` + path);
                  }
                })}
                revision={useUpdated ? integrationUpdate.revision : null} /> : <>
                <Table rows={current?.status === 'complete' ? result.rows : []} columns={orderedColumns}
                  columnLabels={customColumns} routeLabels={routeLabels}
                  empty={current?.status === 'complete' ? '正在读取结果…' : '此运行暂无定量结果。'} />
                {current?.status === 'complete' && <div className="command-bar pagination">
                  <span>{result.total ?? (resultMode === 'quant' ? current.quant_rows : current.fragment_rows)} 行</span>
                  <button type="button" disabled={offset === 0} onClick={() => setOffset(offset - 100)}>上一页</button>
                  <span>第 {offset / 100 + 1} 页</span>
                  <button type="button" disabled={!result.more} onClick={() => setOffset(offset + 100)}>下一页</button>
                </div>}
              </>}
              {hasRatioPlot && current?.status === 'complete' && resultMode === 'quant' &&
                <IntegrationComparison update={integrationUpdate} isLabelFree={isLabelFreeResult} showPlot={() => {
                  setOriginalView(false);
                  setResultMode('plot');
                }} />}
            </div>
          </section>
        </div>
        <aside className="inspector" aria-label="运行详情">
          <Pane title="运行详情">
            {current ? <div className="pane-body">
              <dl className="properties">
                {current.project_name && <div><dt>项目名称</dt><dd>{current.project_name}</dd></div>}
                <div><dt>运行编号</dt><dd>{current.id}</dd></div>
                <div><dt>分析模式</dt><dd>{isLabelFreeResult ? '无重标（直接输出面积）' : isOxtResult ? '重标（轻/重比值）' : '通用 MS2'}</dd></div>
                <div><dt>状态</dt><dd>{statuses[current.status]}</dd></div>
                {current.status !== 'unavailable' &&
                  <div><dt>已导入</dt><dd>{current.completed} / {current.total} 针</dd></div>}
                {current.target_count != null && <div><dt>目标前体</dt><dd>{current.target_count} 个</dd></div>}
                <div><dt>阶段</dt><dd>{current.stage}</dd></div>
                {peakCache && <div><dt>峰形图缓存</dt><dd>{peakCache.ready} / {peakCache.total} 张{peakCache.errors?.length ? ` · ${peakCache.errors.length} 张待补齐` : ' · 已就绪'}</dd></div>}
                <IntegrationMethods run={current} />
                {hasRatioPlot && resultQuantitation && ionLevels.map(([level, type]) => <div key={level}>
                  <dt>{level.toUpperCase()} 定量{type}</dt><dd>{ionSelectionLabel(level, resultQuantitation, current.workflow)}</dd>
                </div>)}
                {hasRatioPlot && current.quantitation && <div><dt>MS1 色谱提取</dt>
                  <dd>{extractionSpecLabel(current.quantitation.ms1_extraction, templateDefaults(current.projects?.[0]?.template)?.ms1 || {mass_analyzer: 'centroided', res: 10})}</dd></div>}
                {(current.quantitation?.ms2_extraction || current.quantitation?.ms2_ppm != null) && <div><dt>MS2 色谱提取</dt>
                  <dd>{current.quantitation.ms2_extraction
                    ? extractionSpecLabel(current.quantitation.ms2_extraction, templateDefaults(current.projects?.[0]?.template)?.ms2)
                    : `Centroided ${current.quantitation.ms2_ppm} ppm`}</dd></div>}
                {current.quantitation?.integrate_all != null && <div><dt>共同积分</dt>
                  <dd>{integrateAllLabel(current.quantitation.integrate_all)}</dd></div>}
                {current.quantitation?.rt_filter && <div><dt>提取 RT 范围</dt>
                  <dd>{rtFilterLabel(current.quantitation.rt_filter, {
                    template: current.projects?.[0]?.template,
                    hasSchedule: !!current.rt_file,
                  })}</dd></div>}
                {current.quantitation?.ion_mobility && <div><dt>离子淌度过滤</dt>
                  <dd>{imFilterLabel(current.quantitation.ion_mobility, templateDefaults(current.projects?.[0]?.template)?.im)}</dd></div>}
                {current.quantitation?.qc && <div><dt>质控阈值</dt>
                  <dd>{qcSummaryText(current.quantitation.qc, {isOxt: isOxtResult, algorithmId: resultMs1?.id})}</dd></div>}
                {current.rt_file && <div><dt>采集预设</dt><dd>{current.rt_file}</dd></div>}
                {current.rt_search_window && <div><dt>RT 搜峰范围</dt>
                  <dd>{rtInterval(...current.rt_search_window)} min</dd></div>}
                {current.output_folder && <div><dt>结果目录</dt><dd>{current.output_folder}</dd></div>}
                {current.skyline_version && <div><dt>Skyline</dt><dd>{current.skyline_version}</dd></div>}
              </dl>
            </div> : <p className="empty">请选择一条运行记录。</p>}
          </Pane>
          <Pane title="Skyline 工程">
            {!current?.projects.length && <p className="empty">暂无工程。</p>}
            {current?.projects.map(project => <SkylineProject key={`${selected}/${project.path}`} id={selected}
              project={project} showSelected={hasRatioPlot && current.status === 'complete'} openGeneric={!hasRatioPlot}
              isLabelFree={isLabelFreeResult}
              revision={integrationUpdate?.revision} action={action} sync={syncIntegrations} updating={updatingProject} />)}
          </Pane>
          {running && <RunPanel job={job} analysisPercent={analysisPercent} cancel={() => action(() => call('cancel'))}
            results={() => navigate('结果', job.id)} />}
        </aside>
      </>}
    </main>
    <LogDock open={showLog} setOpen={setShowLog} log={activeLog}
      live={running && (page !== '结果' || current?.id === job?.id)} />
    <footer className="status-bar" aria-label="工作台状态">
      <span className={skylineVersion ? 'engine connected' : 'engine'} title={skylineVersion || skylineInfo?.error}>
        <span>{ready ? skylineStatus : '正在连接桌面服务…'}</span>
      </span>
      <div className="status-actions">
        {job && <span>{analysisPercent}%</span>}
        <span>{job ? statuses[job.status] + ' · ' + job.completed + '/' + job.total + ' 针' : '空闲'}</span>
        {running && page === '参数模板' &&
          <button type="button" onClick={() => action(() => call('cancel'))}>取消运行</button>}
        <span className="app-version">PRM-PASS v{version}</span>
      </div>
    </footer>
    <progress className="task-progress" max={100} value={analysisPercent} aria-label="整体任务进度"
      aria-valuetext={`${analysisPercent}%${job?.stage ? ' · ' + job.stage : ''}`} />
  </div>;
}

const root = document.getElementById('root');
createRoot(root).render(<App />);

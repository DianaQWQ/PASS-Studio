import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {version} from '../package.json';
import './style.css';

const labels = {
  name: '模板名称', version: '版本', instrument: '仪器型号', mode: '采集模式', lc_method: 'LC 方法',
  ms_method: 'MS 方法', scan_min: '采集 m/z 下限', scan_max: '采集 m/z 上限',
  product_min: 'MS2 m/z 下限', product_max: 'MS2 m/z 上限', q1_tolerance: 'Q1 容差 (Da)',
  analyzer: 'MS2 提取模式', resolution: 'MS2 分辨率 / ppm', rt_width: 'RT 窗宽 (min)',
  im_width: '淌度窗宽 (1/K0)', sky: '来源 .sky', library: '已验证离子对 CSV',
  sequence: '修饰肽序列', charge: '电荷', mz: 'Q1 m/z', calculated_mz: '理论 m/z',
  rt: '预期 RT (min)', im: '1/K0', external_id: '靶标 ID', sample: '样品', replicate: 'Replicate',
  precursor_mz: 'Q1 m/z', expected_rt: '预期 RT (min)', inverse_k0: '1/K0', template: '模板',
  template_version: '模板版本', ms2_area: 'MS2 峰面积和', detected_fragments: '检出数',
  total_fragments: '碎片数', qc: '质控', fragment: '碎片', product_mz: 'Q3 m/z',
  product_charge: 'Q3 电荷', source: '离子对来源', area: '峰面积', observed_rt: '峰顶 RT (min)',
  start_rt: '起始 RT (min)', end_rt: '结束 RT (min)', mass_error_ppm: '质量误差 (ppm)', truncated: '截断',
  path: '原始 .d', status: '文件检查', ionStatus: '离子对', scan_range: '采集 m/z',
  label: '轻/重标', route: '计算来源', quantitative: '定量离子', boundary_source: '积分来源',
  points_across: '采样点数', ms1_ratio: 'MS1 自动 L/H', ms2_auto_ratio: 'MS2 自动 L/H',
  ms1_integration_status: 'MS1 积分质控', ms2_integration_status: 'MS2 积分质控',
  ms1_screened_ratio: 'MS1 筛查通过 L/H', ms2_screened_ratio: 'MS2 筛查通过 L/H',
  ms1_selected_ions: 'MS1 入选同位素', ms2_selected_ions: 'MS2 入选碎片', selection_rank: '重标面积排名', description: '说明',
  rt_window: '采集 RT 窗口 (min)', rt_source: 'RT 来源', rt_start: '搜峰起点 (min)', rt_end: '搜峰终点 (min)',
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
  'area', 'observed_rt', 'expected_rt', 'inverse_k0', 'start_rt', 'end_rt', 'rt_start', 'rt_end', 'mass_error_ppm']);
const resultColumns = {
  quant: ['sample', 'sequence', 'charge', 'precursor_mz', 'ms2_area', 'detected_fragments', 'total_fragments', 'qc'],
  fragments: ['sample', 'sequence', 'charge', 'precursor_mz', 'fragment', 'product_charge', 'product_mz', 'area', 'observed_rt', 'qc'],
};
const oxtColumns = {
  quant: ['sample', 'ms1_ratio', 'ms1_selected_ions', 'ms1_integration_status', 'ms2_auto_ratio',
    'ms2_selected_ions', 'ms2_integration_status', 'qc'],
  fragments: ['sample', 'route', 'label', 'charge', 'fragment', 'product_charge', 'product_mz',
    'quantitative', 'selection_rank', 'area', 'observed_rt', 'start_rt', 'end_rt'],
};
for (const key of Object.keys(labels)) {
  if ((/^(ms1_|ms2_auto_)/.test(key) && !/(?:_status|_selected_ions)$/.test(key))
      || key === 'ms2_screened_ratio' || key === 'selection_rank') numericColumns.add(key);
}
const templateFields = [
  ['基本信息', ['name', 'version', 'instrument', 'mode']],
  ['采集方法', ['lc_method', 'ms_method', 'scan_min', 'scan_max']],
  ['色谱提取', ['product_min', 'product_max', 'q1_tolerance', 'analyzer', 'resolution', 'rt_width', 'im_width']],
];

const ionLevels = [['ms1', '同位素峰'], ['ms2', '碎片']];
function ionSelectionLabel(level, algorithm, override) {
  const top = override || algorithm?.[`${level}_top`];
  if (top) return `重标面积前 ${top} 对`;
  return level === 'ms1' ? (algorithm?.ms1_ions || ['M', 'M+1']).join('、') : 'y3⁺、b6⁺';
}

const rtInterval = (start, end) => `${start.toFixed(3)}–${end.toFixed(3)}`;
function rtPreview(row) {
  if (row.rt_start != null) return rtInterval(row.rt_start, row.rt_end);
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
          key === 'qc' && value?.includes('待复核') ? 'warning' : '', tone].filter(Boolean).join(' ');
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

function RatioPlot({id, status, updated}) {
  const [source, setSource] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (status !== 'complete') return;
    let active = true;
    setSource('');
    setError('');
    call('ratio_plot', id, updated).then(data => { if (active) setSource(data); })
      .catch(e => { if (active) setError(e.message || String(e)); });
    return () => { active = false; };
  }, [id, status, updated]);

  if (status !== 'complete') return <p className="empty">
    {status === 'running' ? '任务完成后显示比值图。' : '此运行暂无比值图。'}
  </p>;
  if (error) return <p className="pane-alert error" role="alert">{error}</p>;
  if (!source) return <p className="empty" role="status">正在读取比值图…</p>;
  return <div className="result-plot">
    <img src={source} alt="各样本的 MS1 和 MS2 轻标／重标峰面积比"
      onError={() => setError('无法显示此任务的比值图。')} />
  </div>;
}

const comparisonColumns = {
  sample: '样品', level: '级别', before: '原 L/H', after: '更新后 L/H', delta: 'L/H 变化',
  oldBounds: '原积分区间 (min)', newBounds: '更新后积分区间 (min)', light: '轻标面积（原 → 更新）',
  heavy: '重标面积（原 → 更新）', ions: '入选离子（原 → 更新）',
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

function IntegrationComparison({update, showPlot}) {
  const rows = (update?.rows || []).map(row => ({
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
  const detail = update && `${rows.length} 项有变化 · ${new Date(update.saved_at).toLocaleString('zh-CN')}`;
  return <Pane title="积分改动对比" detail={detail} className={`integration-comparison ${update ? 'has-update' : ''}`}>
    {update ? <>
      <Table rows={rows} columns={Object.keys(comparisonColumns)} columnLabels={comparisonColumns}
        empty="更新后的积分与初次积分一致。" />
      <div className="command-bar comparison-actions">
        <button type="button" onClick={showPlot}>查看更新后的比值图</button>
      </div>
    </> : <p className="empty">在 Skyline 保存积分边界后，点击右侧对应工程的「更新积分」。</p>}
  </Pane>;
}

function SkylineProject({id, project, showSelected, openGeneric, revision, action, sync, updating}) {
  const [groups, setGroups] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [replicate, setReplicate] = useState('');
  const [opening, setOpening] = useState(false);
  const path = project.path;
  const chosen = groups?.find(group => group.replicate === replicate) || groups?.[0];
  const describe = group => {
    const suffix = path.replaceAll('\\', '/').startsWith('ms2/') ? '⁺' : '';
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
          {updating === path ? '更新中…' : '更新积分'}
        </button>
        <button type="button" disabled={!chosen || opening || !!updating} onClick={() => sync(path, chosen.replicate, true)}
          title="读取在 Skyline 中另存的入选离子工程">选择 .sky…</button>
      </>}
    </div>
  </div>;
}

function DeleteResultDialog({target, cancel, confirm}) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="delete-result-dialog" aria-labelledby="delete-result-title"
    aria-describedby="delete-result-description" onCancel={event => { event.preventDefault(); cancel(); }}>
    <h2 id="delete-result-title">删除这次运行结果？</h2>
    <p id="delete-result-description">此结果目录和对应的 Skyline 查看副本将移入回收站。</p>
    <p className="delete-result-path">{target.output_folder}</p>
    <div className="inline-actions">
      <button type="button" autoFocus onClick={cancel}>取消</button>
      <button type="button" className="danger" onClick={() => confirm(target)}>移入回收站</button>
    </div>
  </dialog>;
}

function RunPanel({job, cancel, results}) {
  const importedLabel = job ? `${job.completed} / ${job.total} 针` : '—';
  return <Pane title="当前运行">
    <div className="pane-body">
      <dl className="properties">
        <div><dt>状态</dt><dd className={job?.status === 'failed' ? 'error' : ''}>{job ? statuses[job.status] : '空闲'}</dd></div>
        <div><dt>已导入</dt><dd>{importedLabel}</dd></div>
        {job && <div><dt>阶段</dt><dd>{job.stage}</dd></div>}
        {job?.integration_algorithm && <div><dt>积分算法</dt><dd>{job.integration_algorithm.name}</dd></div>}
        {job?.output_folder && <div><dt>结果目录</dt><dd>{job.output_folder}</dd></div>}
      </dl>
      {job && <>
        <progress max={job.total || 1} value={job.completed} aria-label="已导入针数" />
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
  const [pathsText, setPaths] = useState('');
  const [target, setTarget] = useState('');
  const [rtSchedule, setRtSchedule] = useState('');
  const [outputDirectory, setOutputDirectory] = useState('');
  const [defaultOutput, setDefaultOutput] = useState('');
  const [integrationAlgorithms, setIntegrationAlgorithms] = useState([]);
  const [algorithmId, setAlgorithmId] = useState('skyline');
  const [ionRankLimits, setIonRankLimits] = useState({});
  const [ionRanks, setIonRanks] = useState({});
  const [preview, setPreview] = useState(emptyPreview);
  const [choices, setChoices] = useState({});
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
  const [history, setHistory] = useState([]);
  const [selected, setSelected] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [requestedResultMode, setResultMode] = useState('quant');
  const [result, setResult] = useState({rows: [], columns: [], more: false});
  const [offset, setOffset] = useState(0);
  const [savedUpdates, setSavedUpdates] = useState({});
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
  const hasRatioPlot = current?.workflow === 'oxt';
  const resultMode = requestedResultMode === 'plot' && !hasRatioPlot ? 'quant' : requestedResultMode;
  const integrationUpdate = current?.status === 'complete' && hasRatioPlot ? savedUpdates[selected] : null;
  const useUpdated = !!integrationUpdate && !originalView && resultMode !== 'quant';
  const activeLog = page === '结果' && current?.id !== job?.id ? historyLog : logs;
  const paths = pathsText.split(/\r?\n/).map(p => p.trim().replace(/^"(.*)"$/, '$1')).filter(Boolean);
  const targetPath = target.trim().replace(/^"(.*)"$/, '$1');
  const rtPath = rtSchedule.trim().replace(/^"(.*)"$/, '$1');
  const invalid = preview.samples.some(sample => sample.missing.length || sample.error);
  const selectedTemplates = preview.groups.map((group, i) =>
    group.matches.find(template => template.id === (choices[i] || group.choice)));
  const fixedOxt = preview.groups.length === 1 && selectedTemplates[0]?.workflow === 'oxt';
  const activeAlgorithmId = fixedOxt ? algorithmId : 'skyline';
  const activeAlgorithm = integrationAlgorithms.find(item => item.id === activeAlgorithmId);
  const resultAlgorithm = current?.integration_algorithm;
  const customResult = !!resultAlgorithm && resultAlgorithm.id !== 'skyline';
  const routeLabels = customResult ? {ms1: `MS1 ${resultAlgorithm.name}`, ms2_auto: `MS2 ${resultAlgorithm.name}`} : routes;
  const customColumns = customResult ? {ms1_ratio: 'MS1 试算 L/H', ms2_auto_ratio: 'MS2 试算 L/H'} : {};
  const mixedOxt = preview.groups.length > 1 && selectedTemplates.some(template => template?.workflow === 'oxt');
  const targetRows = fixedOxt ? preview.oxt_targets : preview.targets;
  const rtError = preview.rt_error || (fixedOxt ? preview.oxt_rt_error : preview.target_rt_error);
  const showScheduleOnly = !targetRows.length && !!preview.schedule.length;
  const targetColumns = showScheduleOnly
    ? ['external_id', 'description', 'mz', 'charge', 'rt', 'rt_window']
    : [...(fixedOxt ? ['sequence', 'label', 'charge', 'mz', 'rt']
      : ['sequence', 'charge', 'mz', 'calculated_mz', 'rt']),
      ...(preview.schedule.length ? ['rt_window'] : []),
      ...(fixedOxt ? ['ionStatus'] : ['im', 'ionStatus', 'external_id'])];
  const canStart = ready && !running && !checking && !starting && preview.samples.length &&
    targetRows.length && !invalid && !mixedOxt && !rtError && preview.groups.length && selectedTemplates.every(Boolean);
  const preferredColumns = (hasRatioPlot ? oxtColumns : resultColumns)[resultMode] || [];
  const resultOrder = preferredColumns.filter(key => result.columns.includes(key));
  const orderedColumns = resultOrder.length ? [...resultOrder, ...result.columns.filter(key => !resultOrder.includes(key))]
    : preferredColumns;

  const action = async fn => {
    setError(''); setMessage('');
    try { return await fn(); }
    catch (e) { setError(e.message || String(e)); }
  };
  const syncIntegrations = (project, replicate, chooseFile = false) => action(async () => {
    setUpdatingProject(project);
    try {
      const response = await call('refresh_integrations', selected, project, chooseFile, replicate);
      if (!response) return;
      setSavedUpdates(previous => ({...previous, [selected]: response.update}));
      if (response.changed) {
        setOriginalView(false);
        setMessage(`已同步 ${response.update.level} 的 ${response.changed} 针积分并生成新比值图。`);
      } else {
        setMessage('已保存的 .sky 中没有新的积分改动。');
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
    if (!pathsText.trim() && !targetPath && !rtPath) {
      setPreview(emptyPreview);
      setChecking(false);
      return;
    }
    setChecking(true);
    const timer = setTimeout(async () => {
      try {
        const next = await call('preview', paths, targetPath, rtPath);
        if (live) { setPreview(next); setError(''); }
      } catch (e) {
        if (live) { setPreview(emptyPreview); setError(e.message || String(e)); }
      } finally {
        if (live) setChecking(false);
      }
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [ready, pathsText, targetPath, rtPath, templates]);
  useEffect(() => {
    setChoices({});
  }, [pathsText, templates]);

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
    if (!current || current.status !== 'complete' || resultMode === 'plot') return;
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
  const useTemplate = template => {
    setForm({...template, sky: template.template_sky, version: '', library: template.verified_csv});
    setMessage('已复制参数。请填写新的版本号。');
  };
  const useMethod = group => {
    setForm({...defaults, ...group.method});
    navigate('参数模板');
  };
  const start = () => action(async () => {
    setStarting(true);
    try {
      const output = outputDirectory.trim().replace(/^"(.*)"$/, '$1');
      const ranks = fixedOxt ? ionRanks : {};
      const next = await call('start', paths, targetPath, choices, output, activeAlgorithmId, rtPath, ranks);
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
    {deleteTarget && <DeleteResultDialog target={deleteTarget}
      cancel={() => setDeleteTarget(null)} confirm={deleteResult} />}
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
              <PathField name="Bruker .d 文件夹" value={pathsText} change={setPaths}
                pick={() => pick('samples', setPaths)} multi disabled={!ready || running || starting} />
              <PathField name="采集预设 CSV（预期 RT）" value={rtSchedule} change={setRtSchedule}
                pick={() => pick('targets', setRtSchedule)} placeholder="可选，例如 prmPasefTargets.csv"
                disabled={!ready || running || starting} />
              {rtError && <p className="pane-alert error" role="alert">{rtError}</p>}
              {fixedOxt ? <p className="muted">CSF OXT · 40 min 模板已包含轻标和重标靶标。</p>
                : preview.groups.some(group => group.matches.some(template => template.workflow !== 'oxt')) &&
                <PathField name="PRM 靶标 CSV" value={target} change={setTarget}
                  pick={() => pick('targets', setTarget)} disabled={!ready || running || starting} />}
              <PathField name="结果输出文件夹" value={outputDirectory} change={setOutputDirectory}
                placeholder={defaultOutput} pick={() => pick('output', setOutputDirectory)}
                disabled={!ready || running || starting} />
              <fieldset className="task-options">
                <legend>定量设置</legend>
                <div className="task-option-grid">
                  <label><span>积分算法</span>
                    <select value={activeAlgorithmId} disabled={!ready || running || starting}
                      onChange={e => setAlgorithmId(e.target.value)}>
                      {integrationAlgorithms.map(item => <option key={item.id} value={item.id}
                        disabled={item.requires_oxt && !fixedOxt}>{item.name}</option>)}
                    </select>
                  </label>
                  {ionLevels.map(([level, type]) => {
                    const key = `${level}_top`;
                    const enabled = ready && !!ionRankLimits[key] && (!preview.groups.length || fixedOxt) && !running && !starting;
                    return <label key={key}><span>{level.toUpperCase()} 定量{type}</span>
                      <select value={preview.groups.length && !fixedOxt ? 0 : ionRanks[key] || 0} disabled={!enabled}
                        onChange={e => setIonRanks(previous => ({...previous, [key]: Number(e.target.value)}))}>
                        <option value={0}>跟随算法 · {ionSelectionLabel(level, activeAlgorithm)}</option>
                        {Array.from({length: ionRankLimits[key] || 0}, (_, i) => i + 1).map(count =>
                          <option key={count} value={count}>重标面积前 {count} 对</option>)}
                      </select>
                    </label>;
                  })}
                </div>
                <p className="muted">{preview.groups.length && !fixedOxt
                  ? '按重标排名适用于配对轻重标的 OXT 模板。'
                  : '按每针积分窗口内的重标净面积排名，轻标使用对应离子。'}</p>
              </fieldset>
            </div>
            <div className="command-bar">
              <button className="primary" type="button" onClick={start} disabled={!canStart}>
                <span className="play" aria-hidden="true" />开始批量定量
              </button>
              <button type="button" disabled={running || starting || (!pathsText && !target && !rtSchedule && !outputDirectory)}
                onClick={() => { setPaths(''); setTarget(''); setRtSchedule(''); setOutputDirectory(''); setError(''); }}>清空输入</button>
              {checking && <span className="muted" role="status">正在检查输入…</span>}
              {mixedOxt && <span className="warning">请分开提交 CSF OXT 和其他采集方法。</span>}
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
              : (fixedOxt ? 1 : preview.peptide_count) + ' 条肽段 / ' + targetRows.length + ' 个前体'}
            className="fill-pane">
            {!fixedOxt && preview.target_error && <div role="alert" className="pane-alert error">{preview.target_error}</div>}
            <Table rows={(showScheduleOnly ? preview.schedule : targetRows).map(t => ({
              ...t, rt_window: rtPreview(t),
              ionStatus: fixedOxt ? (t.charge === 1 ? ionLevels.map(([level]) =>
                `${level.toUpperCase()} ${ionSelectionLabel(level, activeAlgorithm, ionRanks[`${level}_top`])}`).join(' / ')
                : t.ionStatus)
                : t.products?.length ? t.products.length + ' 个指定碎片' : '按模板选取',
            }))}
              columns={targetColumns}
              empty={preview.groups.length ? '匹配模板后显示靶标。' : '添加原始样品后加载靶标。'} />
          </Pane>
        </div>
        <aside className="inspector" aria-label="采集与运行">
          <Pane title="参数匹配" detail={preview.groups.length ? preview.groups.length + ' 种方法' : null}>
            {!preview.groups.length && <p className="empty">
              {invalid ? '请补齐原始数据文件。' : '载入样品后匹配参数模板。'}
            </p>}
            {preview.groups.map((group, i) => <div className="method" key={i}>
              <dl className="properties">
                <div><dt>仪器</dt><dd>{group.method.instrument} · {group.method.mode}</dd></div>
                {group.method.lc_method && <div><dt>LC 方法</dt><dd>{group.method.lc_method}</dd></div>}
                {group.method.ms_method && <div><dt>MS 方法</dt><dd>{group.method.ms_method}</dd></div>}
                <div><dt>采集范围</dt><dd>m/z {group.method.scan_min}–{group.method.scan_max}</dd></div>
                <div><dt>样品数</dt><dd>{group.samples.length} 针</dd></div>
              </dl>
              {!group.matches.length ? <div className="method-choice">
                <p className="warning">未匹配到参数模板</p>
                <button type="button" onClick={() => useMethod(group)}>按此采集方法新建</button>
              </div> : group.choice ? <div className="method-choice">
                <span className="valid">自动匹配</span>
                <strong>{group.matches[0].name} v{group.matches[0].version}</strong>
              </div> : <label className="method-choice warning">模板匹配不唯一，请选择本批模板
                <select value={choices[i] || ''} aria-label="选择本批模板" disabled={running || starting}
                  onChange={e => setChoices({...choices, [i]: e.target.value})}>
                  <option value="">请选择</option>
                  {group.matches.map(t => <option key={t.id} value={t.id}>{t.name} v{t.version}</option>)}
                </select>
              </label>}
            </div>)}
          </Pane>
          <RunPanel job={job} cancel={() => action(() => call('cancel'))} results={() => navigate('结果', job.id)} />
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
            <div className="template-list">{templates.map(t => <details key={t.id}>
              <summary>
                <strong>{t.name}</strong>
                <span>v{t.version} · {t.instrument}{t.enabled === false ? ' · 已停用' : ''}</span>
              </summary>
              <div className="pane-body">
                <dl className="properties">
                  {templateFields.slice(0, t.workflow === 'oxt' ? 2 : 3).flatMap(([, keys]) => keys)
                    .filter(key => key !== 'name' && key !== 'version')
                    .map(key => <div key={key}><dt>{labels[key]}</dt><dd>{t[key] || '—'}</dd></div>)}
                  {t.workflow === 'oxt' ? <>
                    <div><dt>提取</dt><dd>MS1、MS2 均为 Centroided · 10 ppm</dd></div>
                    <div><dt>MS1 定量</dt><dd>一价轻/重标的 M、M+1</dd></div>
                    <div><dt>MS2 定量</dt><dd>一价轻/重标的 y3⁺、b6⁺</dd></div>
                  </> : <>
                    <div><dt>已验证离子对</dt><dd>{t.has_library ? '已附加' : '—'}</dd></div>
                    <div><dt>来源项目</dt><dd>{t.source_sky}</dd></div>
                  </>}
                </dl>
                <div className="inline-actions">
                  {!t.workflow && <button type="button" onClick={() => useTemplate(t)}>复制为新版本</button>}
                  <button type="button" onClick={() => action(async () => {
                    await call('set_template_enabled', t.id, t.enabled === false);
                    setTemplates((await call('state')).templates);
                  })}>{t.enabled === false ? '启用匹配' : '停用匹配'}</button>
                </div>
              </div>
            </details>)}</div>
          </Pane>
          <Pane title="新建模板版本" className="template-edit">
            <form onSubmit={e => { e.preventDefault(); action(async () => {
              setSaving(true);
              try {
                await call('add_template', form); const state = await call('state');
                setTemplates(state.templates); setForm(defaults); setMessage('模板版本已保存。');
              } finally { setSaving(false); }
            }); }}>
              <div className="pane-body form-body">
                <PathField name="来源 .sky" value={form.sky || ''} change={v => field('sky', v)}
                  pick={() => pick('template', v => field('sky', v))} disabled={saving} />
                <PathField name="已验证离子对 CSV（可选）" value={form.library || ''} change={v => field('library', v)}
                  pick={() => pick('library', v => field('library', v))} disabled={saving} />
                {templateFields.map(([title, keys]) => <fieldset key={title}>
                  <legend>{title}</legend>
                  <div className="form-grid">{keys.map(key => <label key={key}>
                    <span>{labels[key]}</span>
                    {key === 'analyzer' ? <select value={form[key] || 'tof'} onChange={e => field(key, e.target.value)}>
                      <option value="tof">TOF</option><option value="centroided">Centroided</option>
                    </select> : <input value={form[key] ?? ''} readOnly={key === 'mode'}
                      required={!['lc_method','ms_method'].includes(key)} type={numberKeys.has(key) ? 'number' : 'text'}
                      step="any" onChange={e => field(key, e.target.value)} />}
                  </label>)}</div>
                </fieldset>)}
              </div>
              <div className="command-bar">
                <button className="primary" type="submit" disabled={!form.sky || saving}>保存新版本</button>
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
                    {h.id} · {statuses[h.status]}{h.status !== 'unavailable' && ` · ${h.completed}/${h.total} 针`}
                  </option>)}
                </select>
              </label>
              <button type="button" disabled={!current || deleting}
                onClick={() => action(() => call('open_result', selected, 'folder'))}>打开结果目录</button>
              <button type="button" disabled={!canDelete || deleting || !!updatingProject}
                onClick={() => setDeleteTarget(current)}>{deleting ? '正在删除…' : '删除结果…'}</button>
              <button type="button" disabled={current?.status !== 'complete' || deleting} onClick={() => action(async () => {
                const path = await call('export', selected); if (path) setMessage('报告已导出至 ' + path);
              })}>导出报告…</button>
              {current?.workflow === 'oxt' && <button type="button" disabled={current.status !== 'complete' || deleting}
                onClick={() => action(async () => {
                  const path = await call('export_ratio_plot', selected, !!integrationUpdate && (resultMode !== 'plot' || useUpdated));
                  if (path) setMessage('比值图已导出至 ' + path);
                })}>导出比值图…</button>}
            </div>
            {current?.error && <div className="pane-alert error" role="alert">{current.error}</div>}
            {current?.ratio_plot_error && <div className="pane-alert warning" role="status">
              比值图生成失败。{current.ratio_plot_error}
            </div>}
          </Pane>
          <section className="pane fill-pane results-pane" aria-label="定量结果">
            <div className="grid-tabs" role="tablist" aria-label="结果视图">
              {(hasRatioPlot ? [['quant', '轻/重比值'], ['fragments', '离子峰面积'], ['plot', '比值图']]
                : [['quant', '前体定量'], ['fragments', '碎片峰面积']]).map(([key, label]) =>
                <button key={key} id={'result-tab-' + key} role="tab" aria-selected={resultMode === key}
                  aria-controls="result-grid" onClick={() => setResultMode(key)}>{label}</button>)}
            </div>
            <div className="result-grid" id="result-grid" role="tabpanel" aria-labelledby={'result-tab-' + resultMode}>
              {integrationUpdate && resultMode !== 'quant' && <div className="command-bar revision-view"
                role="group" aria-label="积分版本">
                <button type="button" aria-pressed={originalView} onClick={() => setOriginalView(true)}>初次积分</button>
                <button type="button" aria-pressed={!originalView} onClick={() => setOriginalView(false)}>更新后</button>
              </div>}
              {resultMode === 'plot' ? <RatioPlot key={`${selected}-${useUpdated ? integrationUpdate.revision : 'initial'}`}
                id={selected} status={current.status} updated={useUpdated} /> : <>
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
                <IntegrationComparison update={integrationUpdate} showPlot={() => {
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
                <div><dt>运行编号</dt><dd>{current.id}</dd></div>
                <div><dt>状态</dt><dd>{statuses[current.status]}</dd></div>
                {current.status !== 'unavailable' &&
                  <div><dt>已导入</dt><dd>{current.completed} / {current.total} 针</dd></div>}
                <div><dt>阶段</dt><dd>{current.stage}</dd></div>
                {resultAlgorithm && <div><dt>积分算法</dt><dd>{resultAlgorithm.name}</dd></div>}
                {hasRatioPlot && resultAlgorithm && ionLevels.map(([level, type]) => <div key={level}>
                  <dt>{level.toUpperCase()} 定量{type}</dt><dd>{ionSelectionLabel(level, resultAlgorithm)}</dd>
                </div>)}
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
              revision={integrationUpdate?.revision} action={action} sync={syncIntegrations} updating={updatingProject} />)}
          </Pane>
          {running && <RunPanel job={job} cancel={() => action(() => call('cancel'))} results={() => navigate('结果', job.id)} />}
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
        <span className="app-version">工作台 v{version}</span>
      </div>
    </footer>
    <progress className="task-progress" max={100} value={analysisPercent} aria-label="整体任务进度"
      aria-valuetext={`${analysisPercent}%${job?.stage ? ' · ' + job.stage : ''}`} />
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);

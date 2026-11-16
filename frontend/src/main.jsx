import React, {useEffect, useState} from 'react';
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
  rt: '预期 RT', im: '1/K0', external_id: '靶标 ID', sample: '样品', replicate: 'Replicate',
  precursor_mz: 'Q1 m/z', expected_rt: '预期 RT', inverse_k0: '1/K0', template: '模板',
  template_version: '模板版本', ms2_area: 'MS2 峰面积和', detected_fragments: '检出数',
  total_fragments: '碎片数', qc: '质控', fragment: '碎片', product_mz: 'Q3 m/z',
  product_charge: 'Q3 电荷', source: '离子对来源', area: '峰面积', observed_rt: '峰顶 RT',
  start_rt: '起始 RT', end_rt: '结束 RT', mass_error_ppm: '质量误差 (ppm)', truncated: '截断',
  path: '原始 .d', status: '文件检查', ionStatus: '离子对'
};
const pages = ['新建任务', '参数模板', '结果'];
const statuses = {running: '运行中', complete: '完成', failed: '失败', cancelled: '已取消', interrupted: '已中断'};
const emptyPreview = {samples: [], targets: [], groups: [], peptide_count: 0, target_error: ''};
const call = (name, ...args) => window.pywebview.api[name](...args);
const numberKeys = new Set(['scan_min', 'scan_max', 'product_min', 'product_max',
  'q1_tolerance', 'resolution', 'rt_width', 'im_width']);

function Table({rows, columns, empty = '暂无数据'}) {
  if (!rows.length) return <p className="empty">{empty}</p>;
  return <div className="table-scroll" tabIndex={0}>
    <table><thead><tr>{columns.map(key => <th key={key}>{labels[key] || key}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{columns.map(key =>
        <td key={key} title={String(row[key] ?? '')} className={['sequence','mz','ms2_area','area'].includes(key) ? 'mono' : ''}>
          {typeof row[key] === 'number' ? Number(row[key].toPrecision(10)).toString() : row[key]}
        </td>)}</tr>)}</tbody>
    </table>
  </div>;
}

function PathField({name, value, change, pick, multi, disabled}) {
  return <div className="path-field">
    <label>{name}
      {multi ? <textarea rows={3} value={value} disabled={disabled} onChange={e => change(e.target.value)}
        placeholder="每行一个 .d 文件夹路径" spellCheck={false} />
        : <input value={value} disabled={disabled} onChange={e => change(e.target.value)}
          placeholder="选择文件或粘贴完整路径" spellCheck={false} />}
    </label>
    <button className="secondary" type="button" onClick={pick} disabled={disabled}>浏览</button>
  </div>;
}

function RunPanel({job, logs, cancel, results}) {
  return <aside className="run-panel">
    <h2>运行状态</h2>
    {job ? <>
      <span className={'badge ' + job.status}>{statuses[job.status]}</span>
      <p className="stage">{job.stage}</p>
      <div className="count"><strong>{job.completed}</strong> / {job.total} 针</div>
      <progress max={job.total || 1} value={job.completed} aria-label="已导入针数" />
      {job.error && <p role="alert" className="error">{job.error}</p>}
      {job.status === 'running' ? <button className="secondary wide" onClick={cancel}>取消运行</button>
        : <button className="secondary wide" onClick={results}>查看运行记录</button>}
      <h3>Skyline 日志</h3>
      <pre aria-label="Skyline 日志">{logs || '等待 Skyline 输出…'}</pre>
    </> : <p className="muted">开始任务后，这里显示导入针数、处理阶段及 Skyline 日志。</p>}
  </aside>;
}

function App() {
  const [ready, setReady] = useState(Boolean(window.pywebview?.api));
  const [page, setPage] = useState('新建任务');
  const [pathsText, setPaths] = useState('');
  const [target, setTarget] = useState('');
  const [preview, setPreview] = useState(emptyPreview);
  const [choices, setChoices] = useState({});
  const [job, setJob] = useState(null);
  const [logs, setLogs] = useState('');
  const [skyline, setSkyline] = useState('');
  const [templates, setTemplates] = useState([]);
  const [defaults, setDefaults] = useState({});
  const [form, setForm] = useState({});
  const [history, setHistory] = useState([]);
  const [selected, setSelected] = useState('');
  const [resultMode, setResultMode] = useState('quant');
  const [result, setResult] = useState({rows: [], columns: [], more: false});
  const [offset, setOffset] = useState(0);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);
  const [saving, setSaving] = useState(false);
  const running = job?.status === 'running';
  const current = history.find(item => item.id === selected);
  const paths = pathsText.split(/\r?\n/).map(p => p.trim().replace(/^"(.*)"$/, '$1')).filter(Boolean);
  const targetPath = target.trim().replace(/^"(.*)"$/, '$1');
  const invalid = preview.samples.some(sample => sample.missing.length || sample.error);
  const canStart = ready && !running && !checking && !starting && preview.samples.length &&
    preview.targets.length && !invalid && preview.groups.length &&
    preview.groups.every((group, i) => choices[i] || group.choice);

  const action = async fn => {
    setError(''); setMessage('');
    try { return await fn(); }
    catch (e) { setError(e.message || String(e)); }
  };
  const refreshHistory = async id => {
    const history = await call('history');
    setHistory(history);
    setSelected(previous => id || (history.some(h => h.id === previous) ? previous : history[0]?.id || ''));
  };
  const navigate = (page, id) => {
    setPage(page);
    if (page === '结果') action(() => refreshHistory(id));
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
      setSkyline(state.skyline); setTemplates(state.templates); setDefaults(state.defaults);
      setForm(state.defaults); setJob(state.job);
    });
  }, [ready]);

  useEffect(() => {
    if (!ready) return;
    let live = true;
    if (!pathsText.trim() && !targetPath) {
      setPreview(emptyPreview);
      setChecking(false);
      return;
    }
    setChecking(true); setChoices({});
    const timer = setTimeout(async () => {
      try {
        const next = await call('preview', paths, targetPath);
        if (live) { setPreview(next); setError(''); }
      } catch (e) {
        if (live) { setPreview(emptyPreview); setError(e.message || String(e)); }
      } finally {
        if (live) setChecking(false);
      }
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [ready, pathsText, targetPath, templates]);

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
  }, [selected, resultMode]);
  useEffect(() => {
    let live = true;
    if (!current || current.status !== 'complete') return;
    setResult({rows: [], columns: [], more: false});
    call('table', selected, resultMode, offset).then(data => { if (live) setResult(data); })
      .catch(e => { if (live) setError(e.message || String(e)); });
    return () => { live = false; };
  }, [selected, resultMode, offset, current?.status]);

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
    try { const next = await call('start', paths, targetPath, choices); setLogs(''); setJob(next); }
    finally { setStarting(false); }
  });

  return <div className="shell">
    <header className="top">
      <div className="brand"><span className="brand-icon" aria-hidden="true"><i/><i/><i/><i/></span>
        <strong>prm-PASEF</strong><span>定量工作台</span><small>v{version}</small>
      </div>
      <span className={skyline ? 'engine connected' : 'engine'}>{skyline ? '已找到 SkylineCmd' : 'SkylineCmd 未配置'}</span>
    </header>
    <div className="layout">
      <nav className="rail" aria-label="主导航">
        {pages.map((label, i) => <button key={label} onClick={() => navigate(label)}
          aria-current={page === label ? 'page' : undefined}>
          <span aria-hidden="true">{['⊕','≡','▤'][i]}</span>{label}</button>)}
      </nav>
      <main>
        <h1>{page}</h1>
        {error && <p role="alert" className="error notice">{error}</p>}
        {message && <p role="status" className="notice">{message}</p>}
        {page === '新建任务' && <>
          <section className="card">
            <h2>分析输入</h2>
            <PathField name="Bruker .d 文件夹" value={pathsText} change={setPaths}
              pick={() => pick('samples', setPaths)} multi disabled={!ready || running || starting} />
            <PathField name="PRM 靶标 CSV" value={target} change={setTarget}
              pick={() => pick('targets', setTarget)} disabled={!ready || running || starting} />
            <div className="actions">
              <button onClick={start} disabled={!canStart}>开始批量定量</button>
              <button className="secondary" disabled={running || starting || (!pathsText && !target)}
                onClick={() => { setPaths(''); setTarget(''); setError(''); }}>清空输入</button>
              {checking ? <span role="status">正在检查输入…</span> : <span className="muted">
                {preview.samples.length} 针 · {preview.peptide_count} 条肽段 · {preview.targets.length} 个前体
              </span>}
            </div>
          </section>
          <section className="card">
            <h2>样品与模板</h2>
            {invalid && <p role="alert" className="error">{preview.samples.filter(s => s.missing.length || s.error)
              .map(s => <span key={s.path}>{s.name} · {s.error || ('缺失 ' + s.missing.join('、'))}<br/></span>)}</p>}
            <Table rows={preview.samples.map(s => ({...s, sample: s.name, status: s.error || (s.missing.length ? '缺失 ' + s.missing.join('、') : '齐全')}))}
              columns={['sample','status','instrument','mode','lc_method','path']} empty="添加 .d 后预览样品及原始文件检查。" />
            {preview.groups.map((group, i) => <div className="match" key={i}>
              <div><strong>{group.method.lc_method || group.method.ms_method || group.method.instrument}</strong>
                <p className="muted">{group.samples.length} 针 · {group.method.instrument} · m/z {group.method.scan_min}–{group.method.scan_max}</p></div>
              {!group.matches.length ? <div><p className="error">未匹配到参数模板</p>
                <button className="secondary" onClick={() => useMethod(group)}>按此采集方法新建</button></div>
                : group.choice ? <span className="badge complete">自动匹配 · {group.matches[0].name} v{group.matches[0].version}</span>
                : <label className="ambiguous">模板匹配不唯一，请选择本批模板
                  <select value={choices[i] || ''} aria-label="选择本批模板" disabled={running || starting}
                    onChange={e => setChoices({...choices, [i]: e.target.value})}>
                    <option value="">请选择</option>
                    {group.matches.map(t => <option key={t.id} value={t.id}>{t.name} v{t.version}</option>)}
                  </select>
                </label>}
            </div>)}
          </section>
          <section className="card">
            <h2>靶标预览</h2>
            {preview.target_error && <p role="alert" className="error">{preview.target_error}</p>}
            <Table rows={preview.targets.map(t => ({...t,
              ionStatus: t.products.length ? `${t.products.length} 个指定碎片` : '模板离子对优先 / 理论候选'}))}
              columns={['sequence','charge','mz','calculated_mz','rt','im','ionStatus','external_id']}
              empty="添加靶标 CSV 后预览序列、电荷、Q1、RT 和 1/K0。" />
          </section>
        </>}
        {page === '参数模板' && <>
          <section className="card">
            <h2>本机 Skyline</h2>
            <PathField name="SkylineCmd.exe" value={skyline} change={setSkyline} pick={() => pick('skyline', setSkyline)} disabled={running} />
            <button className="secondary" disabled={running} onClick={() => action(async () => {
              setSkyline(await call('set_skyline', skyline.trim())); setMessage('Skyline 路径已更新。');
            })}>检查并保存路径</button>
          </section>
          <section className="card">
            <h2>已保存模板</h2>
            <div className="template-list">{templates.map(t => <details key={t.id}>
              <summary>{t.name} <span className="muted">v{t.version} · {t.instrument} · {t.mode}{t.enabled === false ? ' · 已停用' : ''}</span></summary>
              <dl>{Object.entries(labels).filter(([key]) => key in t).map(([key, label]) =>
                <div key={key}><dt>{label}</dt><dd>{t[key] || '—'}</dd></div>)}
                <div><dt>已验证离子对</dt><dd>{t.has_library ? '已附加' : '—'}</dd></div>
                <div><dt>来源项目</dt><dd>{t.source_sky}</dd></div>
              </dl><div className="actions"><button className="secondary" type="button" onClick={() => useTemplate(t)}>复制为新版本</button>
                <button className="secondary" type="button" onClick={() => action(async () => {
                  await call('set_template_enabled', t.id, t.enabled === false);
                  setTemplates((await call('state')).templates);
                })}>{t.enabled === false ? '启用匹配' : '停用匹配'}</button>
              </div>
            </details>)}</div>
          </section>
          <section className="card">
            <h2>新建模板版本</h2>
            <form onSubmit={e => { e.preventDefault(); action(async () => {
              setSaving(true);
              try {
                await call('add_template', form); const state = await call('state');
                setTemplates(state.templates); setForm(defaults); setMessage('模板版本已保存。');
              } finally { setSaving(false); }
            }); }}>
              <PathField name="来源 .sky" value={form.sky || ''} change={v => field('sky', v)}
                pick={() => pick('template', v => field('sky', v))} disabled={saving} />
              <PathField name="已验证离子对 CSV（可选）" value={form.library || ''} change={v => field('library', v)}
                pick={() => pick('library', v => field('library', v))} disabled={saving} />
              <div className="form-grid">{Object.keys(labels).slice(0, 15).map(key => <label key={key}>{labels[key]}
                {key === 'analyzer' ? <select value={form[key] || 'tof'} onChange={e => field(key, e.target.value)}>
                  <option value="tof">TOF</option><option value="centroided">Centroided</option>
                </select> : <input value={form[key] ?? ''} readOnly={key === 'mode'}
                  required={!['lc_method','ms_method'].includes(key)} type={numberKeys.has(key) ? 'number' : 'text'}
                  step="any" onChange={e => field(key, e.target.value)} />}
              </label>)}</div>
              <button type="submit" disabled={!form.sky || saving}>保存新版本</button>
            </form>
          </section>
        </>}
        {page === '结果' && <section className="card">
          <h2>历史任务</h2>
          {history.length ? <label className="history-label">选择运行
            <select value={selected} onChange={e => setSelected(e.target.value)}>
              {history.map(h => <option key={h.id} value={h.id}>{h.id} · {statuses[h.status]} · {h.completed}/{h.total} 针</option>)}
            </select>
          </label> : <p className="empty">暂无运行记录。</p>}
          {current && <>
            <p className="muted">{current.stage} · {current.completed}/{current.total} 针<br/>{current.skyline_version}</p>
            {current.error && <p className="error">{current.error}</p>}
            <div className="actions">
              <button className="secondary" onClick={() => action(() => call('open_result', selected, 'folder'))}>打开结果目录</button>
              <button disabled={current.status !== 'complete'} onClick={() => action(async () => {
                const path = await call('export', selected); if (path) setMessage('报告已导出至 ' + path);
              })}>导出报告</button>
            </div>
            {current.projects.map(p => <div className="match" key={p.path}>
              <span>{p.template.name} v{p.template.version} · {p.replicates.length} 针</span>
              <button className="secondary" onClick={() => action(() => call('open_result', selected, p.path))}>在 Skyline 中打开</button>
            </div>)}
            {current.status === 'complete' && <>
              <div className="tabs" role="tablist" aria-label="结果表">
                {[['quant','前体定量'],['fragments','碎片峰面积']].map(([key,label]) =>
                  <button key={key} role="tab" aria-selected={resultMode === key} onClick={() => setResultMode(key)}>{label}</button>)}
              </div>
              <Table rows={result.rows} columns={result.columns} empty="正在读取结果…" />
              {(offset > 0 || result.more) && <div className="actions">
                <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - 100)}>上一页</button>
                <span>第 {offset / 100 + 1} 页</span>
                <button className="secondary" disabled={!result.more} onClick={() => setOffset(offset + 100)}>下一页</button>
              </div>}
            </>}
            <details className="history-log" onToggle={e => {
              if (e.currentTarget.open) {
                const output = e.currentTarget.querySelector('pre');
                call('log', selected).then(log => { output.textContent = log; }).catch(() => {});
              }
            }}><summary>查看历史日志</summary><pre key={selected} /></details>
          </>}
        </section>}
      </main>
      <RunPanel job={job} logs={logs} cancel={() => action(() => call('cancel'))}
        results={() => navigate('结果', job.id)} />
    </div>
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);

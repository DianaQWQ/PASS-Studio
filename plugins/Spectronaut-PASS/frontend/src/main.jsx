import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

const fmtInt = v => (v == null || v === '' ? '—' : new Intl.NumberFormat('zh-CN').format(v));
const api = () => window.pywebview?.api;

function sizeLabel(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 3);
  return `${(bytes / 1024 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
}

function AuditPanel({dataset}) {
  const audit = dataset.upstream_audit || {};
  const preview = dataset.preview || [];
  const pCols = dataset.preview_sample_names || [];

  return (
    <div className="tab-body">
      <div className="kpi-strip">
        <div className="kpi-card">
          <small>上游搜索引擎</small>
          <strong>{audit.engine || 'Spectronaut'} {String(audit.engine_version || '').replace(/^Spectronaut\s*/i, '')}</strong>
          <span>{audit.lfq_method || 'MaxLFQ'} · {audit.imputation || 'None'}</span>
        </div>
        <div className="kpi-card">
          <small>定量蛋白组 / 肽段</small>
          <strong>{fmtInt(dataset.total_proteins)}</strong>
          <span>{audit.peptides_quantified ? `肽段 ${fmtInt(audit.peptides_quantified)} 条` : `完整度 ${audit.matrix_positive_pct}%`}</span>
        </div>
        <div className="kpi-card">
          <small>跨样本归一化状态</small>
          <strong>{audit.engine === 'DIA-NN' ? '沿用输入值' : audit.cross_run_normalized ? '已完成归一化' : '待核查'}</strong>
          <span>跨样本中位 CV {audit.sample_median_cv_pct}%</span>
        </div>
        <div className={`kpi-card ${(audit.contaminant_count || audit.irt_count) ? 'warn' : ''}`}>
          <small>待过滤污染 / 内标</small>
          <strong>{fmtInt((audit.contaminant_count || 0) + (audit.irt_count || 0))} 条</strong>
          <span>污染 {audit.contaminant_count || 0} · iRT {audit.irt_count || 0} · Decoy {audit.decoy_count || 0}</span>
        </div>
      </div>

      <div className="audit-columns">
        <section className="card">
          <h3>{audit.engine || 'Spectronaut'} · 上游处理记录</h3>
          <ul className="check-list ok">
            {(audit.done_steps || []).map((step, i) => <li key={i}>{step}</li>)}
          </ul>
        </section>
        <section className="card">
          <h3>本分析器下游处理与质量提醒</h3>
          <ul className="check-list pending">
            {(audit.pending_steps || []).map((step, i) => <li key={i}>{step}</li>)}
          </ul>
          {audit.sample_warnings?.length > 0 && (
            <div className="warn-box">
              <strong>样本异常提醒（{audit.sample_warnings.length}）</strong>
              <ul>
                {audit.sample_warnings.map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            </div>
          )}
        </section>
      </div>

      <section className="card preview-card">
        <div className="card-head">
          <h3>蛋白定量矩阵预览</h3>
          <span className="muted">前 {preview.length} 行（共 {fmtInt(dataset.total_proteins)} 行 × {dataset.total_samples} 样本）</span>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>状态</th>
                <th>蛋白编号</th>
                <th>基因名</th>
                <th>检出数</th>
                {pCols.map(c => <th key={c} className="num">{c}</th>)}
                <th>蛋白描述</th>
              </tr>
            </thead>
            <tbody>
              {preview.map((row, idx) => (
                <tr key={idx} className={row.flag !== '正常' ? 'row-flagged' : ''}>
                  <td><span className={`tag ${row.flag === '正常' ? 'tag-ok' : 'tag-warn'}`}>{row.flag}</span></td>
                  <td className="mono">{row.accession}</td>
                  <td><strong>{row.gene}</strong></td>
                  <td className="num">{row.detected}</td>
                  {row.values.map((v, j) => <td key={j} className="num">{v == null ? 'NA' : v.toFixed(1)}</td>)}
                  <td className="desc" title={row.description}>{row.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function DesignPanel({
  samples, setSamples, comparisons, setComparisons, busy, wrap,
}) {
  const [batchKeyword, setBatchKeyword] = useState('');
  const [batchGroup, setBatchGroup] = useState('');
  const [newCase, setNewCase] = useState('');
  const [newCtrl, setNewCtrl] = useState('');

  const activeGroups = useMemo(() => {
    const counts = new Map();
    for (const s of samples) {
      if (!s.included) continue;
      const g = (s.group || '').trim();
      if (!g) continue;
      counts.set(g, (counts.get(g) || 0) + 1);
    }
    return [...counts.entries()];
  }, [samples]);

  useEffect(() => {
    const names = activeGroups.map(([g]) => g);
    if (names.length >= 2) {
      if (!newCase || !names.includes(newCase)) setNewCase(names[0]);
      if (!newCtrl || !names.includes(newCtrl) || newCtrl === newCase) {
        setNewCtrl(names.find(n => n !== (names.includes(newCase) ? newCase : names[0])) || names[1]);
      }
    }
  }, [activeGroups, newCase, newCtrl]);

  function updateSample(index, patch) {
    setSamples(prev => prev.map((item, i) => (i === index ? {...item, ...patch} : item)));
  }

  function applyBatchGroup() {
    const grp = batchGroup.trim();
    if (!grp) return;
    const kw = batchKeyword.trim();
    // Support index range like "1-10" or "1,3,5" or substring match
    const rangeMatch = kw.match(/^(\d+)\s*[-~]\s*(\d+)$/);
    const listMatch = kw.match(/^(\d+(?:\s*,\s*\d+)+)$/);
    setSamples(prev => prev.map((s, idx) => {
      const pos = idx + 1;
      let hit = false;
      if (!kw) {
        hit = s.included && !s.group;
      } else if (rangeMatch) {
        const lo = Number(rangeMatch[1]), hi = Number(rangeMatch[2]);
        hit = pos >= lo && pos <= hi;
      } else if (listMatch) {
        const set = new Set(kw.split(',').map(x => Number(x.trim())));
        hit = set.has(pos);
      } else {
        const hay = `${s.name} ${s.column}`.toLowerCase();
        hit = hay.includes(kw.toLowerCase());
      }
      return hit ? {...s, group: grp, included: true} : s;
    }));
  }

  function autoGroupByPrefix() {
    setSamples(prev => prev.map(s => {
      const m = s.name.trim().match(/^(.+?)[_-]?(\d+)$/);
      return m ? {...s, group: m[1].replace(/[_-\s]+$/, '')} : s;
    }));
  }

  function addComparison() {
    if (!newCase || !newCtrl || newCase === newCtrl) return;
    if (comparisons.some(c => c.case === newCase && c.control === newCtrl)) return;
    setComparisons(prev => [...prev, {case: newCase, control: newCtrl}]);
  }

  function autoGenerateVsControl(ctrl) {
    if (!ctrl) return;
    const pairs = activeGroups
      .filter(([g, n]) => g !== ctrl && n >= 2)
      .map(([g]) => ({case: g, control: ctrl}));
    if (pairs.length) setComparisons(pairs);
  }

  async function handleImportCsv() {
    await wrap(async () => {
      const picked = await api().pick_csv_file();
      if (!picked.length) return;
      const rows = await api().import_group_csv(picked[0]);
      const byCol = new Map();
      const byName = new Map();
      for (const r of rows) {
        if (r.column) byCol.set(r.column.toLowerCase(), r);
        if (r.name) byName.set(r.name.toLowerCase(), r);
      }
      setSamples(prev => prev.map(s => {
        const hit = byCol.get(s.column.toLowerCase()) || byName.get(s.name.toLowerCase());
        if (!hit) return s;
        return {
          ...s,
          name: hit.name || s.name,
          group: hit.group ?? s.group,
          included: hit.included,
        };
      }));
    });
  }

  return (
    <div className="tab-body">
      <section className="card">
        <div className="card-head">
          <h3>样本分组设计（共 {samples.length} 份样本 · 已纳入 {samples.filter(s => s.included).length} 份）</h3>
          <div className="inline-actions">
            <button disabled={busy} onClick={autoGroupByPrefix}>按名称前缀自动分组</button>
            <button disabled={busy} onClick={handleImportCsv}>导入分组 CSV…</button>
            <button disabled={busy} onClick={() => wrap(() => api().save_group_template(samples))}>导出分组模板</button>
          </div>
        </div>

        <div className="batch-bar">
          <span className="muted">批量赋值：</span>
          <input
            value={batchKeyword}
            onChange={e => setBatchKeyword(e.target.value)}
            placeholder="行号区间如 1-10、1,2,3 或样本关键词（留空=未分组）"
            disabled={busy}
          />
          <input
            className="short-input"
            value={batchGroup}
            onChange={e => setBatchGroup(e.target.value)}
            placeholder="目标组名（如 Control）"
            disabled={busy}
          />
          <button disabled={busy || !batchGroup.trim()} onClick={applyBatchGroup}>批量应用</button>
        </div>

        <div className="table-scroll sample-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>纳入</th>
                <th>样本显示名</th>
                <th>所属分组</th>
                <th className="num">检出蛋白</th>
                <th className="num">完整度</th>
                <th className="num">中位强度</th>
                <th>质控提示</th>
              </tr>
            </thead>
            <tbody>
              {samples.map((s, idx) => (
                <tr key={s.column} className={!s.included ? 'row-excluded' : ''}>
                  <td className="num muted">{idx + 1}</td>
                  <td>
                    <input
                      type="checkbox"
                      checked={s.included}
                      disabled={busy}
                      onChange={e => updateSample(idx, {included: e.target.checked})}
                    />
                  </td>
                  <td>
                    <input
                      className="cell-input"
                      value={s.name}
                      title={s.column}
                      disabled={busy}
                      onChange={e => updateSample(idx, {name: e.target.value})}
                    />
                  </td>
                  <td>
                    <input
                      className="cell-input group-input"
                      value={s.group}
                      placeholder="填写组名"
                      disabled={busy}
                      onChange={e => updateSample(idx, {group: e.target.value})}
                    />
                  </td>
                  <td className="num">{fmtInt(s.detected)}</td>
                  <td className="num">{s.completeness_pct}%</td>
                  <td className="num">{s.median}</td>
                  <td>
                    {s.warnings?.length
                      ? <span className="tag tag-warn" title={s.warnings.join('；')}>{s.warnings[0]}</span>
                      : <span className="tag tag-ok">正常</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h3>比较对设计（实验组 vs 对照组）</h3>
          <div className="group-pills">
            {activeGroups.map(([g, n]) => (
              <span key={g} className={`group-pill ${n < 2 ? 'warn' : ''}`}>{g}: {n} 样本</span>
            ))}
            {!activeGroups.length && <span className="muted">请先在上方填写至少 2 个分组</span>}
          </div>
        </div>

        <div className="compare-builder">
          <select value={newCase} onChange={e => setNewCase(e.target.value)} disabled={busy || activeGroups.length < 2}>
            <option value="">选择实验组…</option>
            {activeGroups.map(([g, n]) => <option key={g} value={g}>{g} ({n})</option>)}
          </select>
          <span className="vs-label">vs</span>
          <select value={newCtrl} onChange={e => setNewCtrl(e.target.value)} disabled={busy || activeGroups.length < 2}>
            <option value="">选择对照组…</option>
            {activeGroups.map(([g, n]) => <option key={g} value={g}>{g} ({n})</option>)}
          </select>
          <button disabled={busy || !newCase || !newCtrl || newCase === newCtrl} onClick={addComparison}>+ 添加比较对</button>
          {activeGroups.length >= 2 && newCtrl && (
            <button disabled={busy} onClick={() => autoGenerateVsControl(newCtrl)}>
              一键生成全部组 vs {newCtrl}
            </button>
          )}
        </div>

        {comparisons.length > 0 ? (
          <ul className="compare-list">
            {comparisons.map((c, idx) => (
              <li key={`${c.case}-${c.control}`}>
                <span><strong>{c.case}</strong> <small>vs</small> <strong>{c.control}</strong></span>
                <button disabled={busy} onClick={() => setComparisons(prev => prev.filter((_, i) => i !== idx))}>移除</button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted" style={{marginTop: 8}}>尚未添加比较对。完成样本分组后可点击「+ 添加比较对」。</p>
        )}
      </section>
    </div>
  );
}

function ResultsPanel({job, wrap}) {
  const result = job?.result;
  if (!result) {
    return (
      <div className="tab-body">
        <div className="empty-hero">
          <h3>尚未生成分析结果</h3>
          <p className="muted">配置好样本分组、比较对与输出目录后，点击右侧「开始分析并生成 V12 报告」。</p>
        </div>
      </div>
    );
  }
  return (
    <div className="tab-body">
      <section className="card">
        <div className="card-head">
          <div>
            <h3>分析交付物总览 · {result.project_name}</h3>
            <p className="muted">{result.run_dir}</p>
          </div>
          <div className="inline-actions">
            {result.report_html && (
              <button className="primary" onClick={() => wrap(() => api().open_path(result.report_html))}>打开 V12 整合报告</button>
            )}
            {result.multi_summary_excel && (
              <button onClick={() => wrap(() => api().open_path(result.multi_summary_excel))}>打开多组汇总 Excel</button>
            )}
            <button onClick={() => wrap(() => api().open_path(result.run_dir))}>打开输出目录</button>
          </div>
        </div>
      </section>

      <div className="deliverable-grid">
        {result.deliverables.map(item => (
          <section key={item.label} className="card deliverable-card">
            <div className="card-head">
              <h3>{item.label}</h3>
            </div>
            <div className="mini-kpis">
              <div><small>进入比较</small><b>{fmtInt(item.summary.kept_rows)}</b></div>
              <div><small>上调达阈值</small><b className="up">{fmtInt(item.summary.up_rows)}</b></div>
              <div><small>下调达阈值</small><b className="down">{fmtInt(item.summary.down_rows)}</b></div>
              <div><small>组特异</small><b>{fmtInt(item.summary.case_specific_rows + item.summary.control_specific_rows)}</b></div>
            </div>
            <p className="muted">
              GO/KEGG 富集：{item.enrichment_status.up} / {item.enrichment_status.down} · PPI：{item.ppi_status}
            </p>
            <div className="inline-actions" style={{marginTop: 10}}>
              <button onClick={() => wrap(() => api().open_path(item.de_excel))}>差异明细 Excel</button>
              <button onClick={() => wrap(() => api().open_path(item.centered_excel))}>标准化表 Excel</button>
              {item.enrichment_excel && <button onClick={() => wrap(() => api().open_path(item.enrichment_excel))}>富集表 Excel</button>}
              {item.ppi_excel && <button onClick={() => wrap(() => api().open_path(item.ppi_excel))}>PPI 表 Excel</button>}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

function App() {
  const [ready, setReady] = useState(Boolean(api()));
  const [ctx, setCtx] = useState(null);
  const [tab, setTab] = useState('audit');
  const [loadState, setLoadState] = useState({status: 'idle', message: '', data: null, error: ''});
  const [samples, setSamples] = useState([]);
  const [comparisons, setComparisons] = useState([]);
  const [error, setError] = useState('');

  // Analysis parameters (defaults aligned with ProMS PASS)
  const [outputDir, setOutputDir] = useState('');
  const [projectTitle, setProjectTitle] = useState('');
  const [speciesLatin, setSpeciesLatin] = useState('Mus musculus');
  const [removeContaminants, setRemoveContaminants] = useState(true);
  const [removeIrt, setRemoveIrt] = useState(true);
  const [crossRunNorm, setCrossRunNorm] = useState('none');
  const [ttestMethod, setTtestMethod] = useState('student');
  const [significanceMetric, setSignificanceMetric] = useState('raw_p');
  const [upFc, setUpFc] = useState('1.5');
  const [downFc, setDownFc] = useState('0.667');
  const [pThreshold, setPThreshold] = useState('0.05');
  const [minNonzero, setMinNonzero] = useState('2');
  const [enrichmentMode, setEnrichmentMode] = useState('david');
  const [davidEmail, setDavidEmail] = useState('');
  const [localEnrichmentPath, setLocalEnrichmentPath] = useState('');
  const [enablePpi, setEnablePpi] = useState(true);
  const [ppiScore, setPpiScore] = useState('700');

  const [job, setJob] = useState(null);
  const [starting, setStarting] = useState(false);

  const dataset = loadState.data;
  const loading = loadState.status === 'loading';
  const busy = loading || starting || ['running', 'cancelling'].includes(job?.status);

  const wrap = useCallback(async fn => {
    setError('');
    try {
      return await fn();
    } catch (err) {
      setError(err?.message || String(err));
      return undefined;
    }
  }, []);

  useEffect(() => {
    const onReady = () => setReady(true);
    window.addEventListener('pywebviewready', onReady);
    return () => window.removeEventListener('pywebviewready', onReady);
  }, []);

  useEffect(() => {
    if (!ready) return;
    wrap(async () => {
      const info = await api().init_context();
      setCtx(info);
      document.documentElement.dataset.theme = info.theme || 'light';
      if (info.savedDavidEmail) setDavidEmail(info.savedDavidEmail);
    });
  }, [ready, wrap]);

  const startLoad = useCallback(async path => {
    if (!path) return;
    setError('');
    setJob(null);

    setComparisons([]);
    const st = await wrap(() => api().load_source(path));
    if (st) setLoadState({...st, status: 'loading'});
  }, [wrap]);

  useEffect(() => {
    const onDrop = e => {
      if (ready && !busy && e.detail) startLoad(e.detail);
    };
    window.addEventListener('spectronaut-drop', onDrop);
    return () => window.removeEventListener('spectronaut-drop', onDrop);
  }, [ready, busy, startLoad]);

  // Poll source loading
  useEffect(() => {
    if (loadState.status !== 'loading') return;
    let stop = false;
    let timer;
    const poll = async () => {
      try {
        const st = await api().load_status();
        if (stop) return;
        setLoadState(st);
        if (st.status === 'loading') {
          timer = setTimeout(poll, 400);
        } else if (st.status === 'ready' && st.data) {
          setSamples(st.data.samples || []);
          setSpeciesLatin(st.data.species?.latin || 'Mus musculus');
          const spCn = st.data.species?.cn && !st.data.species.cn.includes('未自动') ? `${st.data.species.cn} ` : '';
          setProjectTitle(`${spCn}DIA 蛋白组分析报告`);
          // Auto-seed comparison if >=2 suggested groups with >=2 samples exist
          const gCounts = new Map();
          for (const s of st.data.samples || []) {
            if (s.group) gCounts.set(s.group, (gCounts.get(s.group) || 0) + 1);
          }
          const validG = [...gCounts.entries()].filter(([, n]) => n >= 2).map(([g]) => g);
          if (validG.length >= 2) {
            const ctrl = validG.find(g => /^(c|con|ctrl|control|wt|ck)$/i.test(g)) || validG[validG.length - 1];
            setComparisons(validG.filter(g => g !== ctrl).map(g => ({case: g, control: ctrl})));
          } else {
            setComparisons([]);
          }
          setTab('audit');
        } else if (st.status === 'error') {
          setError(st.error || '数据读取失败');
        }
      } catch (err) {
        if (!stop) setError(err?.message || String(err));
      }
    };
    timer = setTimeout(poll, 300);
    return () => { stop = true; clearTimeout(timer); };
  }, [loadState.status]);

  // Poll analysis job
  useEffect(() => {
    if (!['running', 'cancelling'].includes(job?.status)) return;
    let stop = false;
    let timer;
    const poll = async () => {
      try {
        const st = await api().job_status();
        if (stop) return;
        setJob(st);
        if (['running', 'cancelling'].includes(st?.status)) {
          timer = setTimeout(poll, 500);
        } else if (st?.status === 'done') {
          setTab('results');
        } else if (st?.status === 'failed' && st.error) {
          setError(st.error);
        }
      } catch (err) {
        if (!stop) setError(err?.message || String(err));
      }
    };
    timer = setTimeout(poll, 400);
    return () => { stop = true; clearTimeout(timer); };
  }, [job?.status]);

  async function runAnalysis() {
    setStarting(true);
    try {
      const spObj = (ctx?.speciesOptions || []).find(o => o.latin === speciesLatin);
      const st = await wrap(() => api().start_analysis({
        outputDir: outputDir.trim(),
        projectTitle: projectTitle.trim(),
        speciesLatin,
        speciesCn: spObj?.cn || '',
        speciesTaxid: spObj?.taxid || dataset?.species?.taxid || 10090,
        samples,
        comparisons,
        removeContaminants,
        removeIrt,
        removeDecoys: true,
        crossRunNorm,
        ttestMethod,
        significanceMetric,
        upFc: Number(upFc),
        downFc: Number(downFc),
        pThreshold: Number(pThreshold),
        minNonzero: Number(minNonzero),
        enrichmentMode,
        davidEmail: davidEmail.trim(),
        localEnrichmentPath: localEnrichmentPath.trim(),
        enablePpi,
        ppiScoreThreshold: Number(ppiScore),
      }));
      if (st) setJob(st);
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className="shell" onDragOver={e => e.preventDefault()} onDrop={e => e.preventDefault()}>
      <header className="topbar">
        <div className="brand-wrap">
          <h1>Report <span>PASS</span></h1>
          <span className="pill">DIA-NN · Spectronaut</span>
        </div>
        <div className="topbar-actions">
          <button disabled={!ready || busy} onClick={() => wrap(async () => {
            const picked = await api().pick_source_file();
            if (picked.length) await startLoad(picked[0]);
          })}>导入结果文件…</button>
          <button disabled={!ready || busy} onClick={() => wrap(async () => {
            const picked = await api().pick_folder();
            if (picked.length) await startLoad(picked[0]);
          })}>导入结果目录…</button>
        </div>
      </header>

      {error && <div className="banner error" role="alert">{error}</div>}
      {loading && <div className="banner info">{loadState.message || '正在读取蛋白定量数据…'}</div>}

      <main className="workspace">
        <section className="main-pane">
          {dataset ? (
            <>
              <div className="subbar">
                <div className="tabs" role="tablist">
                  <button role="tab" aria-selected={tab === 'audit'} onClick={() => setTab('audit')}>1. 上游审计与预览</button>
                  <button role="tab" aria-selected={tab === 'design'} onClick={() => setTab('design')}>
                    2. 分组与比较设计 {comparisons.length > 0 ? `(${comparisons.length})` : ''}
                  </button>
                  <button role="tab" aria-selected={tab === 'results'} onClick={() => setTab('results')}>
                    3. 交付报告与表格 {job?.status === 'done' ? '✓' : ''}
                  </button>
                </div>
                <span className="source-badge" title={dataset.source_path}>
                  {dataset.upstream_audit?.engine} · {dataset.project_name} · {fmtInt(dataset.total_proteins)} 蛋白 × {dataset.total_samples} 样本
                </span>
              </div>
              {tab === 'audit' && <AuditPanel dataset={dataset} />}
              {tab === 'design' && (
                <DesignPanel
                  samples={samples} setSamples={setSamples}
                  comparisons={comparisons} setComparisons={setComparisons}
                  busy={busy} wrap={wrap}
                />
              )}
              {tab === 'results' && <ResultsPanel job={job} wrap={wrap} />}
            </>
          ) : (
            <div className="drop-hero">
              <div className="drop-box">
                <h2>导入蛋白质组定量结果</h2>
                <p>拖入文件或结果目录，自动识别来源。两种来源使用同一套分组、分析和报告流程。</p>
                <div className="formats">
                  <div><strong>DIA-NN</strong><span>推荐 report.pg_matrix.tsv</span><small>也可选择 report.parquet、global 或 search 目录</small></div>
                  <div><strong>Spectronaut</strong><span>推荐 artifact-export.zip</span><small>支持解压目录、蛋白定量 Parquet 和宽表 TSV / CSV</small></div>
                </div>
                <div className="inline-actions" style={{justifyContent: 'center', marginTop: 14}}>
                  <button className="primary" disabled={!ready || busy} onClick={() => wrap(async () => {
                    const picked = await api().pick_source_file();
                    if (picked.length) await startLoad(picked[0]);
                  })}>选择结果文件…</button>
                  <button disabled={!ready || busy} onClick={() => wrap(async () => {
                    const picked = await api().pick_folder();
                    if (picked.length) await startLoad(picked[0]);
                  })}>选择结果目录…</button>
                </div>
                <div className="feature-row">
                  <div><strong>上游透明审计</strong><span>识别来源、定量字段、样本检出与污染标记</span></div>
                  <div><strong>ProMS PASS 统计口径</strong><span>逐行中心化、log₂ t 检验、BH-FDR、组特异检出</span></div>
                  <div><strong>V12 客户离线报告</strong><span>图旁 PDF 下载、分类附件与离线交付</span></div>
                </div>
              </div>
            </div>
          )}
        </section>

        <aside className="inspector">
          <section className="card">
            <h3>分析与输出设置</h3>
            <div className="form-grid">
              <label>输出目录</label>
              <div className="field-row">
                <input value={outputDir} onChange={e => setOutputDir(e.target.value)} disabled={busy} placeholder="选择保存报告和 Excel 的目录" />
                <button disabled={!ready || busy} onClick={() => wrap(async () => {
                  const picked = await api().pick_folder();
                  if (picked.length) setOutputDir(picked[0]);
                })}>浏览…</button>
              </div>

              <label>报告标题</label>
              <input value={projectTitle} onChange={e => setProjectTitle(e.target.value)} disabled={busy} placeholder="例如：小鼠 DIA 蛋白组分析报告" />

              <label>物种（富集与 PPI）</label>
              <select value={speciesLatin} onChange={e => setSpeciesLatin(e.target.value)} disabled={busy}>
                {(ctx?.speciesOptions || []).map(o => (
                  <option key={o.latin} value={o.latin}>{o.cn} · {o.latin} ({o.taxid})</option>
                ))}
              </select>
            </div>
          </section>

          <section className="card">
            <h3>预处理与差异统计（ProMS PASS）</h3>
            <div className="check-row">
              <label><input type="checkbox" checked={removeContaminants} onChange={e => setRemoveContaminants(e.target.checked)} disabled={busy} /> 剔除污染物（con_* / cRAP）</label>
              <label><input type="checkbox" checked={removeIrt} onChange={e => setRemoveIrt(e.target.checked)} disabled={busy} /> 剔除 iRT 内标</label>
            </div>
            <div className="form-grid">
              <label>跨样本再校正</label>
              <select value={crossRunNorm} onChange={e => setCrossRunNorm(e.target.value)} disabled={busy}>
                <option value="none">沿用输入定量值（推荐）</option>
                <option value="median">额外执行跨样本中位数校正</option>
              </select>

              <label>统计检验方法</label>
              <select value={ttestMethod} onChange={e => setTtestMethod(e.target.value)} disabled={busy}>
                <option value="student">等方差 t 检验（ProMS PASS 默认）</option>
                <option value="welch">Welch 异方差 t 检验</option>
              </select>

              <label>显著性判定口径</label>
              <select value={significanceMetric} onChange={e => setSignificanceMetric(e.target.value)} disabled={busy}>
                <option value="raw_p">原始 P 值（ProMS PASS 默认）</option>
                <option value="bh_fdr">BH-FDR 校正 q 值</option>
              </select>

              <div className="two-col">
                <div>
                  <label>上调 FC ≥</label>
                  <input type="number" step="0.1" value={upFc} onChange={e => setUpFc(e.target.value)} disabled={busy} />
                </div>
                <div>
                  <label>下调 FC ≤</label>
                  <input type="number" step="0.01" value={downFc} onChange={e => setDownFc(e.target.value)} disabled={busy} />
                </div>
              </div>
              <div className="two-col">
                <div>
                  <label>P / FDR &lt;</label>
                  <input type="number" step="0.01" value={pThreshold} onChange={e => setPThreshold(e.target.value)} disabled={busy} />
                </div>
                <div>
                  <label>每组最少有效重复</label>
                  <input type="number" min="2" step="1" value={minNonzero} onChange={e => setMinNonzero(e.target.value)} disabled={busy} />
                </div>
              </div>
            </div>
          </section>

          <section className="card">
            <h3>功能富集与蛋白互作</h3>
            <div className="form-grid">
              <label>GO / KEGG 富集引擎</label>
              <small className="service-note">在线富集会提交候选标识符，DAVID 还需注册邮箱与背景名单。启用 PPI 会将含组特异的基因名及物种提交至 STRING。仅本地分析请选择离线模式并关闭 PPI。</small>
              <select value={enrichmentMode} onChange={e => setEnrichmentMode(e.target.value)} disabled={busy}>
                <option value="string">STRING 在线</option>
                <option value="gprofiler">g:Profiler 在线（支持自定义背景）</option>
                <option value="david">DAVID · 原始 P 值（推荐）</option>
                <option value="local">导入本地 DAVID / 富集 CSV/TSV</option>
                <option value="none">离线模式（跳过富集）</option>
              </select>

              {enrichmentMode === 'david' && (
                <>
                  <label>DAVID 注册邮箱</label>
                  <input value={davidEmail} onChange={e => setDavidEmail(e.target.value)} disabled={busy} placeholder="已注册 DAVID 的邮箱" />
                </>
              )}
              {enrichmentMode === 'local' && (
                <>
                  <label>本地富集表文件</label>
                  <div className="field-row">
                    <input value={localEnrichmentPath} onChange={e => setLocalEnrichmentPath(e.target.value)} disabled={busy} placeholder="选择 CSV / TSV" />
                    <button disabled={busy} onClick={() => wrap(async () => {
                      const picked = await api().pick_csv_file();
                      if (picked.length) setLocalEnrichmentPath(picked[0]);
                    })}>选择…</button>
                  </div>
                </>
              )}

              <div className="two-col" style={{alignItems: 'center'}}>
                <label className="check-inline">
                  <input type="checkbox" checked={enablePpi} onChange={e => setEnablePpi(e.target.checked)} disabled={busy} /> STRING + Cytoscape PPI
                </label>
                {enablePpi && (
                  <select value={ppiScore} onChange={e => setPpiScore(e.target.value)} disabled={busy}>
                    <option value="700">高置信 ≥ 0.70（默认）</option>
                    <option value="400">中置信 ≥ 0.40</option>
                  </select>
                )}
              </div>
            </div>
          </section>

          <section className="card run-card">
            <div className="run-actions">
              <button
                className="primary run-btn"
                disabled={!ready || busy || !dataset || !comparisons.length || !outputDir.trim()}
                onClick={runAnalysis}
              >
                {['running', 'cancelling'].includes(job?.status) ? '分析运行中…' : '开始分析并生成 V12 报告'}
              </button>
              {['running', 'cancelling'].includes(job?.status) && (
                <button disabled={job?.status !== 'running'} onClick={() => wrap(() => api().cancel_job())}>取消</button>
              )}
            </div>
            {job && (
              <div className="progress-wrap">
                <progress max="100" value={job.percent || 0} />
                <div className="progress-meta">
                  <span>{job.message}</span>
                  <strong>{job.percent || 0}%</strong>
                </div>
              </div>
            )}
            <pre className="log-box" role="log">{job?.log?.join('\n') || '准备就绪：加载数据并设定分组比较后开始分析。'}</pre>
          </section>
        </aside>
      </main>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);

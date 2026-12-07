import React, {useEffect, useState} from 'react';
import IntegrationPreview from './IntegrationPreview';

const call = (name, ...args) => window.pywebview.api[name](...args);
const numberFormat = (digits) => new Intl.NumberFormat('zh-CN', {maximumFractionDigits: digits});
const areaFormat = numberFormat(2);
const ratioFormat = numberFormat(4);
const rtFormat = numberFormat(4);

function display(value, formatter) {
  if (value == null) return '—';
  const formatted = formatter.format(value);
  return value !== 0 && formatted === '0' ? value.toPrecision(3) : formatted;
}

function interval(start, end) {
  if (start == null && end == null) return '—';
  return `${display(start, rtFormat)}–${display(end, rtFormat)}`;
}

function ReviewRoute({route, onOpen, opening, selection, togglePreview, revision}) {
  const title = route.route === 'ms1' ? 'MS1' : 'MS2';
  const light = interval(route.light_start, route.light_end);
  const heavy = interval(route.heavy_start, route.heavy_end);
  const bounds = light === heavy ? light : `轻标 ${light} · 重标 ${heavy}`;
  return <section className={`review-route ${route.route}`} aria-label={title}>
    <div className="review-route-heading">
      <h3>{title}</h3>
      <dl className="review-totals">
        <div><dt>总 L/H</dt><dd>{display(route.ratio, ratioFormat)}</dd></div>
        <div><dt>轻标总净面积</dt><dd>{display(route.light_area, areaFormat)}</dd></div>
        <div><dt>重标总净面积</dt><dd>{display(route.heavy_area, areaFormat)}</dd></div>
      </dl>
      <button type="button" onClick={onOpen} disabled={opening || !route.ions.length}>
        在 Skyline 查看
      </button>
    </div>
    <dl className="review-retention">
      <div><dt>峰顶 RT (min)</dt><dd>轻标 {display(route.light_rt, rtFormat)} · 重标 {display(route.heavy_rt, rtFormat)}</dd></div>
      <div><dt>积分区间 (min)</dt><dd>{bounds}</dd></div>
    </dl>
    <table className="review-ion-table" aria-label={title + ' 入选离子'}>
      <thead><tr>
        <th scope="col">入选离子</th>
        <th scope="col" className="numeric">轻标净面积</th>
        <th scope="col" className="numeric">轻标背景面积</th>
        <th scope="col" className="numeric">重标净面积</th>
        <th scope="col" className="numeric">重标背景面积</th>
        <th scope="col" className="numeric">单对 L/H</th>
        <th scope="col">积分图</th>
      </tr></thead>
      <tbody>
        {route.ions.map(ion => {
          const expanded = selection?.ion === ion.ion && selection.charge === ion.charge;
          return <React.Fragment key={`${ion.ion}/${ion.charge}`}>
            <tr>
              <td>{ion.ion}{route.route === 'ms2_auto' ? (ion.charge === 1 ? '⁺' : ` ${ion.charge}+`) : ''}</td>
              {[ion.light?.area, ion.light?.background, ion.heavy?.area, ion.heavy?.background, ion.ratio]
                .map((value, index) => <td key={index} className="numeric" title={value ?? undefined}>
                  {display(value, index === 4 ? ratioFormat : areaFormat)}
                </td>)}
              <td><button className="integration-toggle" type="button" aria-expanded={expanded}
                onClick={() => togglePreview(expanded ? null : ion)}>
                {expanded ? '收起' : '看积分'}
              </button></td>
            </tr>
            {expanded && <tr className="integration-preview-row"><td colSpan={7}>
              <IntegrationPreview key={revision ?? 'initial'} selection={selection} revision={revision} />
            </td></tr>}
          </React.Fragment>;
        })}
        {!route.ions.length && <tr><td colSpan={7} className="muted">暂无入选离子</td></tr>}
      </tbody>
    </table>
  </section>;
}

function formatIonName(ion, routeName) {
  if (routeName === 'ms1') return ion.ion;
  return ion.ion + (ion.charge === 1 ? '⁺' : `(${ion.charge}+)`);
}

function targetNamePrefix(target) {
  const name = (target.protein_name || '').trim();
  return name && name !== target.target_id && !/^\d+$/.test(name) ? ` · ${name}` : '';
}

function LabelFreeReviewRoute({route, onOpen, opening, selection, togglePreview, revision}) {
  const title = route.route === 'ms1' ? 'MS1 (M)' : 'MS2 (Top-N)';
  const bounds = interval(route.start, route.end);
  return <section className={`review-route ${route.route}`} aria-label={title}>
    <div className="review-route-heading">
      <h3>{title}</h3>
      <dl className="review-totals">
        <div><dt>总净面积</dt><dd>{display(route.area, areaFormat)}</dd></div>
        <div><dt>背景面积</dt><dd>{display(route.background, areaFormat)}</dd></div>
        {route.status && <div><dt>状态</dt><dd className={route.status === '待复核' ? 'warning' : undefined}>{route.status}</dd></div>}
      </dl>
      <button type="button" onClick={onOpen} disabled={opening || !route.ions.length}>
        在 Skyline 查看
      </button>
    </div>
    <dl className="review-retention">
      <div><dt>峰顶 RT (min)</dt><dd>{display(route.rt, rtFormat)}</dd></div>
      <div><dt>积分区间 (min)</dt><dd>{bounds}</dd></div>
      {route.ppm != null && <div><dt>平均误差</dt><dd>{display(route.ppm, numberFormat(2))} ppm</dd></div>}
    </dl>
    <table className="review-ion-table" aria-label={title + ' 入选离子'}>
      <thead><tr>
        <th scope="col">入选离子</th>
        <th scope="col" className="numeric">净面积</th>
        <th scope="col" className="numeric">背景面积</th>
        <th scope="col" className="numeric">误差 (ppm)</th>
        <th scope="col" className="numeric">采样点</th>
        <th scope="col">积分图</th>
      </tr></thead>
      <tbody>
        {route.ions.map(ion => {
          const expanded = selection?.ion === ion.ion && selection.charge === ion.charge;
          const peak = ion.peak || {};
          return <React.Fragment key={`${ion.ion}/${ion.charge}`}>
            <tr>
              <td>{formatIonName(ion, route.route)}</td>
              <td className="numeric" title={peak.area ?? undefined}>{display(peak.area, areaFormat)}</td>
              <td className="numeric" title={peak.background ?? undefined}>{display(peak.background, areaFormat)}</td>
              <td className="numeric">{display(peak.ppm, numberFormat(2))}</td>
              <td className="numeric">{peak.points ?? '—'}</td>
              <td><button className="integration-toggle" type="button" aria-expanded={expanded}
                onClick={() => togglePreview(expanded ? null : ion)}>
                {expanded ? '收起' : '看积分'}
              </button></td>
            </tr>
            {expanded && <tr className="integration-preview-row"><td colSpan={6}>
              <IntegrationPreview key={revision ?? 'initial'} selection={selection} revision={revision} />
            </td></tr>}
          </React.Fragment>;
        })}
        {!route.ions.length && <tr><td colSpan={6} className="muted">暂无入选离子</td></tr>}
      </tbody>
    </table>
  </section>;
}

export default function RatioReview() {
  const [ready, setReady] = useState(Boolean(window.pywebview?.api));
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [pinned, setPinned] = useState(true);
  const [opening, setOpening] = useState(false);
  const [selection, setSelection] = useState(null);
  const [targetFilter, setTargetFilter] = useState('');

  useEffect(() => {
    const listener = () => setReady(true);
    window.addEventListener('pywebviewready', listener);
    return () => window.removeEventListener('pywebviewready', listener);
  }, []);

  useEffect(() => {
    if (!ready) return;
    let request = 0;
    const load = () => {
      const id = ++request;
      setError('');
      call('ratio_review_state').then(state => {
        if (id === request) {
          setData(state);
          setTargetFilter('');
          setSelection(null);
        }
      }).catch(e => {
        if (id === request) {
          setData(null);
          setError(e.message || String(e));
        }
      });
    };
    window.addEventListener('ratio-review-context', load);
    load();
    return () => {
      request++;
      window.removeEventListener('ratio-review-context', load);
    };
  }, [ready]);

  async function setOnTop(value) {
    try {
      await call('set_review_on_top', value);
      setPinned(value);
    } catch (e) {
      setError(e.message || String(e));
    }
  }

  async function openSkyline(route, replicate) {
    setOpening(true);
    setError('');
    try {
      const project = route === 'ms1' ? 'ms1/automatic.sky' : 'ms2/automatic.sky';
      await call('open_skyline_ions', data.run_id, project, replicate);
    } catch (e) {
      setError(e.message || String(e));
    } finally {
      setOpening(false);
    }
  }

  const isLabelFree = data?.workflow === 'label_free';
  const visibleTargets = isLabelFree
    ? (data.targets || []).filter(t => !targetFilter || t.target_id === targetFilter)
    : [];

  return <main className="ratio-review-window">
    <header className="ratio-review-header">
      <div>
        <h1>{isLabelFree ? '面积复核' : '比值复核'}</h1>
        {data && <p>{data.run_id} · {data.revision ? '更新后' : '初次积分'} · {data.samples.length} 针{isLabelFree ? ` · ${(data.targets || []).length} 个前体` : ''}</p>}
      </div>
      <div className="review-header-controls">
        {isLabelFree && (data.targets || []).length > 1 && <label className="review-target-filter">
          <span>目标</span>
          <select value={targetFilter} onChange={e => setTargetFilter(e.target.value)}>
            <option value="">全部前体 ({data.targets.length})</option>
            {data.targets.map(t => <option key={t.target_id} value={t.target_id}>
              {t.target_id}{targetNamePrefix(t)} · {t.sequence}
            </option>)}
          </select>
        </label>}
        <label className="review-pin">
          <input type="checkbox" checked={pinned} disabled={!ready} onChange={e => setOnTop(e.target.checked)} />置顶
        </label>
      </div>
    </header>
    {error && <p className="pane-alert error" role="alert">{error}</p>}
    {!data && !error && <p className="empty" role="status">正在读取复核数据…</p>}
    {data && !isLabelFree && <div className="ratio-review-list">
      {data.samples.map(sample => <section className="review-sample pane" key={sample.replicate}>
        <div className="pane-heading">
          <h2>{sample.sample}</h2>
          <span className="review-replicate" title={sample.replicate}>{sample.replicate}</span>
        </div>
        {sample.routes.map(route => <ReviewRoute key={route.route} route={route} opening={opening}
          revision={data.revision}
          selection={selection?.runId === data.run_id && selection.replicate === sample.replicate &&
            selection.route === route.route ? selection : null}
          togglePreview={ion => setSelection(ion ? {runId: data.run_id, replicate: sample.replicate,
            route: route.route, ion: ion.ion, charge: ion.charge} : null)}
          onOpen={() => openSkyline(route.route, sample.replicate)} />)}
      </section>)}
    </div>}
    {data && isLabelFree && <div className="ratio-review-list">
      {visibleTargets.map(target => <section className="review-sample pane" key={target.target_id}>
        <div className="pane-heading">
          <h2>{target.target_id}{targetNamePrefix(target)} · <span className="sequence">{target.sequence}</span> ({target.charge}+)</h2>
          <span className="review-replicate">{target.mod_note || `预期 RT ${display(target.expected_rt, rtFormat)} min`}</span>
        </div>
        {data.samples.map(sample => {
          const entry = sample.targets.find(item => item.target_id === target.target_id);
          if (!entry) return null;
          return <div className="review-lf-sample" key={sample.replicate}>
            <div className="review-lf-sample-bar">
              <strong>{sample.sample}</strong>
              <span className="muted" title={sample.replicate}>{sample.replicate}</span>
              {entry.qc && entry.qc !== '未触发规则' && <span className="warning">{entry.qc}</span>}
            </div>
            {entry.routes.map(route => <LabelFreeReviewRoute key={route.route} route={route} opening={opening}
              revision={data.revision}
              selection={selection?.runId === data.run_id && selection.replicate === sample.replicate &&
                selection.targetId === target.target_id && selection.route === route.route ? selection : null}
              togglePreview={ion => setSelection(ion ? {runId: data.run_id, replicate: sample.replicate,
                targetId: target.target_id, route: route.route, ion: ion.ion, charge: ion.charge} : null)}
              onOpen={() => openSkyline(route.route, sample.replicate)} />)}
          </div>;
        })}
      </section>)}
    </div>}
  </main>;
}

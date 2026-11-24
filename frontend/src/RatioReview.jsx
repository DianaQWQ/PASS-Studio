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

export default function RatioReview() {
  const [ready, setReady] = useState(Boolean(window.pywebview?.api));
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [pinned, setPinned] = useState(true);
  const [opening, setOpening] = useState(false);
  const [selection, setSelection] = useState(null);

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
        if (id === request) setData(state);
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

  return <main className="ratio-review-window">
    <header className="ratio-review-header">
      <div>
        <h1>比值复核</h1>
        {data && <p>{data.run_id} · {data.revision ? '更新后' : '初次积分'} · {data.samples.length} 针</p>}
      </div>
      <label className="review-pin">
        <input type="checkbox" checked={pinned} disabled={!ready} onChange={e => setOnTop(e.target.checked)} />置顶
      </label>
    </header>
    {error && <p className="pane-alert error" role="alert">{error}</p>}
    {!data && !error && <p className="empty" role="status">正在读取复核数据…</p>}
    {data && <div className="ratio-review-list">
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
  </main>;
}

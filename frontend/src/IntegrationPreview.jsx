import React, {useEffect, useRef, useState} from 'react';

const readPreview = (...args) => window.pywebview.api.ratio_integration_preview(...args);
const areaFormat = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2});
const percentFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 1});
const rtFormat = new Intl.NumberFormat('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 4});
const axisFormat = new Intl.NumberFormat('zh-CN', {notation: 'compact', maximumFractionDigits: 2});
const colors = {trace: '#1b516a', net: '#92cadf', background: '#f4bb82', edge: '#596b7c',
  grid: '#e1e7ed', window: 'rgba(146, 202, 223, 0.24)'};

function draw(canvas, curve, low, high, showAreas) {
  const {times, background_curve: background, left, right} = curve;
  const intensities = showAreas ? curve.intensities : curve.smoothed_intensities;
  const {width, height} = canvas.getBoundingClientRect();
  if (width < 80 || height < 60) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext('2d');
  ctx.scale(scale, scale);

  const frame = {left: 44, top: 19, right: width - 11, bottom: height - 35};
  const max = Math.max(1, intensities.reduce((a, b) => Math.max(a, b), 0) * 1.06);
  const min = showAreas ? 0 : intensities.reduce((a, b) => Math.min(a, b), 0);
  const x = time => frame.left + (time - low) / (high - low) * (frame.right - frame.left);
  const y = value => frame.bottom - (value - min) / (max - min) * (frame.bottom - frame.top);
  ctx.font = '10px "Segoe UI", "Microsoft YaHei", sans-serif';
  ctx.fillStyle = colors.edge;
  ctx.textBaseline = 'middle';
  ctx.fillText('强度', 6, 8);
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const value = min + (max - min) * i / 4;
    ctx.strokeStyle = colors.grid;
    ctx.beginPath();
    ctx.moveTo(frame.left, y(value));
    ctx.lineTo(frame.right, y(value));
    ctx.stroke();
    ctx.fillText(axisFormat.format(value), frame.left - 4, y(value));
  }
  ctx.textAlign = 'center';
  const ticks = Math.max(3, Math.floor((width - 55) / 65));
  for (let i = 0; i < ticks; i++) {
    const t = low + (high - low) * i / (ticks - 1);
    ctx.fillText(rtFormat.format(t), Math.min(width - 25, x(t)), frame.bottom + 10);
  }
  ctx.fillText('RT (min)', (frame.left + frame.right) / 2, height - 8);

  ctx.save();
  ctx.beginPath();
  ctx.rect(frame.left, frame.top, frame.right - frame.left, frame.bottom - frame.top);
  ctx.clip();
  function fill(lower, upper, color) {
    ctx.beginPath();
    ctx.moveTo(x(times[left]), y(lower(left)));
    for (let i = left; i <= right; i++) ctx.lineTo(x(times[i]), y(upper(i)));
    for (let i = right; i >= left; i--) ctx.lineTo(x(times[i]), y(lower(i)));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
  }
  if (showAreas) {
    const base = index => background[index - left];
    fill(() => 0, base, colors.background);
    fill(base, index => intensities[index], colors.net);
  } else {
    ctx.fillStyle = colors.window;
    ctx.fillRect(x(times[left]), frame.top, x(times[right]) - x(times[left]), frame.bottom - frame.top);
  }
  ctx.strokeStyle = colors.edge;
  ctx.setLineDash([4, 4]);
  for (const index of [left, right]) {
    ctx.beginPath();
    ctx.moveTo(x(times[index]), frame.top);
    ctx.lineTo(x(times[index]), frame.bottom);
    ctx.stroke();
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = colors.trace;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(x(times[0]), y(intensities[0]));
  times.slice(1).forEach((time, i) => ctx.lineTo(x(time), y(intensities[i + 1])));
  ctx.stroke();
  for (const index of [left, right]) {
    ctx.beginPath();
    ctx.arc(x(times[index]), y(intensities[index]), 3, 0, 2 * Math.PI);
    ctx.fillStyle = '#fff';
    ctx.fill();
    ctx.stroke();
  }
  ctx.restore();
}

function Trace({trace, low, high, showAreas}) {
  const canvas = useRef(null);
  const {label, peak, curve} = trace;
  const name = label === 'light' ? '轻标' : label === 'heavy' ? '重标' : '目标峰';
  const gross = peak?.area != null && peak.background != null ? peak.area + peak.background : null;
  const share = gross > 0 ? peak.background / gross : null;
  const totals = [
    ['总面积', gross], ['净面积', peak?.area], ['背景面积', peak?.background], ['背景占比', share, percentFormat],
  ];

  useEffect(() => {
    if (!curve) return;
    const node = canvas.current;
    const render = () => draw(node, curve, low, high, showAreas);
    const observer = new ResizeObserver(render);
    observer.observe(node);
    render();
    return () => observer.disconnect();
  }, [curve, low, high, showAreas]);

  return <section className="integration-trace" aria-label={name}>
    <h4>{name}</h4>
    <dl className="integration-numbers">
      {totals.map(([title, value, format = areaFormat]) => <div key={title}>
        <dt>{title}</dt><dd>{value == null ? '—' : format.format(value)}</dd>
      </div>)}
    </dl>
    {curve ? <>
      <p>积分区间 {rtFormat.format(peak.start)}–{rtFormat.format(peak.end)} min</p>
      <canvas ref={canvas} role="img" aria-label={name + (showAreas
        ? '的未平滑色谱、积分边界和填色面积' : '的平滑色谱和积分边界')} />
    </> : <p className="integration-unavailable">
      {peak?.start != null && peak?.end != null ? '缺少可与保存结果核对的色谱与面积数据。' : '此离子没有保存积分区间。'}
    </p>}
  </section>;
}

export default function IntegrationPreview({selection, revision}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [showAreas, setShowAreas] = useState(false);
  useEffect(() => {
    let active = true;
    readPreview(selection.runId, revision, selection.replicate, selection.route,
      selection.ion, selection.charge, selection.targetId ?? null)
      .then(value => { if (active) setData(value); })
      .catch(e => { if (active) setError(e.message || String(e)); });
    return () => { active = false; };
  }, [selection, revision]);
  if (error) return <p className="integration-unavailable" role="alert">{error}</p>;
  if (!data) return <p className="integration-unavailable" role="status">正在读取积分色谱…</p>;
  const hasCurves = data.traces.some(trace => trace.curve);
  const single = data.traces.length === 1;
  return <div className="integration-preview">
    {hasCurves && <div className="integration-mode" role="group" aria-label="积分图显示">
      <button type="button" aria-pressed={!showAreas} onClick={() => setShowAreas(false)}>平滑色谱</button>
      <button type="button" aria-pressed={showAreas} onClick={() => setShowAreas(true)}>面积与背景</button>
    </div>}
    <div className={'integration-traces' + (single ? ' single' : '')}>
      {data.traces.map(trace => <Trace key={trace.label} trace={trace} low={data.low} high={data.high}
        showAreas={showAreas} />)}
    </div>
    {hasCurves && <div className="integration-legend">
      <span className="xic">{showAreas ? '未平滑色谱' : '9 点 Savitzky–Golay 平滑'}</span>
      <span className="edge">积分边界</span>
      {showAreas && <><span className="background">扣除的背景面积</span><span className="net">{data.workflow === 'label_free' ? '计入定量的净面积' : '计入 L/H 的净面积'}</span></>}
    </div>}
  </div>;
}

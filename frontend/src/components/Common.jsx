import React, {useEffect, useRef} from 'react';
import {labels, numericColumns, routes, statuses} from '../constants';

export function Table({rows, columns, empty = '暂无数据', columnLabels = {}, routeLabels = routes}) {
  return (
    <div className="table-scroll" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {columns.map(key => (
              <th key={key} scope="col" className={numericColumns.has(key) ? 'numeric' : undefined}>
                {columnLabels[key] || labels[key] || key}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map(key => {
                const value = row[key];
                const display =
                  key === 'route'
                    ? routeLabels[value] || value
                    : key === 'label'
                      ? {light: '轻标', heavy: '重标'}[value] || value
                      : value;
                const tone = key === 'status' ? (value === '齐全' ? 'valid' : 'error') : '';
                const classes = [
                  numericColumns.has(key) ? 'numeric' : '',
                  key === 'sequence' ? 'sequence' : '',
                  key === 'qc' && value?.includes('待复核') ? 'warning' : '',
                  tone,
                ]
                  .filter(Boolean)
                  .join(' ');
                return (
                  <td key={key} title={String(value ?? '')} className={classes}>
                    {numericColumns.has(key) &&
                    value != null &&
                    value !== '' &&
                    Number.isFinite(Number(value))
                      ? Number(Number(value).toPrecision(8)).toString()
                      : display}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="empty">{empty}</p>}
    </div>
  );
}

export function PathField({
  name,
  value,
  change,
  pick,
  multi,
  disabled,
  placeholder = '选择文件或粘贴完整路径',
}) {
  return (
    <div className="path-field">
      <label>
        <span>{name}</span>
        {multi ? (
          <textarea
            rows={3}
            value={value}
            disabled={disabled}
            onChange={e => change(e.target.value)}
            placeholder="每行一个 .d 文件夹路径"
            spellCheck={false}
          />
        ) : (
          <input
            value={value}
            disabled={disabled}
            onChange={e => change(e.target.value)}
            placeholder={placeholder}
            spellCheck={false}
          />
        )}
      </label>
      <button type="button" onClick={pick} disabled={disabled} aria-label={`浏览${name}`}>
        浏览…
      </button>
    </div>
  );
}

export function Pane({title, detail, className = '', children}) {
  return (
    <section className={`pane ${className}`}>
      <div className="pane-heading">
        <h2>{title}</h2>
        {detail && <span>{detail}</span>}
      </div>
      {children}
    </section>
  );
}

export function DeleteDialog({title, description, item, confirmLabel, cancel, confirm}) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="delete-result-dialog"
      aria-labelledby="delete-result-title"
      aria-describedby="delete-result-description"
      onCancel={event => {
        event.preventDefault();
        cancel();
      }}
    >
      <h2 id="delete-result-title">{title}</h2>
      <p id="delete-result-description">{description}</p>
      <p className="delete-result-path">{item}</p>
      <div className="inline-actions">
        <button type="button" autoFocus onClick={cancel}>
          取消
        </button>
        <button type="button" className="danger" onClick={confirm}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}

export function RunPanel({job, cancel, results}) {
  const importedLabel = job ? `${job.completed} / ${job.total} 针` : '—';
  return (
    <Pane title="当前运行">
      <div className="pane-body">
        <dl className="properties">
          <div>
            <dt>状态</dt>
            <dd className={job?.status === 'failed' ? 'error' : ''}>
              {job ? statuses[job.status] : '空闲'}
            </dd>
          </div>
          <div>
            <dt>已导入</dt>
            <dd>{importedLabel}</dd>
          </div>
          {job && (
            <div>
              <dt>阶段</dt>
              <dd>{job.stage}</dd>
            </div>
          )}
          {job?.integration_algorithm && (
            <div>
              <dt>积分算法</dt>
              <dd>{job.integration_algorithm.name}</dd>
            </div>
          )}
          {job?.output_folder && (
            <div>
              <dt>结果目录</dt>
              <dd>{job.output_folder}</dd>
            </div>
          )}
        </dl>
        {job && (
          <>
            <progress max={job.total || 1} value={job.completed} aria-label="已导入针数" />
            {job.error && (
              <p role="alert" className="error">
                {job.error}
              </p>
            )}
            <div className="inline-actions">
              {job.status === 'running' ? (
                <button onClick={cancel}>取消运行</button>
              ) : (
                <button onClick={results}>查看运行记录</button>
              )}
            </div>
          </>
        )}
      </div>
    </Pane>
  );
}

export function LogDock({open, setOpen, log, live}) {
  const content = useRef(null);
  useEffect(() => {
    if (open && live && content.current) content.current.scrollTop = content.current.scrollHeight;
  }, [open, live, log]);
  return (
    <section className="log-dock">
      <button
        className="dock-heading"
        type="button"
        aria-expanded={open}
        aria-controls="skyline-log"
        onClick={() => setOpen(!open)}
      >
        <span className={open ? 'chevron expanded' : 'chevron'} aria-hidden="true" />
        运行日志
      </button>
      <pre id="skyline-log" aria-label="运行日志" tabIndex={0} ref={content} hidden={!open}>
        {log || (live ? '等待命令输出…' : '暂无日志')}
      </pre>
    </section>
  );
}

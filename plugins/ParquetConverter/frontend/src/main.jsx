import React, {useCallback, useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

const number = value => new Intl.NumberFormat('zh-CN').format(value);
const states = {
  queued: '等待转换', writing: '写入工作表', packaging: '打包工作簿',
  done: '已完成', failed: '失败', cancelled: '已取消',
};
const taskStates = {
  running: '转换中', cancelling: '正在取消', done: '转换完成',
  partial: '任务结束，有文件失败', cancelled: '已取消',
};

function api() {
  return window.pywebview?.api;
}

function sizeLabel(bytes) {
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = bytes ? Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 3) : 0;
  return `${(bytes / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function displayCell(value) {
  if (value == null) return '';
  if (typeof value === 'boolean') return value ? 'TRUE' : 'FALSE';
  return String(value);
}

function Pane({title, details, className = '', children}) {
  return <section className={`pane ${className}`}>
    <div className="pane-heading"><h2>{title}</h2>{details && <span>{details}</span>}</div>
    {children}
  </section>;
}

function FileList({files, activePath, setActivePath, jobs, busy, remove}) {
  if (!files.length) {
    return <div className="drop-zone">将 Parquet 文件或文件夹拖到窗口，也可以使用上方按钮添加。</div>;
  }
  return <div className="table-scroll">
    <table className="file-table">
      <thead><tr><th>文件</th><th>数据行</th><th>列</th><th>工作表</th><th>大小</th><th>状态</th><th>操作</th></tr></thead>
      <tbody>{files.map(file => {
        const job = jobs.get(file.path);
        return <tr key={file.path} className={file.path === activePath ? 'selected' : ''}>
          <td><button className="file-name" onClick={() => setActivePath(file.path)}
            aria-pressed={file.path === activePath} title={file.path}>{file.name}</button></td>
          <td className="numeric">{file.error ? '—' : number(file.total)}</td>
          <td className="numeric">{file.error ? '—' : number(file.columns)}</td>
          <td className="numeric">{file.error ? '—' : number(file.sheets)}</td>
          <td className="numeric">{file.error ? '—' : sizeLabel(file.bytes)}</td>
          <td className={file.error || job?.stage === 'failed' ? 'error' : ''} title={job?.error || file.error}>
            {file.error ? '读取失败' : (states[job?.stage] || '待转换')}
          </td>
          <td><button disabled={busy} onClick={() => remove(file.path)} aria-label={`移除 ${file.name}`}>移除</button></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

function Preview({file, preview}) {
  const error = file?.error || preview?.error;
  return <Pane title="数据预览" className="preview-pane"
    details={preview?.rows ? `前 ${preview.rows.length} 行 · ${preview.columns.length} 列` : undefined}>
    {!file && <p className="empty">添加文件后可在这里查看列名、字段类型和前 30 行。</p>}
    {error && <p className="empty error">{error}</p>}
    {file && !preview && !error && <p className="empty">正在读取预览…</p>}
    {preview?.columns && <div className="table-scroll" tabIndex="0" aria-label="数据预览表">
      <table className="preview-table">
        <thead><tr><th scope="col">行</th>{preview.columns.map((column, index) =>
          <th key={index} scope="col" title={column.type}>{column.name}<small>{column.type}</small></th>)}</tr></thead>
        <tbody>{preview.rows.map((row, index) => <tr key={index}>
          <th scope="row">{number(index + 1)}</th>{row.map((value, column) => {
            const text = displayCell(value);
            return <td key={column} title={text}>{text}</td>;
          })}
        </tr>)}</tbody>
      </table>
      {!preview.rows.length && <p className="empty">该文件没有数据行。</p>}
    </div>}
  </Pane>;
}

function Progress({job, busy, wrap}) {
  const current = job?.files.find(file => ['writing', 'packaging'].includes(file.stage));
  const outputs = job?.files.filter(file => file.output) ?? [];
  return <Pane title="转换进度" details={job ? `${outputs.length} / ${job.files.length} 个文件` : undefined}>
    <div className="pane-body">
      <div className="status" aria-live="polite">{taskStates[job?.status] || '等待开始'}</div>
      {current && <>
        <div className="current-file" title={current.name}>{current.name}</div>
        <progress
          aria-label="当前文件进度" max={current.total || 1}
          value={current.stage === 'packaging' ? undefined : current.written}
        />
        <div className="rows-written">
          {states[current.stage]} · {number(current.written)} / {number(current.total)} 行
        </div>
      </>}
      {outputs.length > 0 && <ul className="outputs">{outputs.map(({output}) =>
        <li key={output}><button onClick={() => wrap(() => api().open_output(output))} title={output}>
          {output.split(/[\\/]/).at(-1)}
        </button></li>)}</ul>}
      {job && !busy && outputs.length > 0 &&
        <button onClick={() => wrap(() => api().open_output())}>打开输出文件夹</button>}
    </div>
  </Pane>;
}

function App() {
  const [ready, setReady] = useState(Boolean(api()));
  const [files, setFiles] = useState([]);
  const [activePath, setActivePath] = useState('');
  const [preview, setPreview] = useState(null);
  const [output, setOutput] = useState('');
  const [job, setJob] = useState(null);
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const busy = starting || ['running', 'cancelling'].includes(job?.status);
  const activeFile = files.find(file => file.path === activePath);
  const jobs = new Map(job?.files.map(file => [file.path, file]) ?? []);
  const eligible = files.filter(file => !file.error);

  const wrap = useCallback(async action => {
    setError('');
    try {
      return await action();
    } catch (failure) {
      setError(failure.message || String(failure));
      return undefined;
    }
  }, []);

  const add = useCallback(async paths => {
    if (!paths?.length) return;
    const incoming = await api().inspect(paths);
    if (!incoming.length) throw new Error('所选位置没有 Parquet 文件。');
    setFiles(existing => {
      const byPath = new Map(existing.map(file => [file.path, file]));
      for (const file of incoming) byPath.set(file.path, file);
      return [...byPath.values()];
    });
    setActivePath(existing => existing || incoming[0].path);
  }, []);

  useEffect(() => {
    const connected = () => setReady(true);
    window.addEventListener('pywebviewready', connected);
    return () => window.removeEventListener('pywebviewready', connected);
  }, []);

  useEffect(() => {
    const dropped = event => {
      if (ready && !busy) wrap(() => add(event.detail));
    };
    window.addEventListener('parquet-drop', dropped);
    return () => window.removeEventListener('parquet-drop', dropped);
  }, [ready, busy, wrap, add]);

  useEffect(() => {
    let disposed = false;
    setPreview(null);
    if (activeFile && !activeFile.error) {
      api().preview(activeFile.path).then(
        data => { if (!disposed) setPreview(data); },
        failure => { if (!disposed) setPreview({error: failure.message || String(failure)}); },
      );
    }
    return () => { disposed = true; };
  }, [activeFile]);

  useEffect(() => {
    if (!busy || starting) return;
    let disposed = false;
    let timer;
    const poll = async () => {
      try {
        const state = await api().status();
        if (disposed) return;
        setJob(state);
        if (['running', 'cancelling'].includes(state?.status)) timer = setTimeout(poll, 500);
      } catch (failure) {
        if (!disposed) {
          setError(failure.message || String(failure));
          timer = setTimeout(poll, 1000);
        }
      }
    };
    timer = setTimeout(poll, 350);
    return () => { disposed = true; clearTimeout(timer); };
  }, [busy, starting]);

  function select(kind) {
    wrap(async () => add(await (kind === 'files' ? api().pick_files() : api().pick_folder())));
  }

  function remove(path) {
    const remaining = files.filter(file => file.path !== path);
    setFiles(remaining);
    if (activePath === path) setActivePath(remaining[0]?.path || '');
  }

  async function start() {
    setStarting(true);
    try {
      const state = await wrap(() => api().start(eligible.map(file => file.path), output.trim()));
      if (state) setJob(state);
    } finally {
      setStarting(false);
    }
  }

  return <div className="shell" onDragOver={event => event.preventDefault()} onDrop={event => event.preventDefault()}>
    <header className="workspace-header">
      <h1>Parquet 转 Excel</h1>
    </header>
    {error && <div className="notice error" role="alert">{error}</div>}
    <main className="workspace">
      <div className="data-panes">
        <Pane title="源文件" details={files.length ? `${files.length} 个文件` : undefined} className="source-pane">
          <div className="toolbar">
            <button disabled={!ready || busy} onClick={() => select('files')}>添加文件…</button>
            <button disabled={!ready || busy} onClick={() => select('folder')}>添加文件夹…</button>
          </div>
          <FileList files={files} activePath={activePath} setActivePath={setActivePath}
            jobs={jobs} busy={busy} remove={remove} />
        </Pane>
        <Preview file={activeFile} preview={preview} />
      </div>
      <aside className="inspector" aria-label="导出设置和进度">
        <Pane title="导出 Excel">
          <div className="pane-body settings">
            <label htmlFor="output-folder">输出文件夹</label>
            <div className="field">
              <input id="output-folder" value={output} onChange={event => setOutput(event.target.value)}
                disabled={busy} placeholder="选择文件夹或粘贴路径" />
              <button disabled={!ready || busy} onClick={() => wrap(async () => {
                const folder = await api().pick_folder();
                if (folder.length) setOutput(folder[0]);
              })}>浏览…</button>
            </div>
            <p className="muted">每个 Parquet 生成一个 Excel。超过工作表行数上限时自动分表。</p>
            <div className="actions">
              <button className="primary" disabled={!ready || busy || !eligible.length || !output.trim()}
                onClick={start}>开始转换</button>
              {busy && <button disabled={job?.status !== 'running'} onClick={() => wrap(() => api().cancel())}>取消</button>}
            </div>
          </div>
        </Pane>
        <Progress job={job} busy={busy} wrap={wrap} />
        <Pane title="日志" className="log-pane">
          <pre role="log" tabIndex="0">{job?.log.join('\n') || '转换记录将在这里显示。'}</pre>
        </Pane>
      </aside>
    </main>
    <footer>{ready ? '本地转换 · .xlsx' : '正在连接桌面服务…'}</footer>
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);

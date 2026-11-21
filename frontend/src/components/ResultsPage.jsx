import React, {useEffect, useState} from 'react';
import {
  bounds,
  call,
  comparisonColumns,
  ionLevels,
  ionSelectionLabel,
  ms1ExtractionLabels,
  oxtColumns,
  resultColumns,
  routes,
  rtInterval,
  shownNumber,
  statuses,
} from '../constants';
import {Pane, RunPanel, Table} from './Common';

function RatioPlot({id, status, updated}) {
  const [source, setSource] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (status !== 'complete') return;
    let active = true;
    setSource('');
    setError('');
    call('ratio_plot', id, updated)
      .then(data => {
        if (active) setSource(data);
      })
      .catch(e => {
        if (active) setError(e.message || String(e));
      });
    return () => {
      active = false;
    };
  }, [id, status, updated]);

  if (status !== 'complete') {
    return (
      <p className="empty">
        {status === 'running' ? '任务完成后显示比值图。' : '此运行暂无比值图。'}
      </p>
    );
  }
  if (error) {
    return (
      <p className="pane-alert error" role="alert">
        {error}
      </p>
    );
  }
  if (!source) {
    return (
      <p className="empty" role="status">
        正在读取比值图…
      </p>
    );
  }
  return (
    <div className="result-plot">
      <img
        src={source}
        alt="各样本的 MS1 和 MS2 轻标／重标峰面积比"
        onError={() => setError('无法显示此任务的比值图。')}
      />
    </div>
  );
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
    ions:
      row.before_ions === row.after_ions
        ? row.after_ions || '—'
        : `${row.before_ions || '—'} → ${row.after_ions || '—'}`,
  }));
  const detail =
    update && `${rows.length} 项有变化 · ${new Date(update.saved_at).toLocaleString('zh-CN')}`;
  return (
    <Pane
      title="积分改动对比"
      detail={detail}
      className={`integration-comparison ${update ? 'has-update' : ''}`}
    >
      {update ? (
        <>
          <Table
            rows={rows}
            columns={Object.keys(comparisonColumns)}
            columnLabels={comparisonColumns}
            empty="更新后的积分与初次积分一致。"
          />
          <div className="command-bar comparison-actions">
            <button type="button" onClick={showPlot}>
              查看更新后的比值图
            </button>
          </div>
        </>
      ) : (
        <p className="empty">在 Skyline 保存积分边界后，点击右侧对应工程的「更新积分」。</p>
      )}
    </Pane>
  );
}

function SkylineProject({
  id,
  project,
  showSelected,
  openGeneric,
  revision,
  action,
  sync,
  updating,
}) {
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
    call('skyline_ion_groups', id, path)
      .then(value => {
        if (active) setGroups(value);
      })
      .catch(error => {
        if (active) setLoadError(error.message || String(error));
      });
    return () => {
      active = false;
    };
  }, [id, path, showSelected, revision]);
  const open = () =>
    action(async () => {
      setOpening(true);
      try {
        await call('open_skyline_ions', id, path, chosen.replicate);
      } finally {
        setOpening(false);
      }
    });
  return (
    <div className="method">
      <strong>{project.title || `${project.template.name} v${project.template.version}`}</strong>
      <p className="muted">
        {project.replicates.length} 针 · {path}
      </p>
      {showSelected && (
        <div className="project-ion-groups">
          {groups && groups.length > 1 ? (
            <label>
              入选离子组合{' '}
              <select value={chosen.replicate} onChange={event => setReplicate(event.target.value)}>
                {groups.map(group => (
                  <option key={group.replicate} value={group.replicate}>
                    {describe(group)} · {group.samples.join('、')}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <p className={loadError ? 'error' : 'muted'}>
              {loadError || (chosen ? describe(chosen) : groups ? '暂无入选离子' : '正在读取入选离子…')}
            </p>
          )}
        </div>
      )}
      <div className="project-actions">
        {showSelected && (
          <button type="button" disabled={!chosen || opening || !!updating} onClick={open}>
            {opening ? '正在生成工程…' : '查看入选离子'}
          </button>
        )}
        {openGeneric && (
          <button type="button" onClick={() => action(() => call('open_result', id, path))}>
            在 Skyline 中打开
          </button>
        )}
        {showSelected && (
          <>
            <button
              type="button"
              disabled={!chosen || opening || !!updating}
              onClick={() => sync(path, chosen.replicate)}
            >
              {updating === path ? '更新中…' : '更新积分'}
            </button>
            <button
              type="button"
              disabled={!chosen || opening || !!updating}
              onClick={() => sync(path, chosen.replicate, true)}
              title="读取在 Skyline 中另存的入选离子工程"
            >
              选择 .sky…
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export function ResultsPage({
  history,
  selected,
  setSelected,
  current,
  deleting,
  canDelete,
  setDeleteTarget,
  action,
  setMessage,
  hasRatioPlot,
  integrationUpdate,
  resultMode,
  setResultMode,
  useUpdated,
  originalView,
  setOriginalView,
  result,
  offset,
  setOffset,
  updatingProject,
  syncIntegrations,
  running,
  job,
  navigate,
}) {
  const resultAlgorithm = current?.integration_algorithm;
  const resultQuantitation = current?.quantitation || resultAlgorithm;
  const customResult = !!resultAlgorithm && resultAlgorithm.id !== 'skyline';
  const routeLabels = customResult
    ? {ms1: `MS1 ${resultAlgorithm.name}`, ms2_auto: `MS2 ${resultAlgorithm.name}`}
    : routes;
  const customColumns = customResult
    ? {ms1_ratio: 'MS1 试算 L/H', ms2_auto_ratio: 'MS2 试算 L/H'}
    : {};
  const preferredColumns = (hasRatioPlot ? oxtColumns : resultColumns)[resultMode] || [];
  const resultOrder = preferredColumns.filter(key => result.columns.includes(key));
  const orderedColumns = resultOrder.length
    ? [...resultOrder, ...result.columns.filter(key => !resultOrder.includes(key))]
    : preferredColumns;

  return (
    <>
      <div className="data-panes">
        <Pane title="历史任务" className="history-pane">
          <div className="command-bar">
            <label className="history-selector">
              <span>选择运行</span>
              <select
                value={selected}
                onChange={e => setSelected(e.target.value)}
                disabled={!history.length}
              >
                {!history.length && <option value="">暂无运行记录</option>}
                {history.map(h => (
                  <option key={h.id} value={h.id}>
                    {h.id} · {statuses[h.status]}
                    {h.status !== 'unavailable' && ` · ${h.completed}/${h.total} 针`}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              disabled={!current || deleting}
              onClick={() => action(() => call('open_result', selected, 'folder'))}
            >
              打开结果目录
            </button>
            <button
              type="button"
              disabled={!canDelete || deleting || !!updatingProject}
              onClick={() => setDeleteTarget(current)}
            >
              {deleting ? '正在删除…' : '删除结果…'}
            </button>
            <button
              type="button"
              disabled={current?.status !== 'complete' || deleting}
              onClick={() =>
                action(async () => {
                  const path = await call('export', selected);
                  if (path) setMessage('报告已导出至 ' + path);
                })
              }
            >
              导出报告…
            </button>
            {current?.workflow === 'oxt' && (
              <button
                type="button"
                disabled={current.status !== 'complete' || deleting}
                onClick={() =>
                  action(async () => {
                    const path = await call(
                      'export_ratio_plot',
                      selected,
                      !!integrationUpdate && (resultMode !== 'plot' || useUpdated),
                    );
                    if (path) setMessage('比值图已导出至 ' + path);
                  })
                }
              >
                导出比值图…
              </button>
            )}
          </div>
          {current?.error && (
            <div className="pane-alert error" role="alert">
              {current.error}
            </div>
          )}
          {current?.ratio_plot_error && (
            <div className="pane-alert warning" role="status">
              比值图生成失败。{current.ratio_plot_error}
            </div>
          )}
        </Pane>
        <section className="pane fill-pane results-pane" aria-label="定量结果">
          <div className="grid-tabs" role="tablist" aria-label="结果视图">
            {(hasRatioPlot
              ? [
                  ['quant', '轻/重比值'],
                  ['fragments', '离子峰面积'],
                  ['plot', '比值图'],
                ]
              : [
                  ['quant', '前体定量'],
                  ['fragments', '碎片峰面积'],
                ]
            ).map(([key, label]) => (
              <button
                key={key}
                id={'result-tab-' + key}
                role="tab"
                aria-selected={resultMode === key}
                aria-controls="result-grid"
                onClick={() => setResultMode(key)}
              >
                {label}
              </button>
            ))}
          </div>
          <div
            className="result-grid"
            id="result-grid"
            role="tabpanel"
            aria-labelledby={'result-tab-' + resultMode}
          >
            {integrationUpdate && resultMode !== 'quant' && (
              <div className="command-bar revision-view" role="group" aria-label="积分版本">
                <button
                  type="button"
                  aria-pressed={originalView}
                  onClick={() => setOriginalView(true)}
                >
                  初次积分
                </button>
                <button
                  type="button"
                  aria-pressed={!originalView}
                  onClick={() => setOriginalView(false)}
                >
                  更新后
                </button>
              </div>
            )}
            {resultMode === 'plot' ? (
              <RatioPlot
                key={`${selected}-${useUpdated ? integrationUpdate.revision : 'initial'}`}
                id={selected}
                status={current.status}
                updated={useUpdated}
              />
            ) : (
              <>
                <Table
                  rows={current?.status === 'complete' ? result.rows : []}
                  columns={orderedColumns}
                  columnLabels={customColumns}
                  routeLabels={routeLabels}
                  empty={
                    current?.status === 'complete' ? '正在读取结果…' : '此运行暂无定量结果。'
                  }
                />
                {current?.status === 'complete' && (
                  <div className="command-bar pagination">
                    <span>
                      {result.total ??
                        (resultMode === 'quant' ? current.quant_rows : current.fragment_rows)}{' '}
                      行
                    </span>
                    <button
                      type="button"
                      disabled={offset === 0}
                      onClick={() => setOffset(offset - 100)}
                    >
                      上一页
                    </button>
                    <span>第 {offset / 100 + 1} 页</span>
                    <button
                      type="button"
                      disabled={!result.more}
                      onClick={() => setOffset(offset + 100)}
                    >
                      下一页
                    </button>
                  </div>
                )}
              </>
            )}
            {hasRatioPlot && current?.status === 'complete' && resultMode === 'quant' && (
              <IntegrationComparison
                update={integrationUpdate}
                showPlot={() => {
                  setOriginalView(false);
                  setResultMode('plot');
                }}
              />
            )}
          </div>
        </section>
      </div>
      <aside className="inspector" aria-label="运行详情">
        <Pane title="运行详情">
          {current ? (
            <div className="pane-body">
              <dl className="properties">
                <div>
                  <dt>运行编号</dt>
                  <dd>{current.id}</dd>
                </div>
                <div>
                  <dt>状态</dt>
                  <dd>{statuses[current.status]}</dd>
                </div>
                {current.status !== 'unavailable' && (
                  <div>
                    <dt>已导入</dt>
                    <dd>
                      {current.completed} / {current.total} 针
                    </dd>
                  </div>
                )}
                <div>
                  <dt>阶段</dt>
                  <dd>{current.stage}</dd>
                </div>
                {resultAlgorithm && (
                  <div>
                    <dt>积分算法</dt>
                    <dd>{resultAlgorithm.name}</dd>
                  </div>
                )}
                {hasRatioPlot &&
                  resultQuantitation &&
                  ionLevels.map(([level, type]) => (
                    <div key={level}>
                      <dt>
                        {level.toUpperCase()} 定量{type}
                      </dt>
                      <dd>{ionSelectionLabel(level, resultQuantitation)}</dd>
                    </div>
                  ))}
                {current.quantitation && (
                  <div>
                    <dt>MS1 色谱提取</dt>
                    <dd>{ms1ExtractionLabels[current.quantitation.ms1_extraction]}</dd>
                  </div>
                )}
                {current.quantitation?.ms2_ppm != null && (
                  <div>
                    <dt>MS2 色谱提取</dt>
                    <dd>Centroided {current.quantitation.ms2_ppm} ppm</dd>
                  </div>
                )}
                {current.rt_file && (
                  <div>
                    <dt>采集预设</dt>
                    <dd>{current.rt_file}</dd>
                  </div>
                )}
                {current.rt_search_window && (
                  <div>
                    <dt>RT 搜峰范围</dt>
                    <dd>{rtInterval(...current.rt_search_window)} min</dd>
                  </div>
                )}
                {current.output_folder && (
                  <div>
                    <dt>结果目录</dt>
                    <dd>{current.output_folder}</dd>
                  </div>
                )}
                {current.skyline_version && (
                  <div>
                    <dt>Skyline</dt>
                    <dd>{current.skyline_version}</dd>
                  </div>
                )}
              </dl>
            </div>
          ) : (
            <p className="empty">请选择一条运行记录。</p>
          )}
        </Pane>
        <Pane title="Skyline 工程">
          {!current?.projects.length && <p className="empty">暂无工程。</p>}
          {current?.projects.map(project => (
            <SkylineProject
              key={`${selected}/${project.path}`}
              id={selected}
              project={project}
              showSelected={hasRatioPlot && current.status === 'complete'}
              openGeneric={!hasRatioPlot}
              revision={integrationUpdate?.revision}
              action={action}
              sync={syncIntegrations}
              updating={updatingProject}
            />
          ))}
        </Pane>
        {running && (
          <RunPanel
            job={job}
            cancel={() => action(() => call('cancel'))}
            results={() => navigate('结果', job.id)}
          />
        )}
      </aside>
    </>
  );
}

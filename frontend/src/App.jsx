import React, {useEffect, useState} from 'react';
import {version} from '../package.json';
import {DeleteDialog, LogDock} from './components/Common';
import {ResultsPage} from './components/ResultsPage';
import {TaskPage} from './components/TaskPage';
import {TemplatesPage} from './components/TemplatesPage';
import {call, emptyPreview, pages, statuses} from './constants';

export function App() {
  const [ready, setReady] = useState(Boolean(window.pywebview?.api));
  const [page, setPage] = useState('新建任务');
  const [pathsText, setPaths] = useState('');
  const [target, setTarget] = useState('');
  const [sampleInputs, setSampleInputs] = useState({});
  const [targetSample, setTargetSample] = useState('');
  const [rtSchedule, setRtSchedule] = useState('');
  const [outputDirectory, setOutputDirectory] = useState('');
  const [defaultOutput, setDefaultOutput] = useState('');
  const [integrationAlgorithms, setIntegrationAlgorithms] = useState([]);
  const [algorithmId, setAlgorithmId] = useState('skyline');
  const [ionRankLimits, setIonRankLimits] = useState({});
  const [ionRanks, setIonRanks] = useState({});
  const [ms1Extraction, setMs1Extraction] = useState('template');
  const [ms2Ppm, setMs2Ppm] = useState(null);
  const [manualTemplateId, setManualTemplateId] = useState('');
  const [preview, setPreview] = useState(emptyPreview);
  const [presetFile, setPresetFile] = useState('');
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
  const [templateToDelete, setTemplateToDelete] = useState(null);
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
  const analysisPercent =
    job?.status === 'complete'
      ? 100
      : job?.progress_total
        ? Math.min(
            99,
            Math.floor(
              (100 * ((job.progress_steps || 0) + (job.progress_active || 0))) /
                job.progress_total,
            ),
          )
        : 0;
  const skylineVersion = skylineInfo?.version;
  const skylineStatus = !skylineInfo
    ? '正在检索 Skyline 版本…'
    : skylineVersion
      ? skylineVersion.split('\n')[0]
      : skylineInfo.error
        ? 'Skyline 版本读取失败'
        : '未找到 SkylineCmd';
  const current = history.find(item => item.id === selected);
  const canDelete =
    current?.output_folder && ['complete', 'failed', 'cancelled'].includes(current.status);
  const hasRatioPlot = current?.workflow === 'oxt';
  const resultMode = requestedResultMode === 'plot' && !hasRatioPlot ? 'quant' : requestedResultMode;
  const integrationUpdate =
    current?.status === 'complete' && hasRatioPlot ? savedUpdates[selected] : null;
  const useUpdated = !!integrationUpdate && !originalView && resultMode !== 'quant';
  const activeLog = page === '结果' && current?.id !== job?.id ? historyLog : logs;
  const paths = pathsText
    .split(/\r?\n/)
    .map(p => p.trim().replace(/^"(.*)"$/, '$1'))
    .filter(Boolean);
  const targetPath = target.trim().replace(/^"(.*)"$/, '$1');
  const rtPath = rtSchedule.trim().replace(/^"(.*)"$/, '$1');
  const invalid = preview.samples.some(sample => sample.missing.length || sample.error);
  const manualTemplate = templates.find(
    template => template.id === manualTemplateId && template.enabled !== false,
  );
  const oxtOptions = manualTemplate?.workflow === 'oxt';
  const activeAlgorithmId = oxtOptions ? algorithmId : 'skyline';
  const effectiveMs2Ppm = ms2Ppm ?? preview.oxt_settings?.extraction.ms2.res ?? '10';
  const invalidMs2Ppm =
    !Number.isFinite(Number(effectiveMs2Ppm)) || Number(effectiveMs2Ppm) <= 0;
  const controlsDisabled = !ready || running || starting;
  const showOxtTargets = oxtOptions;
  const perSample = !!manualTemplate && !oxtOptions;
  const viewedSample =
    preview.samples.find(s => s.path === targetSample) || preview.samples[0];
  const hasAssignments = perSample && preview.samples.some(s => sampleInputs[s.path]?.trim());
  const sampleErrors = preview.sample_errors || {};
  const targetRows = showOxtTargets
    ? preview.oxt_targets
    : hasAssignments
      ? preview.sample_targets?.[viewedSample?.path] || []
      : preview.targets;
  const rtError =
    preview.rt_error || (showOxtTargets ? preview.oxt_rt_error : preview.target_rt_error);
  const showScheduleOnly = !targetRows.length && !!preview.schedule.length;
  const targetColumns = showScheduleOnly
    ? ['external_id', 'description', 'mz', 'charge', 'rt', 'rt_window', 'acquisition_im_range']
    : [
        ...(showOxtTargets
          ? ['sequence', 'label', 'charge', 'mz', 'rt']
          : ['sequence', 'charge', 'mz', 'calculated_mz', 'rt']),
        ...(preview.schedule.length ? ['rt_window', 'acquisition_im_range'] : []),
        ...(showOxtTargets ? ['rt_source', 'precursor_use'] : ['im', 'ionStatus', 'external_id']),
      ];
  const canStart =
    ready &&
    !running &&
    !checking &&
    !starting &&
    preview.samples.length &&
    manualTemplate &&
    preview.groups[0]?.choice === manualTemplate.id &&
    targetRows.length &&
    !invalid &&
    !rtError &&
    (oxtOptions || !preview.target_error) &&
    !Object.keys(sampleErrors).length &&
    (!oxtOptions || !invalidMs2Ppm);

  const action = async fn => {
    setError('');
    setMessage('');
    try {
      return await fn();
    } catch (e) {
      setError(e.message || String(e));
    }
  };
  const syncIntegrations = (project, replicate, chooseFile = false) =>
    action(async () => {
      setUpdatingProject(project);
      try {
        const response = await call(
          'refresh_integrations',
          selected,
          project,
          chooseFile,
          replicate,
        );
        if (!response) return;
        setSavedUpdates(previous => ({...previous, [selected]: response.update}));
        if (response.changed) {
          setOriginalView(false);
          setMessage(
            `已同步 ${response.update.level} 的 ${response.changed} 针积分并生成新比值图。`,
          );
        } else {
          setMessage('已保存的 .sky 中没有新的积分改动。');
        }
      } finally {
        setUpdatingProject('');
      }
    });
  const refreshHistory = async id => {
    const items = await call('history');
    setHistory(items);
    setSelected(previous =>
      items.some(h => h.id === id)
        ? id
        : items.some(h => h.id === previous)
          ? previous
          : items[0]?.id || '',
    );
  };
  const deleteResult = item =>
    action(async () => {
      setDeleteTarget(null);
      setDeleting(true);
      try {
        await call('delete_result', item.id, item.output_folder);
        setJob(previous => (previous?.id === item.id ? null : previous));
        setSavedUpdates(previous => {
          const remaining = {...previous};
          delete remaining[item.id];
          return remaining;
        });
        await refreshHistory();
        setMessage('结果已移入回收站。');
      } finally {
        setDeleting(false);
      }
    });
  const navigate = (nextPage, id) => {
    setPage(nextPage);
    if (nextPage === '结果' && ready) {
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
      setTemplates(state.templates);
      setDefaults(state.defaults);
      setForm(state.defaults);
      setJob(state.job);
      setDefaultOutput(state.default_output_dir);
      setIntegrationAlgorithms(state.integration_algorithms);
      setIonRankLimits(state.ion_rank_limits || {});
    });
    call('skyline_info')
      .then(info => {
        setSkylinePath(info.path);
        setSkylineInfo(info);
      })
      .catch(e => setSkylineInfo({path: '', version: '', error: e.message || String(e)}));
  }, [ready]);

  useEffect(() => {
    if (!ready) return;
    let live = true;
    setChecking(true);
    const timer = setTimeout(async () => {
      try {
        const next = await call(
          'preview',
          paths,
          oxtOptions ? '' : targetPath,
          rtPath,
          manualTemplate?.id || '',
          perSample ? sampleInputs : {},
        );
        if (live) {
          setPreview(next);
          setError('');
        }
      } catch (e) {
        if (live) {
          setPreview(emptyPreview);
          setError(e.message || String(e));
        }
      } finally {
        if (live) setChecking(false);
      }
    }, 300);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [ready, pathsText, targetPath, rtPath, templates, manualTemplate, sampleInputs]);

  useEffect(() => {
    if (!ready || !job?.id) return;
    let live = true;
    let timer;
    async function poll() {
      try {
        const next = await call('status');
        const log = await call('log', job.id);
        if (!live || next?.id !== job.id) return;
        setJob(next);
        setLogs(log);
        if (next.status === 'running') timer = setTimeout(poll, 600);
        else if (page === '结果') await refreshHistory(next.id);
      } catch (e) {
        if (live) setError(e.message || String(e));
      }
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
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
        if (active) {
          setSavedUpdates(previous =>
            Object.hasOwn(previous, selected) ? previous : {...previous, [selected]: update},
          );
        }
      })
      .catch(e => {
        if (active) setError(e.message || String(e));
      });
    return () => {
      active = false;
    };
  }, [ready, page, selected, hasRatioPlot, current?.status]);

  useEffect(() => {
    if (!ready || page !== '结果' || !selected) return;
    let live = true;
    setHistoryLog('');
    call('log', selected)
      .then(log => {
        if (live) setHistoryLog(log);
      })
      .catch(e => {
        if (live) setError(e.message || String(e));
      });
    return () => {
      live = false;
    };
  }, [ready, page, selected, current?.status]);

  useEffect(() => {
    let live = true;
    if (!current || current.status !== 'complete' || resultMode === 'plot') return;
    setResult({rows: [], columns: [], more: false});
    call('table', selected, resultMode, offset, useUpdated)
      .then(data => {
        if (live) setResult(data);
      })
      .catch(e => {
        if (live) setError(e.message || String(e));
      });
    return () => {
      live = false;
    };
  }, [selected, resultMode, offset, current?.status, useUpdated, useUpdated && integrationUpdate?.revision]);

  const pick = (kind, setter) =>
    action(async () => {
      const found = await call('pick', kind);
      if (found.length) {
        setter(kind === 'samples' ? [...new Set([...paths, ...found])].join('\n') : found[0]);
      }
    });
  const field = (key, value) => setForm(previous => ({...previous, [key]: value}));
  const useTemplate = template => {
    setForm({...template, sky: template.template_sky, version: '', library: template.verified_csv});
    setMessage('已复制参数。请填写新的版本号。');
  };
  const loadPreset = (templateId, settings = {}, name = '') => {
    setManualTemplateId(templateId);
    setAlgorithmId(settings.algorithm || 'skyline');
    setIonRanks(settings.ion_ranks || {});
    setMs1Extraction(settings.ms1_extraction || 'template');
    setMs2Ppm(settings.ms2_ppm ?? null);
    setPresetFile(name);
  };
  const importPreset = () =>
    action(async () => {
      const file = await call('import_preset');
      if (file) loadPreset(file.settings.template_id, file.settings, file.name);
    });
  const deleteTemplate = () =>
    action(async () => {
      const template = templateToDelete;
      setTemplateToDelete(null);
      setDeleting(true);
      try {
        await call('delete_template', template.id);
        setTemplates(previous => previous.filter(t => t.id !== template.id));
        if (manualTemplateId === template.id) loadPreset('');
        setMessage(`已删除模板 ${template.name} v${template.version}。`);
      } finally {
        setDeleting(false);
      }
    });
  const savePreset = () =>
    action(async () => {
      const path = await call('save_preset', {
        format: 'PrmWorkbench.quantitation.v1',
        template_id: manualTemplate.id,
        algorithm: activeAlgorithmId,
        ion_ranks: oxtOptions ? ionRanks : {},
        ms1_extraction: oxtOptions ? ms1Extraction : 'template',
        ms2_ppm: oxtOptions ? Number(effectiveMs2Ppm) : null,
      });
      if (path) setMessage('定量预设已保存至 ' + path);
    });
  const start = () =>
    action(async () => {
      setStarting(true);
      try {
        const output = outputDirectory.trim().replace(/^"(.*)"$/, '$1');
        const next = await call(
          'start',
          paths,
          oxtOptions ? '' : targetPath,
          manualTemplate.id,
          output,
          activeAlgorithmId,
          rtPath,
          oxtOptions ? ionRanks : {},
          oxtOptions ? ms1Extraction : 'template',
          oxtOptions && ms2Ppm != null ? Number(ms2Ppm) : null,
          perSample ? sampleInputs : {},
        );
        setLogs('');
        setJob(next);
        setShowLog(true);
      } finally {
        setStarting(false);
      }
    });
  const saveSkyline = () =>
    action(async () => {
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

  return (
    <div className="shell">
      {deleteTarget && (
        <DeleteDialog
          title="删除这次运行结果？"
          item={deleteTarget.output_folder}
          description="此结果目录和对应的 Skyline 查看副本将移入回收站。"
          confirmLabel="移入回收站"
          cancel={() => setDeleteTarget(null)}
          confirm={() => deleteResult(deleteTarget)}
        />
      )}
      {templateToDelete && (
        <DeleteDialog
          title="删除这个模板版本？"
          item={`${templateToDelete.name} v${templateToDelete.version}`}
          description="引用此版本的定量预设将无法载入。历史任务仍可查看。"
          confirmLabel="删除模板"
          cancel={() => setTemplateToDelete(null)}
          confirm={deleteTemplate}
        />
      )}
      <header className="workspace-header">
        <nav className="workspace-tabs" aria-label="主导航">
          {pages.map(label => (
            <button
              key={label}
              onClick={() => navigate(label)}
              aria-current={page === label ? 'page' : undefined}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>
      {(error || message) && (
        <div className={'notification' + (error ? ' error' : '')} role={error ? 'alert' : 'status'}>
          <span>{error || message}</span>
          <button
            type="button"
            aria-label="关闭提示"
            onClick={() => {
              setError('');
              setMessage('');
            }}
          >
            ×
          </button>
        </div>
      )}
      <main
        className={'workspace ' + (page === '参数模板' ? 'settings-workspace' : '')}
        aria-label={page}
      >
        {page === '新建任务' && (
          <TaskPage
            ready={ready}
            running={running}
            starting={starting}
            checking={checking}
            controlsDisabled={controlsDisabled}
            manualTemplate={manualTemplate}
            presetFile={presetFile}
            templates={templates}
            loadPreset={loadPreset}
            importPreset={importPreset}
            pathsText={pathsText}
            setPaths={setPaths}
            pick={pick}
            rtSchedule={rtSchedule}
            setRtSchedule={setRtSchedule}
            rtError={rtError}
            showOxtTargets={showOxtTargets}
            oxtOptions={oxtOptions}
            target={target}
            setTarget={setTarget}
            targetPath={targetPath}
            outputDirectory={outputDirectory}
            setOutputDirectory={setOutputDirectory}
            defaultOutput={defaultOutput}
            activeAlgorithmId={activeAlgorithmId}
            setAlgorithmId={setAlgorithmId}
            integrationAlgorithms={integrationAlgorithms}
            ms1Extraction={ms1Extraction}
            setMs1Extraction={setMs1Extraction}
            preview={preview}
            effectiveMs2Ppm={effectiveMs2Ppm}
            invalidMs2Ppm={invalidMs2Ppm}
            setMs2Ppm={setMs2Ppm}
            ionRanks={ionRanks}
            setIonRanks={setIonRanks}
            ionRankLimits={ionRankLimits}
            savePreset={savePreset}
            start={start}
            canStart={canStart}
            setSampleInputs={setSampleInputs}
            sampleInputs={sampleInputs}
            setTargetSample={setTargetSample}
            setError={setError}
            invalid={invalid}
            perSample={perSample}
            sampleErrors={sampleErrors}
            showScheduleOnly={showScheduleOnly}
            targetRows={targetRows}
            targetColumns={targetColumns}
            viewedSample={viewedSample}
            job={job}
            action={action}
            navigate={navigate}
          />
        )}
        {page === '参数模板' && (
          <TemplatesPage
            ready={ready}
            running={running}
            skylinePath={skylinePath}
            setSkylinePath={setSkylinePath}
            skylineInfo={skylineInfo}
            savingSkyline={savingSkyline}
            saveSkyline={saveSkyline}
            skylineVersion={skylineVersion}
            skylineStatus={skylineStatus}
            pick={pick}
            templates={templates}
            useTemplate={useTemplate}
            action={action}
            setTemplates={setTemplates}
            deleting={deleting}
            job={job}
            setTemplateToDelete={setTemplateToDelete}
            form={form}
            field={field}
            defaults={defaults}
            setForm={setForm}
            saving={saving}
            setSaving={setSaving}
            setMessage={setMessage}
          />
        )}
        {page === '结果' && (
          <ResultsPage
            history={history}
            selected={selected}
            setSelected={setSelected}
            current={current}
            deleting={deleting}
            canDelete={canDelete}
            setDeleteTarget={setDeleteTarget}
            action={action}
            setMessage={setMessage}
            hasRatioPlot={hasRatioPlot}
            integrationUpdate={integrationUpdate}
            resultMode={resultMode}
            setResultMode={setResultMode}
            useUpdated={useUpdated}
            originalView={originalView}
            setOriginalView={setOriginalView}
            result={result}
            offset={offset}
            setOffset={setOffset}
            updatingProject={updatingProject}
            syncIntegrations={syncIntegrations}
            running={running}
            job={job}
            navigate={navigate}
          />
        )}
      </main>
      <LogDock
        open={showLog}
        setOpen={setShowLog}
        log={activeLog}
        live={running && (page !== '结果' || current?.id === job?.id)}
      />
      <footer className="status-bar" aria-label="工作台状态">
        <span
          className={skylineVersion ? 'engine connected' : 'engine'}
          title={skylineVersion || skylineInfo?.error}
        >
          <span>{ready ? skylineStatus : '正在连接桌面服务…'}</span>
        </span>
        <div className="status-actions">
          {job && <span>{analysisPercent}%</span>}
          <span>{job ? statuses[job.status] + ' · ' + job.completed + '/' + job.total + ' 针' : '空闲'}</span>
          {running && page === '参数模板' && (
            <button type="button" onClick={() => action(() => call('cancel'))}>
              取消运行
            </button>
          )}
          <span className="app-version">工作台 v{version}</span>
        </div>
      </footer>
      <progress
        className="task-progress"
        max={100}
        value={analysisPercent}
        aria-label="整体任务进度"
        aria-valuetext={`${analysisPercent}%${job?.stage ? ' · ' + job.stage : ''}`}
      />
    </div>
  );
}

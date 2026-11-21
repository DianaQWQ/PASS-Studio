import React from 'react';
import {
  call,
  extractionLabel,
  ionLevels,
  ionSelectionLabel,
  ms1ExtractionLabels,
  rtInterval,
  rtPreview,
} from '../constants';
import {Pane, PathField, RunPanel, Table} from './Common';

function MethodExtraction({template, scheduledWidths}) {
  return (
    <dl className="properties">
      <div>
        <dt>MS2 色谱提取</dt>
        <dd>
          {extractionLabel({mass_analyzer: template.analyzer, res: template.resolution})} · m/z{' '}
          {template.product_min}–{template.product_max}
        </dd>
      </div>
      <div>
        <dt>RT 全窗宽</dt>
        <dd>
          {template.rt_width} min
          {scheduledWidths && ' · 有采集窗宽的前体按 CSV'}
        </dd>
      </div>
      <div>
        <dt>淌度提取窗</dt>
        <dd>{template.im_width} 1/K0（全宽）</dd>
      </div>
    </dl>
  );
}

function OxtRunSettings({
  settings,
  targets,
  algorithmId,
  ms1Extraction,
  ms2Ppm,
  ionRanks,
  rtError,
}) {
  const {
    extraction,
    mobility,
    skyline_rt_window: skylineWindow,
    custom_apex_window: apexWindow,
    custom_window: windowRules,
    custom_review: review,
  } = settings;
  const custom = algorithmId === 'custom1';
  const onePlus = targets.filter(target => target.charge === 1);
  const light = onePlus.find(target => target.label === 'light');
  const heavy = onePlus.find(target => target.label === 'heavy');
  const usesRanking = ionRanks.ms1_top || ionRanks.ms2_top;
  const ms1 = extraction[ms1Extraction === 'tof30000' ? 'ms1_tof' : 'ms1'];
  const ms2 =
    ms2Ppm > 0 ? extractionLabel({...extraction.ms2, res: ms2Ppm}) : '请填写正数容差';
  return (
    <Pane title="本次定量核对">
      <div className="pane-body">
        <dl className="properties">
          <div>
            <dt>预期 RT</dt>
            <dd>
              {rtError
                ? '请核对采集预设'
                : `轻标 ${light.rt} / 重标 ${heavy.rt} min（${heavy.rt_source || '模板'}）`}
            </dd>
          </div>
          <div>
            <dt>Skyline 搜峰范围</dt>
            <dd>
              {rtError
                ? '—'
                : skylineWindow
                  ? `${rtInterval(...skylineWindow)} min（轻、重标 RT 窗交集）`
                  : '随 Skyline 模板提取的色谱范围'}
            </dd>
          </div>
          <div>
            <dt>自定义找峰顶</dt>
            <dd>
              {!custom || rtError
                ? '—'
                : apexWindow[0] < apexWindow[1]
                  ? `${rtInterval(...apexWindow)} min`
                  : '与共同 RT 窗口无有效重叠'}
            </dd>
          </div>
          <div>
            <dt>色谱提取</dt>
            <dd>{`MS1 ${extractionLabel(ms1)}\nMS2 ${ms2}`}</dd>
          </div>
          <div>
            <dt>定量前体</dt>
            <dd>1+ 轻、重标 · 2+ 供诊断</dd>
          </div>
          <div>
            <dt>定量离子</dt>
            <dd>
              {ionLevels
                .map(
                  ([level]) =>
                    `${level.toUpperCase()} ${ionRanks[`${level}_top`] ? '' : '固定 '}` +
                    ionSelectionLabel(level, ionRanks),
                )
                .join('\n')}
            </dd>
          </div>
        </dl>
        {usesRanking ? (
          <p className="task-note muted">
            每针在 Skyline 参考边界内按重标净面积排名并锁定离子，轻标使用同一组对应离子。
          </p>
        ) : null}
        <section className="task-settings-details" aria-label="面积、比值与复核规则">
          <dl className="properties">
            <div>
              <dt>淌度提取</dt>
              <dd>
                {ionLevels
                  .map(([level]) => {
                    const {fixed_width: width, use_spectral_library_ion_mobility_values: useLibrary} =
                      mobility[level];
                    const options = width ? `固定全宽 ${width} 1/K0` : '无固定提取窗宽';
                    return `${level.toUpperCase()} ${options}${useLibrary === 'true' ? ' · 启用谱库淌度选项' : ''}`;
                  })
                  .join('\n')}
              </dd>
            </div>
            <div>
              <dt>面积与 L/H</dt>
              <dd>使用 Skyline 扣背景后的净面积。L/H = 轻标面积和 ÷ 重标面积和。</dd>
            </div>
            <div>
              <dt>缺峰</dt>
              <dd>
                缺峰会列入质控。固定离子按可用面积求和，两侧面积和均为正时给出比值。
                {usesRanking
                  ? ' 按排名定量时，配对数不足或任一入选面积缺失、非正，L/H 留空。'
                  : ''}
              </dd>
            </div>
            <div>
              <dt>自定义候选边界</dt>
              <dd>
                轻、重标共用边界，至少 {windowRules.minimum_scans} 个采样点。 窗宽为重标半高峰宽的{' '}
                {windowRules.total_width_fwhm.join('–')} 倍， MS2 计算时半高峰宽下限为{' '}
                {windowRules.minimum_window_fwhm_s} s。
              </dd>
            </div>
            <div>
              <dt>自定义复核</dt>
              <dd>
                边界净信号超过峰高的 {windowRules.preferred_max_edge_fraction * 100}%， 或任一端点前后移动{' '}
                {review.boundary_perturbation_scans} 个采样点后 L/H 最大相对变化超过{' '}
                {review.maximum_neighbor_ratio_change * 100}%。
              </dd>
            </div>
          </dl>
        </section>
      </div>
    </Pane>
  );
}

export function TaskPage({
  ready,
  running,
  starting,
  checking,
  controlsDisabled,
  manualTemplate,
  presetFile,
  templates,
  loadPreset,
  importPreset,
  pathsText,
  setPaths,
  pick,
  rtSchedule,
  setRtSchedule,
  rtError,
  showOxtTargets,
  oxtOptions,
  target,
  setTarget,
  targetPath,
  outputDirectory,
  setOutputDirectory,
  defaultOutput,
  activeAlgorithmId,
  setAlgorithmId,
  integrationAlgorithms,
  ms1Extraction,
  setMs1Extraction,
  preview,
  effectiveMs2Ppm,
  invalidMs2Ppm,
  setMs2Ppm,
  ionRanks,
  setIonRanks,
  ionRankLimits,
  savePreset,
  start,
  canStart,
  setSampleInputs,
  sampleInputs,
  setTargetSample,
  setError,
  invalid,
  perSample,
  sampleErrors,
  showScheduleOnly,
  targetRows,
  targetColumns,
  viewedSample,
  job,
  action,
  navigate,
}) {
  return (
    <>
      <div className="data-panes">
        <Pane title="输入文件" className="input-pane">
          <div className="pane-body">
            <div className="preset-row">
              <label htmlFor="task-preset">载入预设</label>
              <select
                id="task-preset"
                value={
                  manualTemplate && presetFile
                    ? 'file:' + manualTemplate.id
                    : manualTemplate?.id || ''
                }
                disabled={controlsDisabled}
                onChange={e => loadPreset(e.target.value)}
              >
                <option value="">请选择预设</option>
                {manualTemplate && presetFile && (
                  <option value={'file:' + manualTemplate.id}>
                    {presetFile} · {manualTemplate.name} v{manualTemplate.version}
                  </option>
                )}
                {templates
                  .filter(t => t.enabled !== false)
                  .map(t => (
                    <option key={t.id} value={t.id}>
                      {t.name} v{t.version}
                    </option>
                  ))}
              </select>
              <button type="button" onClick={importPreset} disabled={controlsDisabled}>
                从文件导入…
              </button>
            </div>
            <PathField
              name="Bruker .d 文件夹"
              value={pathsText}
              change={setPaths}
              pick={() => pick('samples', setPaths)}
              multi
              disabled={controlsDisabled}
            />
            <PathField
              name="采集预设 CSV（预期 RT）"
              value={rtSchedule}
              change={setRtSchedule}
              pick={() => pick('targets', setRtSchedule)}
              placeholder="可选，例如 prmPasefTargets.csv"
              disabled={controlsDisabled}
            />
            {rtError && (
              <p className="pane-alert error" role="alert">
                {rtError}
              </p>
            )}
            {showOxtTargets ? (
              <p className="muted">此预设定量 OXT 轻、重标。搜索其他肽段请选择通用 MS2 模板。</p>
            ) : (
              manualTemplate && (
                <PathField
                  name="公共靶标 CSV"
                  value={target}
                  change={setTarget}
                  placeholder="可选，也可在下方为每个样品输入目标肽段"
                  pick={() => pick('targets', setTarget)}
                  disabled={controlsDisabled}
                />
              )
            )}
            <PathField
              name="结果输出文件夹"
              value={outputDirectory}
              change={setOutputDirectory}
              placeholder={defaultOutput}
              pick={() => pick('output', setOutputDirectory)}
              disabled={controlsDisabled}
            />
            <details className="task-options">
              <summary>定量设置</summary>
              <div className="task-option-grid">
                <label>
                  <span>积分边界算法</span>
                  <select
                    value={activeAlgorithmId}
                    disabled={controlsDisabled || !manualTemplate}
                    onChange={e => setAlgorithmId(e.target.value)}
                  >
                    {integrationAlgorithms.map(item => (
                      <option key={item.id} value={item.id} disabled={item.requires_oxt && !oxtOptions}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>MS1 色谱提取</span>
                  <select
                    value={oxtOptions ? ms1Extraction : ''}
                    disabled={controlsDisabled || !oxtOptions}
                    onChange={e => setMs1Extraction(e.target.value)}
                  >
                    {!oxtOptions && <option value="">不适用</option>}
                    <option value="template">
                      {preview.oxt_settings
                        ? extractionLabel(preview.oxt_settings.extraction.ms1)
                        : ms1ExtractionLabels.template}
                    </option>
                    <option value="tof30000">
                      {preview.oxt_settings
                        ? extractionLabel(preview.oxt_settings.extraction.ms1_tof)
                        : ms1ExtractionLabels.tof30000}
                    </option>
                  </select>
                </label>
                <label>
                  <span>MS2 Centroided 容差 (ppm)</span>
                  <input
                    type="number"
                    step="any"
                    value={oxtOptions ? effectiveMs2Ppm : ''}
                    placeholder="按预设"
                    disabled={controlsDisabled || !oxtOptions}
                    aria-invalid={oxtOptions && invalidMs2Ppm}
                    onChange={e => setMs2Ppm(e.target.value)}
                  />
                </label>
                {ionLevels.map(([level, type]) => {
                  const key = `${level}_top`;
                  return (
                    <label key={key}>
                      <span>
                        {level.toUpperCase()} 定量{type}
                      </span>
                      <select
                        value={
                          !oxtOptions
                            ? ''
                            : level === 'ms1' && ionRanks.ms1_fixed
                              ? 'M'
                              : ionRanks[key] || 0
                        }
                        disabled={controlsDisabled || !oxtOptions}
                        onChange={e => {
                          const value = e.target.value;
                          setIonRanks(previous => ({
                            ...previous,
                            [key]: value === 'M' ? 0 : Number(value),
                            ...(level === 'ms1' ? {ms1_fixed: value === 'M'} : {}),
                          }));
                        }}
                      >
                        {!oxtOptions && (
                          <option value="">
                            {level === 'ms1' ? '不适用' : '按靶标和采集方法选取'}
                          </option>
                        )}
                        <option value={0}>固定 {ionSelectionLabel(level)}</option>
                        {level === 'ms1' && <option value="M">固定 M</option>}
                        {Array.from({length: ionRankLimits[key] || 0}, (_, i) => i + 1).map(count => (
                          <option key={count} value={count}>
                            重标面积前 {count} 对
                          </option>
                        ))}
                      </select>
                    </label>
                  );
                })}
              </div>
              <button
                type="button"
                onClick={savePreset}
                disabled={controlsDisabled || !manualTemplate || (oxtOptions && invalidMs2Ppm)}
              >
                另存为预设…
              </button>
            </details>
            {oxtOptions && invalidMs2Ppm && (
              <p className="error" role="alert">
                请在定量设置中填写大于零的 MS2 提取容差。
              </p>
            )}
          </div>
          <div className="command-bar">
            <button className="primary" type="button" onClick={start} disabled={!canStart}>
              <span className="play" aria-hidden="true" />
              开始批量定量
            </button>
            <button
              type="button"
              disabled={running || starting || (!pathsText && !target && !rtSchedule && !outputDirectory)}
              onClick={() => {
                setPaths('');
                setTarget('');
                setSampleInputs({});
                setTargetSample('');
                setRtSchedule('');
                setOutputDirectory('');
                setError('');
              }}
            >
              清空输入
            </button>
            {checking && (
              <span className="muted" role="status">
                正在检查输入…
              </span>
            )}
          </div>
        </Pane>
        <Pane title="样品列表" detail={preview.samples.length + ' 针'} className="sample-pane">
          {invalid && (
            <div className="pane-alert error" role="alert">
              {preview.samples
                .filter(s => s.missing.length || s.error)
                .map(s => (
                  <div key={s.path}>
                    {s.name} · {s.error || '缺失 ' + s.missing.join('、')}
                  </div>
                ))}
            </div>
          )}
          <Table
            rows={preview.samples.map(s => ({
              ...s,
              sample: s.name,
              peptideInput: sampleErrors[s.path]
                ? '需检查'
                : sampleInputs[s.path]?.trim()
                  ? `单独指定 · ${preview.sample_targets?.[s.path]?.length ?? 0} 个前体`
                  : targetPath
                    ? '公共 CSV'
                    : '待填写',
              status: s.error || (s.missing.length ? '缺失 ' + s.missing.join('、') : '齐全'),
              scan_range: s.scan_min == null ? '' : s.scan_min + '–' + s.scan_max,
            }))}
            columns={[
              'sample',
              'status',
              ...(perSample ? ['peptideInput'] : []),
              'instrument',
              'mode',
              'scan_range',
              'lc_method',
              'path',
            ]}
            columnLabels={{peptideInput: '目标肽段'}}
            empty="请选择 Bruker .d 文件夹。"
          />
        </Pane>
        <Pane
          title={perSample ? '目标肽段' : showScheduleOnly ? '采集预设预览' : '靶标列表'}
          detail={
            showScheduleOnly
              ? `${preview.schedule.length} 个前体`
              : (showOxtTargets && targetRows.length
                  ? 1
                  : new Set(targetRows.map(t => t.sequence)).size) +
                ' 条肽段 / ' +
                targetRows.length +
                ' 个前体'
          }
          className="fill-pane"
        >
          {perSample && viewedSample && (
            <div className="sample-peptides">
              <label>
                样品{' '}
                <select value={viewedSample.path} onChange={e => setTargetSample(e.target.value)}>
                  {preview.samples.map(s => (
                    <option key={s.path} value={s.path}>
                      {s.name} · {s.path}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                本针目标肽段
                <textarea
                  rows={2}
                  disabled={controlsDisabled}
                  value={sampleInputs[viewedSample.path] || ''}
                  onChange={e =>
                    setSampleInputs({...sampleInputs, [viewedSample.path]: e.target.value})
                  }
                  placeholder="每行一条，例如 PEPTIDE，或 PEPTIDE,2,12.5,0.95"
                />
              </label>
              <p className="muted">
                只填序列时，在公共靶标表或本针采集记录中查找。新靶标请填序列、电荷、RT（min）、1/K0。留空沿用公共 CSV。
              </p>
              {sampleErrors[viewedSample.path] && (
                <p className="error" role="alert">
                  {sampleErrors[viewedSample.path]}
                </p>
              )}
            </div>
          )}
          {!showOxtTargets && preview.target_error && (
            <div role="alert" className="pane-alert error">
              {preview.target_error}
            </div>
          )}
          <Table
            rows={(showScheduleOnly ? preview.schedule : targetRows).map(t => ({
              ...t,
              rt_window: rtPreview(t),
              acquisition_im_range: t.acquisition_im_range?.join('–') || '—',
              rt_source: t.rt_source || (t.rt != null ? '模板' : '—'),
              precursor_use: t.charge === 1 ? '定量' : '诊断',
              ionStatus: t.products?.length ? t.products.length + ' 个指定碎片' : '按模板选取',
            }))}
            columns={targetColumns}
            columnLabels={showOxtTargets ? {rt_window: 'RT 参考窗 (min)'} : {}}
            empty={manualTemplate ? '载入靶标后显示预览。' : '请先载入预设。'}
          />
        </Pane>
      </div>
      <aside className="inspector" aria-label="采集与运行">
        <RunPanel
          job={job}
          cancel={() => action(() => call('cancel'))}
          results={() => navigate('结果', job.id)}
        />
        {oxtOptions && preview.oxt_settings && (
          <OxtRunSettings
            settings={preview.oxt_settings}
            targets={preview.oxt_targets}
            algorithmId={activeAlgorithmId}
            ms1Extraction={ms1Extraction}
            ms2Ppm={effectiveMs2Ppm}
            ionRanks={ionRanks}
            rtError={rtError}
          />
        )}
        {manualTemplate && !manualTemplate.workflow && (
          <Pane title="本次定量核对">
            <div className="pane-body">
              <MethodExtraction
                template={manualTemplate}
                scheduledWidths={preview.targets.some(t => t.rt_width != null)}
              />
            </div>
          </Pane>
        )}
      </aside>
    </>
  );
}

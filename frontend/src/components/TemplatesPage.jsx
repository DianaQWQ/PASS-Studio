import React from 'react';
import {call, labels, numberKeys, templateFields} from '../constants';
import {Pane, PathField} from './Common';

export function TemplatesPage({
  ready,
  running,
  skylinePath,
  setSkylinePath,
  skylineInfo,
  savingSkyline,
  saveSkyline,
  skylineVersion,
  skylineStatus,
  pick,
  templates,
  useTemplate,
  action,
  setTemplates,
  deleting,
  job,
  setTemplateToDelete,
  form,
  field,
  defaults,
  setForm,
  saving,
  setSaving,
  setMessage,
}) {
  return (
    <>
      <Pane title="本机 Skyline" className="runtime-pane">
        <div className="pane-body">
          <div className="runtime-path">
            <PathField
              name="SkylineCmd.exe"
              value={skylinePath}
              change={setSkylinePath}
              pick={() => pick('skyline', setSkylinePath)}
              disabled={!skylineInfo || savingSkyline || running}
            />
            <button
              type="button"
              disabled={!skylineInfo || savingSkyline || running}
              onClick={saveSkyline}
            >
              {savingSkyline ? '正在检查…' : '检查并保存路径'}
            </button>
          </div>
          <dl className="runtime-version">
            <dt>已配置版本</dt>
            <dd className={skylineInfo?.error ? 'error' : undefined}>
              {skylineVersion || skylineInfo?.error || skylineStatus}
            </dd>
          </dl>
        </div>
      </Pane>
      <div className="settings-panes">
        <Pane title="已保存模板" detail={templates.length + ' 个版本'} className="template-library">
          <div className="template-list">
            {ready && !templates.length && <p className="empty">暂无已保存模板。</p>}
            {templates.map(t => (
              <details key={t.id}>
                <summary>
                  <strong>{t.name}</strong>
                  <span>
                    v{t.version} · {t.instrument}
                    {t.enabled === false ? ' · 已停用' : ''}
                  </span>
                </summary>
                <div className="pane-body">
                  <dl className="properties">
                    {templateFields
                      .slice(0, t.workflow === 'oxt' ? 2 : 3)
                      .flatMap(([, keys]) => keys)
                      .filter(key => key !== 'name' && key !== 'version')
                      .map(key => (
                        <div key={key}>
                          <dt>{labels[key]}</dt>
                          <dd>{t[key] || '—'}</dd>
                        </div>
                      ))}
                    {t.workflow === 'oxt' ? (
                      <>
                        <div>
                          <dt>提取</dt>
                          <dd>MS1、MS2 均为 Centroided · 10 ppm</dd>
                        </div>
                        <div>
                          <dt>MS1 定量</dt>
                          <dd>一价轻/重标的 M、M+1</dd>
                        </div>
                        <div>
                          <dt>MS2 定量</dt>
                          <dd>一价轻/重标的 y3⁺、b6⁺</dd>
                        </div>
                      </>
                    ) : (
                      <>
                        <div>
                          <dt>已验证离子对</dt>
                          <dd>{t.has_library ? '已附加' : '—'}</dd>
                        </div>
                        <div>
                          <dt>来源项目</dt>
                          <dd>{t.source_sky}</dd>
                        </div>
                      </>
                    )}
                  </dl>
                  <div className="inline-actions">
                    {!t.workflow && (
                      <button type="button" onClick={() => useTemplate(t)}>
                        复制为新版本
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        action(async () => {
                          await call('set_template_enabled', t.id, t.enabled === false);
                          setTemplates((await call('state')).templates);
                        })
                      }
                    >
                      {t.enabled === false ? '启用模板' : '停用模板'}
                    </button>
                    <button
                      type="button"
                      className="danger"
                      disabled={deleting || (running && job.template_ids?.includes(t.id))}
                      onClick={() => setTemplateToDelete(t)}
                    >
                      删除模板…
                    </button>
                  </div>
                </div>
              </details>
            ))}
          </div>
        </Pane>
        <Pane title="新建模板版本" className="template-edit">
          <form
            onSubmit={e => {
              e.preventDefault();
              action(async () => {
                setSaving(true);
                try {
                  await call('add_template', form);
                  const state = await call('state');
                  setTemplates(state.templates);
                  setForm(defaults);
                  setMessage('模板版本已保存。');
                } finally {
                  setSaving(false);
                }
              });
            }}
          >
            <div className="pane-body form-body">
              <PathField
                name="来源 .sky"
                value={form.sky || ''}
                change={v => field('sky', v)}
                pick={() => pick('template', v => field('sky', v))}
                disabled={saving}
              />
              <PathField
                name="已验证离子对 CSV（可选）"
                value={form.library || ''}
                change={v => field('library', v)}
                pick={() => pick('library', v => field('library', v))}
                disabled={saving}
              />
              {templateFields.map(([title, keys]) => (
                <fieldset key={title}>
                  <legend>{title}</legend>
                  <div className="form-grid">
                    {keys.map(key => (
                      <label key={key}>
                        <span>{labels[key]}</span>
                        {key === 'analyzer' ? (
                          <select
                            value={form[key] || 'tof'}
                            onChange={e => field(key, e.target.value)}
                          >
                            <option value="tof">TOF</option>
                            <option value="centroided">Centroided</option>
                          </select>
                        ) : (
                          <input
                            value={form[key] ?? ''}
                            readOnly={key === 'mode'}
                            required={!['lc_method', 'ms_method'].includes(key)}
                            type={numberKeys.has(key) ? 'number' : 'text'}
                            step="any"
                            onChange={e => field(key, e.target.value)}
                          />
                        )}
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>
            <div className="command-bar">
              <button className="primary" type="submit" disabled={!form.sky || saving}>
                保存新版本
              </button>
            </div>
          </form>
        </Pane>
      </div>
    </>
  );
}

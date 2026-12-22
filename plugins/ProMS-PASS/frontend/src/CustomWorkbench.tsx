import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { BatchProgress } from "./batchTypes";
import CustomInlineResults from "./CustomInlineResults";
import CustomInputForm, {
  CheckView,
  defaultValue,
  SelectField,
  TextField,
} from "./CustomInputForm";
import type {
  CustomCatalog,
  CustomCheck,
  CustomDraft,
  ModuleValue,
} from "./CustomInputForm";

export default function CustomWorkbench({
  scope = "general",
  workspace,
  running,
  progress,
  onResults,
  onBatch,
  restoreTask,
  onRestored,
}: {
  scope?: "general" | "omics";
  workspace: { project: string; results_root: string };
  running: boolean;
  progress: BatchProgress;
  onResults: (task: string) => void;
  onBatch: () => void;
  restoreTask: string;
  onRestored: () => void;
}) {
  const [catalog, setCatalog] = useState<CustomCatalog | null>(null);
  const [config, setConfig] = useState<CustomDraft | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  const [draftBlocked, setDraftBlocked] = useState(false);
  const [check, setCheck] = useState<CustomCheck | null>(null);
  const [email, setEmail] = useState("");
  const [online, setOnline] = useState(false);
  const [copyTarget, setCopyTarget] = useState("");
  const [previewJob, setPreviewJob] = useState("");
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const seq = useRef(0);
  const latestCheck = useRef(0);
  useEffect(() => {
    if (
      progress.job?.id === previewJob &&
      progress.job.status !== "running" &&
      progress.job.task_id
    )
      setPreviewJob("");
  }, [
    previewJob,
    progress.job?.id,
    progress.job?.status,
    progress.job?.task_id,
  ]);
  const formArea = useRef<HTMLDivElement>(null);
  useEffect(() => {
    formArea.current?.scrollTo({ top: 0 });
    setPreviewJob("");
  }, [config?.module]);
  useEffect(() => {
    let live = true;
    void api<CustomCatalog>("custom/catalog", { scope })
      .then((c) => {
        if (live) {
          setCatalog(c);
          setConfig(c.draft);
          setEmail(c.email);
          setError(c.draft_error);
          setDraftBlocked(!!c.draft_error);
        }
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
      seq.current++;
    };
  }, [scope]);
  useEffect(() => {
    if (!config || !catalog || draftBlocked) return;
    const revision = ++seq.current;
    setSaved("保存中…");
    const timer = setTimeout(() => {
      queue.current = queue.current
        .catch(() => undefined)
        .then(() => api("custom/draft", { workspace, config, scope }))
        .then(() => {
          if (seq.current === revision) setSaved("配置已保存");
        })
        .catch((e) => {
          if (seq.current === revision) {
            setSaved("配置未保存");
            setError(e.message);
          }
        });
    }, 450);
    return () => clearTimeout(timer);
  }, [config, catalog, workspace, draftBlocked, scope]);
  useEffect(() => {
    if (!restoreTask || !catalog) return;
    let live = true;
    void (
      restoreTask === "draft"
        ? api<CustomCatalog>("custom/catalog", { scope }).then((c) => c.draft)
        : api<CustomDraft>("custom/task-config", { task: restoreTask, scope })
    )
      .then((c) => {
        if (live)
          setConfig((previous) => ({
            ...c,
            modules: { ...previous?.modules, ...c.modules },
          }));
      })
      .catch((e) => {
        if (live) setError(e.message);
      })
      .finally(onRestored);
    return () => {
      live = false;
    };
  }, [restoreTask, catalog, onRestored, scope]);
  const module = catalog?.modules.find((m) => m.key === config?.module);
  const value =
    module && config
      ? config.modules[module.key] || defaultValue(module)
      : null;
  const validationKey = JSON.stringify(
    value
      ? { ...value, settings: { ...value.settings, term_ids: undefined } }
      : null,
  );
  useEffect(() => {
    latestCheck.current++;
    setCheck(null);
    setOnline(false);
  }, [validationKey]);
  if (!catalog || !config || !module || !value)
    return <div>{error || "正在读取自定义分析…"}</div>;
  const edit = (v: ModuleValue) =>
    setConfig({ ...config, modules: { ...config.modules, [module.key]: v } });
  const perform = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const inspect = async () => {
    const id = ++latestCheck.current;
    await perform(async () => {
      const r = await api<CustomCheck>("custom/check", {
        module: module.key,
        value,
      });
      if (id === latestCheck.current) setCheck(r);
    });
  };
  const locked = running || busy || draftBlocked;
  const job = progress.job;
  const current =
    job?.kind === "custom" &&
    job.custom_scope === scope &&
    job?.project === workspace.project &&
    job?.results_root === workspace.results_root;
  return (
    <section
      className="custom-workspace"
      aria-label={
        scope === "general" ? "自定义数据分析工作区" : "组学文件与专项工作区"
      }
    >
      <div className="custom-toolbar">
        <span className="draft-state">{saved}</span>
        <button disabled={locked} onClick={() => void inspect()}>
          检查与预览
        </button>
        <button
          disabled={
            locked || !check?.valid || (module.kind === "david" && !online)
          }
          onClick={() =>
            void perform(async () => {
              setPreviewJob("starting");
              try {
                const started = await api<{ id: string }>("custom/run", {
                  scope,
                  workspace,
                  config: {
                    ...config,
                    modules: { ...config.modules, [module.key]: value },
                  },
                  email: module.kind === "david" ? email : "",
                  confirm_online: online,
                  selection_signature: check?.david?.selection_signature,
                });
                setPreviewJob(started.id);
              } catch (e) {
                setPreviewJob("failed");
                throw e;
              }
            })
          }
        >
          {scope === "general" ? "开始绘图" : "开始分析"}
        </button>
        <button
          disabled={!running}
          onClick={() =>
            void api("cancel", {}).catch((e) => setError(e.message))
          }
        >
          取消
        </button>
      </div>
      {error && (
        <p role="alert" className="batch-error">
          {error}
        </p>
      )}
      {draftBlocked && (
        <div className="batch-error">
          旧草稿保留，自动保存已停止。
          <button
            disabled={running || busy}
            onClick={() =>
              void perform(async () => {
                await api("custom/draft", {
                  workspace,
                  config,
                  scope,
                  reset: true,
                });
                setDraftBlocked(false);
                setError("");
              })
            }
          >
            备份旧自定义草稿并新建
          </button>
        </div>
      )}
      <div className="custom-layout">
        <aside className="custom-modules" aria-label="自定义模块">
          {[...new Set(catalog.modules.map((m) => m.group))].map((group) => (
            <div key={group}>
              <h2>{group}</h2>
              {catalog.modules
                .filter((m) => m.group === group)
                .map((m) => (
                  <button
                    aria-label={m.label}
                    key={m.key}
                    disabled={locked}
                    className={module.key === m.key ? "selected" : ""}
                    onClick={() => {
                      setConfig({ ...config, module: m.key });
                      setError("");
                      setCopyTarget("");
                    }}
                  >
                    {m.label}
                  </button>
                ))}
            </div>
          ))}
        </aside>
        <div className="custom-form-area" ref={formArea}>
          <h2>{module.label}</h2>
          <fieldset disabled={locked}>
            <CustomInputForm
              key={module.key}
              module={module}
              value={value}
              onChange={edit}
              disabled={locked}
              species={catalog.species}
            />
          </fieldset>
          {(module.kind === "matrix" ||
            (module.kind === "generic" &&
              module.parameters.some((p) => p.key === "samples"))) && (
            <details className="custom-section">
              <summary>显式复制本图导入设置</summary>
              <SelectField
                label="复制目标图形"
                value={copyTarget}
                options={catalog.modules
                  .filter(
                    (m) =>
                      (m.kind === "matrix" ||
                        (m.kind === "generic" &&
                          m.parameters.some((p) => p.key === "samples"))) &&
                      m.key !== module.key,
                  )
                  .map((m) => m.key)}
                optionLabels={Object.fromEntries(
                  catalog.modules.map((m) => [m.key, m.label]),
                )}
                onChange={setCopyTarget}
                disabled={locked}
              />
              <button
                disabled={locked || !copyTarget}
                onClick={() => {
                  const target = catalog.modules.find(
                    (m) => m.key === copyTarget,
                  )!;
                  const previous =
                    config.modules[target.key] || defaultValue(target);
                  if (module.kind === "generic") {
                    const importKeys = [
                      "input_sheet",
                      "header_row",
                      "id_column",
                      "label_column",
                      "samples",
                      "transform",
                    ];
                    const nextSettings = { ...previous.settings };
                    for (const k of importKeys) {
                      if (value.settings[k] !== undefined)
                        nextSettings[k] = value.settings[k];
                      else delete nextSettings[k];
                    }
                    setConfig({
                      ...config,
                      modules: {
                        ...config.modules,
                        [target.key]: {
                          inputs: {
                            ...previous.inputs,
                            external_file: value.inputs.external_file || "",
                          },
                          settings: nextSettings,
                        },
                      },
                    });
                    setSaved(
                      "已复制文件及样本配置，目标图的绘图参数保持原值。",
                    );
                    return;
                  }
                  const from = module.key.split("_", 1)[0] + "_matrix_file";
                  const to = target.key.split("_", 1)[0] + "_matrix_file";
                  setConfig({
                    ...config,
                    modules: {
                      ...config.modules,
                      [target.key]: {
                        inputs: {
                          ...previous.inputs,
                          [to]: value.inputs[from] || "",
                        },
                        settings: {
                          ...previous.settings,
                          matrix_source: "自定义文件",
                          matrix_import: value.settings.matrix_import || "{}",
                        },
                      },
                    },
                  });
                  setSaved(
                    "已复制本图文件及导入规则，目标图的绘图样式保持原值。",
                  );
                }}
              >
                复制文件与导入规则
              </button>
            </details>
          )}
          {module.kind === "david" && (
            <section className="custom-section">
              <TextField
                label="DAVID 注册邮箱"
                value={email}
                type="email"
                onChange={setEmail}
                disabled={locked}
              />
              <label className="batch-note">
                <input
                  type="checkbox"
                  checked={online}
                  disabled={locked || !check?.valid}
                  onChange={(e) => setOnline(e.target.checked)}
                />
                确认将以上实际前景和背景提交至 DAVID 在线服务
              </label>
              <p className="batch-note">
                检查和预览不会联网。邮箱仅用于本次执行，不写入草稿或任务配置。
              </p>
            </section>
          )}
          {check && (
            <CheckView
              result={check}
              selectedTerms={value.settings.term_ids || ""}
              onTerms={(terms) =>
                edit({
                  ...value,
                  settings: { ...value.settings, term_ids: terms },
                })
              }
            />
          )}
          {current && job && (
            <section className="custom-section" aria-label="自定义执行状态">
              <p>
                {job.title} · {job.phase} · {job.elapsed.toFixed(1)} 秒
              </p>
              {job.error && <p className="batch-error">{job.error}</p>}
              {job.batch?.rows.map((row) => (
                <div key={row.index}>
                  {row.status}
                  {row.error && <p>{row.error}</p>}
                </div>
              ))}
              {job.task_id && (
                <button onClick={() => onResults(job.task_id!)}>
                  查看结果
                </button>
              )}
              <button disabled={running} onClick={onBatch}>
                在批处理中管理续跑与补图
              </button>
            </section>
          )}
        </div>
        <CustomInlineResults
          key={scope + "|" + module.key}
          workspace={workspace}
          scope={scope}
          module={module.key}
          progress={progress}
          expectedJob={previewJob}
          onResults={onResults}
        />
      </div>
    </section>
  );
}

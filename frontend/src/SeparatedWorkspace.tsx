import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import CustomInputForm, {
  CheckView,
  defaultValue,
  SelectField,
  TextField,
  FileField,
} from "./CustomInputForm";
import type {
  CustomCatalog,
  CustomCheck,
  ModuleValue,
} from "./CustomInputForm";
import CustomInlineResults from "./CustomInlineResults";
import ResultData from "./ResultData";
import type { BatchProgress } from "./batchTypes";
import {
  TablePreviewProvider,
  InputPreviewTarget,
} from "./TablePreviewContext";
import { WorkspacePanes, PreviewTabs } from "./WorkspacePanes";
import ModuleRail from "./ModuleRail";
import FixedInputPreview from "./FixedInputPreview";

type Draft = {
  schema_version: number;
  module: string;
  sources: Record<string, string>;
  values: Record<string, { module: string; value: ModuleValue }>;
  results: Record<string, { job_id: string; task_id: string; status: string }>;
};
type Family = {
  key: string;
  label: string;
  group?: string;
  variants: string[];
};
type Task = {
  dataset?: string;
  custom_module?: string;
  custom_variant?: string;
  custom_job_id?: string;
  created_at?: string;
  status?: string;
  id: string;
  title: string;
  records: {
    label: string;
    source_dir: string;
    metrics: Record<string, string>;
    files: { path: string; label: string }[];
  }[];
};
type Catalog = Omit<CustomCatalog, "draft"> & {
  migration_notes?: string[];
  draft: Draft;
  families: Family[];
};
export function ResultPicker({
  tasks,
  value,
  onChange,
  directory = false,
  label = "从结果库选择",
}: {
  tasks: Task[];
  value: string;
  onChange: (v: string) => void;
  directory?: boolean;
  label?: string;
}) {
  const options = tasks
    .flatMap((t) =>
      t.records.flatMap((r) =>
        directory
          ? [{ path: r.source_dir, label: t.title + " / " + r.label }]
          : r.files
              .filter((f) => /\.(xlsx|csv|tsv|txt)$/i.test(f.path))
              .map((f) => ({ path: f.path, label: t.title + " / " + f.label })),
      ),
    )
    .filter((x) => x.path);
  return (
    <SelectField
      label={label}
      value={value}
      options={[...new Set(options.map((x) => x.path))]}
      optionLabels={Object.fromEntries(options.map((x) => [x.path, x.label]))}
      onChange={onChange}
    />
  );
}
export default function SeparatedWorkspace({
  page,
  workspace,
  progress,
  running,
  onResults,
  transfer,
  onTransfer,
  restoreTask,
  onRestored,
  activeModule,
  onTransferConsumed,
}: {
  onTransferConsumed?: () => void;
  activeModule?: string;
  restoreTask?: string;
  onRestored?: () => void;
  page: "analysis" | "plot";
  workspace: { project: string; results_root: string };
  progress: BatchProgress;
  running: boolean;
  onResults: (task: string) => void;
  transfer?: { task: string; graph: string };
  onTransfer: (task: string, graph: string) => void;
  onBatch: () => void;
}) {
  const [catalog, setCatalog] = useState<Catalog | null>(null),
    [draft, setDraft] = useState<Draft | null>(null),
    [tasks, setTasks] = useState<Task[]>([]),
    [error, setError] = useState(""),
    [blocked, setBlocked] = useState(false),
    [check, setCheck] = useState<
      (CustomCheck & { selection_signature?: string }) | null
    >(null),
    [email, setEmail] = useState(""),
    [confirmed, setConfirmed] = useState(false),
    [busy, setBusy] = useState(false),
    [expected, setExpected] = useState("");
  const [copyTarget, setCopyTarget] = useState("");
  const [draftState, setDraftState] = useState("已恢复配置");
  const saveQueue = useRef<Promise<unknown>>(Promise.resolve()),
    saveRevision = useRef(0);
  useEffect(() => {
    let live = true;
    void api<Catalog>("custom/separated-catalog", { page })
      .then((c) => {
        if (live) {
          setCatalog(c);
          setDraft(c.draft);
          setBlocked(!!c.draft_error);
          setError(c.draft_error);
          setEmail(c.email);
        }
      })
      .catch((e) => setError(e.message));
    void api<Task[]>("tasks").then((t) => {
      if (live) setTasks(t);
    });
    return () => {
      live = false;
    };
  }, [page, workspace.project, workspace.results_root]);
  useEffect(() => {
    if (activeModule) setDraft((d) => d && { ...d, module: activeModule });
  }, [activeModule, catalog]);
  useEffect(() => {
    if (progress.job?.task_id)
      void api<Task[]>("tasks")
        .then(setTasks)
        .catch((e) => setError(e.message));
  }, [progress.job?.task_id]);
  useEffect(() => {
    if (!draft || !catalog || blocked) return;
    setDraftState("保存中…");
    const revision = ++saveRevision.current;
    const timer = setTimeout(() => {
      saveQueue.current = saveQueue.current
        .catch(() => undefined)
        .then(() =>
          api("custom/separated-draft", {
            page,
            workspace,
            config: draft,
          }),
        )
        .then(() => {
          if (revision === saveRevision.current) setDraftState("配置已保存");
        })
        .catch((e) => {
          setError(e.message);
          setBlocked(true);
        });
    }, 500);
    return () => clearTimeout(timer);
  }, [draft, catalog, blocked, page, workspace]);
  useEffect(() => {
    const j = progress.job;
    if (j?.id === expected && j.status !== "running" && j.task_id)
      setExpected("");
  }, [progress.job?.id, progress.job?.status, progress.job?.task_id, expected]);
  const families: Family[] =
    page === "plot"
      ? catalog?.families || []
      : [
          {
            key: "david_enrichment",
            label: "DAVID 富集分析",
            variants: ["david_enrichment"],
          },
          {
            key: "site_count",
            label: "位点数量统计",
            variants: ["site_count"],
          },
        ];
  const family = families.find((f) => f.key === draft?.module) || families[0];
  const variant = draft?.sources[family?.key] || family?.variants[0] || "";
  const key = variant.split(":")[0];
  const module = catalog?.modules.find((m) => m.key === key);
  const value =
    draft?.values[variant]?.value ||
    (module
      ? {
          ...defaultValue(module),
          settings:
            key === "david_enrichment"
              ? {
                  ...defaultValue(module).settings,
                  ...(variant.endsWith(":result")
                    ? {
                        analysis_mode: "preprocessed",
                        dataset: "protein",
                        direction: "both",
                        loc_policy: "keep",
                      }
                    : { analysis_mode: "custom" }),
                }
              : module.kind === "matrix"
                ? {
                    ...defaultValue(module).settings,
                    matrix_source: variant.endsWith(":file")
                      ? "自定义文件"
                      : "本软件分析结果",
                  }
                : defaultValue(module).settings,
        }
      : { inputs: {}, settings: {} });
  useEffect(() => {
    if (!restoreTask || !catalog || !draft) return;
    void api<{
      module: string;
      source_variant?: string;
      modules: Record<string, ModuleValue>;
    }>("custom/task-config", { task: restoreTask, scope: "all" })
      .then((c) => {
        const f =
          page === "plot"
            ? catalog.families.find((f) => f.variants.includes(c.module))
            : null;
        const v = c.modules[c.module];
        const slot =
          c.source_variant ||
          (catalog.modules.find((m) => m.key === c.module)?.kind === "matrix" &&
          v.settings.matrix_source === "自定义文件"
            ? c.module + ":file"
            : c.module === "david_enrichment" &&
                v.settings.analysis_mode === "preprocessed"
              ? c.module + ":result"
              : c.module);
        setDraft({
          ...draft,
          module: f?.key || c.module,
          sources: { ...draft.sources, [f?.key || c.module]: slot },
          values: { ...draft.values, [slot]: { module: c.module, value: v } },
        });
      })
      .catch((e) => setError(e.message))
      .finally(onRestored);
  }, [restoreTask, catalog]);
  const signature = JSON.stringify(
    module?.kind === "enrichment"
      ? {
          ...value,
          settings: Object.fromEntries(
            Object.entries(value.settings).filter(([k]) => k !== "term_ids"),
          ),
        }
      : value,
  );
  useEffect(() => {
    const j = progress.job;
    if (
      !draft ||
      !j?.custom_module ||
      j.project !== workspace.project ||
      j.results_root !== workspace.results_root
    )
      return;
    const analysis = ["david_enrichment", "site_count"].includes(
      j.custom_module,
    );
    if (analysis !== (page === "analysis")) return;
    const slot = j.custom_variant || j.custom_module;
    const old = draft.results?.[slot];
    if (
      old?.job_id === j.id &&
      old.status === j.status &&
      old.task_id === (j.task_id || "")
    )
      return;
    setDraft(
      (d) =>
        d && {
          ...d,
          results: {
            ...d.results,
            [slot]: {
              job_id: j.id,
              task_id: j.task_id || "",
              status: j.status,
            },
          },
        },
    );
  }, [
    progress.job?.id,
    progress.job?.status,
    progress.job?.task_id,
    variant,
    draft?.module,
  ]);
  useEffect(() => {
    if (!draft) return;
    const updates = Object.fromEntries(
      Object.entries(draft.results || {}).flatMap(([slot, attempt]) => {
        const task = tasks.find((t) => t.custom_job_id === attempt.job_id);
        return task &&
          task.status &&
          task.status !== "running" &&
          (attempt.task_id !== task.id || attempt.status !== task.status)
          ? [
              [
                slot,
                {
                  job_id: attempt.job_id,
                  task_id: task.id,
                  status: task.status,
                },
              ],
            ]
          : [];
      }),
    );
    if (Object.keys(updates).length)
      setDraft((d) => d && { ...d, results: { ...d.results, ...updates } });
  }, [tasks, draft?.module]);
  useEffect(() => {
    setCheck(null);
    setConfirmed(false);
    setExpected("");
  }, [variant, signature]);
  useEffect(() => {
    if (!transfer || !catalog || !draft || page !== "plot") return;
    const task = tasks.find((t) => t.id === transfer.task);
    if (!task) return;
    const f = catalog.families.find((x) => x.key === transfer.graph);
    if (!f) return;
    const files = task.records.flatMap((r) => r.files);
    const file =
      files.find((x) =>
        new RegExp(
          transfer.graph.startsWith("kegg")
            ? "kegg_chart\\.csv$"
            : "go_chart\\.csv$",
          "i",
        ).test(x.path),
      ) || files.find((x) => /DAVID.*\.xlsx$/i.test(x.path));
    if (!file && ["go_bubble", "kegg_bubble"].includes(f.key)) {
      setError("此任务未登记对应的富集表，请从结果库选择。");
      return;
    }
    const runner = [
      "pca",
      "pearson",
      "rsd",
      "heatmap",
      "mean_heatmap",
      "volcano",
    ].includes(f.key)
      ? f.key === "volcano"
        ? task.dataset === "acetyl"
          ? "acetyl_volcano"
          : "volcano"
        : (task.dataset === "acetyl" ? "acetyl_" : "protein_") +
          ({ heatmap: "heatmap_six", mean_heatmap: "heatmap_mean" }[f.key] ||
            f.key)
      : f.variants[0];
    const entry: { module: string; value: ModuleValue } = {
      module: runner,
      value: ["go_bubble", "kegg_bubble"].includes(f.key)
        ? { inputs: { enrichment_path: file!.path }, settings: {} }
        : f.key === "site_volcano"
          ? {
              inputs: {
                site_dir:
                  task.records.find((r) => r.source_dir)?.source_dir || "",
              },
              settings: {},
            }
          : {
              inputs: {
                [task.dataset === "acetyl" ? "acetyl_dir" : "preprocess_dir"]:
                  task.records.find((r) => r.source_dir)?.source_dir || "",
              },
              settings:
                f.key === "volcano" ? {} : { matrix_source: "本软件分析结果" },
            },
    };
    const slot = ["go_bubble", "kegg_bubble", "site_volcano"].includes(f.key)
      ? runner + ":library"
      : runner;
    entry.value.settings = {
      ...draft.values[slot]?.value.settings,
      ...entry.value.settings,
    };
    setDraft({
      ...draft,
      module: f.key,
      sources: { ...draft.sources, [f.key]: slot },
      values: { ...draft.values, [slot]: entry },
    });
    onTransferConsumed?.();
  }, [transfer, catalog, tasks]);
  if (!catalog || !draft || !module || !family)
    return <p>{error || "正在读取工作区…"}</p>;
  const edit = (v: ModuleValue) =>
    setDraft({
      ...draft,
      values: { ...draft.values, [variant]: { module: key, value: v } },
    });
  const set = (k: string, v: string) =>
    edit({ ...value, settings: { ...value.settings, [k]: v } });
  const resultMode =
    key === "david_enrichment" &&
    value.settings.analysis_mode === "preprocessed";
  const scope = key.startsWith("generic_") ? "general" : "omics";
  const pickerFields =
    module.kind === "matrix" && !variant.endsWith(":file")
      ? [
          {
            key: key.startsWith("protein_") ? "preprocess_dir" : "acetyl_dir",
            label: "预处理结果",
            kind: "folder",
          },
        ]
      : module.inputs;
  const job = progress.job;

  const current =
    job?.custom_module === key &&
    (job.custom_variant || key) === variant &&
    job.project === workspace.project &&
    job.results_root === workspace.results_root;
  const lock =
    running ||
    busy ||
    blocked ||
    expected === "starting" ||
    (!!expected && expected !== "failed" && progress.job?.id !== expected);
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
  const saved = draft.results?.[variant];
  const resultTask = current
    ? job.status === "complete"
      ? job.task_id
      : ""
    : saved
      ? saved.status === "complete"
        ? saved.task_id
        : ""
      : tasks
          .filter(
            (t) =>
              (t.custom_variant || t.custom_module) === variant &&
              t.status === "complete",
          )
          .sort((a, b) =>
            (b.created_at || "").localeCompare(a.created_at || ""),
          )[0]?.id;
  const labels = (v: string) =>
    v.includes(":library")
      ? v.startsWith("generic_")
        ? "从结果库选择 · 通用表格"
        : "从结果库选择 · 原格式"
      : v.endsWith(":file")
        ? "导入外部文件 · " +
          (v.startsWith("protein_") || v.startsWith("volcano:")
            ? "蛋白组原格式"
            : "乙酰化组原格式")
        : v.startsWith("generic_")
          ? "导入外部文件 · 通用表格"
          : v.startsWith("protein_") || v === "volcano"
            ? "从结果库选择 · 蛋白组原算法"
            : v.startsWith("acetyl_")
              ? "从结果库选择 · 乙酰化组原算法"
              : "导入外部文件 · 原格式";
  return (
    <TablePreviewProvider
      key={variant + workspace.project + workspace.results_root}
    >
      <section
        className={
          "separated-workspace" + (activeModule ? " external-module" : "")
        }
        aria-label={page === "analysis" ? "数据分析工作区" : "绘图工作区"}
      >
        {!activeModule && (
          <ModuleRail
            items={families}
            value={family.key}
            onChange={(key) => setDraft({ ...draft, module: key })}
            label="图形"
          />
        )}
        <WorkspacePanes
          storageKey={page}
          config={
            <div className="custom-form-area">
              <h2>
                {family.label}
                <small className="draft-state">{draftState}</small>
              </h2>
              {error && (
                <p role="alert" className="batch-error">
                  {error}
                </p>
              )}
              {catalog.migration_notes?.map((note) => (
                <p className="batch-note" key={note}>
                  {note}
                </p>
              ))}
              {blocked && (
                <button
                  onClick={() =>
                    void perform(async () => {
                      await api("custom/separated-draft", {
                        page,
                        workspace,
                        config: draft,
                        reset: true,
                      });
                      setBlocked(false);
                      setError("");
                    })
                  }
                >
                  备份旧草稿并保存当前表单
                </button>
              )}
              {family.variants.length > 1 && (
                <SelectField
                  label="数据来源与格式"
                  value={variant}
                  options={family.variants}
                  optionLabels={Object.fromEntries(
                    family.variants.map((v) => [v, labels(v)]),
                  )}
                  onChange={(v) =>
                    setDraft({
                      ...draft,
                      sources: { ...draft.sources, [family.key]: v },
                    })
                  }
                />
              )}
              {key === "david_enrichment" && (
                <SelectField
                  label="DAVID 数据来源"
                  value={variant}
                  options={["david_enrichment", "david_enrichment:result"]}
                  optionLabels={{
                    david_enrichment: "自定义基因集",
                    "david_enrichment:result": "本软件分析结果",
                  }}
                  onChange={(v) =>
                    setDraft({
                      ...draft,
                      sources: { ...draft.sources, [family.key]: v },
                    })
                  }
                />
              )}
              <fieldset disabled={lock}>
                {resultMode ? (
                  <>
                    <SelectField
                      label="分析结果类型"
                      value={value.settings.dataset || "protein"}
                      options={["protein", "acetyl"]}
                      optionLabels={{ protein: "蛋白组", acetyl: "乙酰化组" }}
                      onChange={(v) => set("dataset", v)}
                    />
                    <ResultPicker
                      tasks={tasks}
                      directory
                      value={
                        value.inputs[
                          value.settings.dataset === "acetyl"
                            ? "acetyl_dir"
                            : "preprocess_dir"
                        ] || ""
                      }
                      onChange={(v) =>
                        edit({
                          ...value,
                          inputs: {
                            ...value.inputs,
                            [value.settings.dataset === "acetyl"
                              ? "acetyl_dir"
                              : "preprocess_dir"]: v,
                          },
                        })
                      }
                    />
                    <SelectField
                      label="编号集合"
                      value={value.settings.direction || "both"}
                      options={["up", "down", "both"]}
                      onChange={(v) => set("direction", v)}
                    />
                    <SelectField
                      label="物种"
                      value={value.settings.species || ""}
                      options={catalog.species}
                      onChange={(v) => set("species", v)}
                    />
                    <SelectField
                      label="编号类型"
                      value={value.settings.id_type || "REFSEQ_PROTEIN"}
                      options={["REFSEQ_PROTEIN", "ENTREZ_GENE_ID"]}
                      onChange={(v) => set("id_type", v)}
                    />
                    <SelectField
                      label="背景规则"
                      value={value.settings.background_mode || "david"}
                      options={["david", "source", "file"]}
                      onChange={(v) => set("background_mode", v)}
                    />
                    {value.settings.background_mode === "file" && (
                      <FileField
                        label="背景文件"
                        value={value.inputs.background_file || ""}
                        onChange={(v) =>
                          edit({
                            ...value,
                            inputs: { ...value.inputs, background_file: v },
                            settings: { ...value.settings, background_file: v },
                          })
                        }
                      />
                    )}
                    <SelectField
                      label="LOC 规则"
                      value={value.settings.loc_policy || "keep"}
                      options={["keep", "exclude"]}
                      onChange={(v) => set("loc_policy", v)}
                    />
                    <SelectField
                      label="连接方式"
                      value={value.settings.connection_mode || "system"}
                      options={["system", "direct"]}
                      onChange={(v) => set("connection_mode", v)}
                    />
                    <TextField
                      label="EASE 阈值"
                      value={value.settings.ease_threshold || "1.0"}
                      onChange={(v) => set("ease_threshold", v)}
                    />
                    <TextField
                      label="最少基因数"
                      value={value.settings.min_count || "2"}
                      onChange={(v) => set("min_count", v)}
                    />
                  </>
                ) : (
                  <>
                    {(variant.endsWith(":library") ||
                    (module.kind === "matrix" && !variant.endsWith(":file")) ||
                    (module.kind === "volcano" && !variant.endsWith(":file"))
                      ? pickerFields
                      : []
                    ).map((f) => (
                      <ResultPicker
                        key={f.key}
                        tasks={tasks}
                        directory={
                          f.kind === "folder" || f.key.endsWith("_dir")
                        }
                        label={f.label + " · 从结果库选择"}
                        value={value.inputs[f.key] || ""}
                        onChange={(v) =>
                          edit({
                            ...value,
                            inputs: { ...value.inputs, [f.key]: v },
                          })
                        }
                      />
                    ))}
                    <CustomInputForm
                      module={module}
                      value={value}
                      onChange={edit}
                      disabled={lock}
                      species={catalog.species}
                      batch={
                        module.kind === "matrix" ||
                        (module.kind === "volcano" &&
                          !variant.endsWith(":file"))
                      }
                    />
                    {![
                      "matrix",
                      "volcano",
                      "generic",
                      "external_pair",
                      "david",
                    ].includes(module.kind) && (
                      <FixedInputPreview paths={Object.values(value.inputs)} />
                    )}
                  </>
                )}
                {key === "david_enrichment" && (
                  <>
                    <TextField
                      label="DAVID 注册邮箱"
                      value={email}
                      type="email"
                      onChange={setEmail}
                    />
                    <label>
                      <input
                        type="checkbox"
                        checked={confirmed}
                        disabled={!check?.valid}
                        onChange={(e) => setConfirmed(e.target.checked)}
                      />
                      确认提交以上实际列表到 DAVID 在线服务
                    </label>
                  </>
                )}
                <div className="batch-toolbar">
                  {((module.kind === "matrix" && variant.endsWith(":file")) ||
                    (module.kind === "generic" &&
                      module.parameters.some((p) => p.key === "samples"))) && (
                    <details>
                      <summary>显式复制本图导入设置</summary>
                      <SelectField
                        label="复制目标图形"
                        value={copyTarget}
                        options={catalog.modules
                          .filter(
                            (m) =>
                              m.key !== key &&
                              m.kind === module.kind &&
                              (m.kind === "matrix" ||
                                m.parameters.some((p) => p.key === "samples")),
                          )
                          .map((m) => m.key)}
                        optionLabels={Object.fromEntries(
                          catalog.modules.map((m) => [m.key, m.label]),
                        )}
                        onChange={setCopyTarget}
                      />
                      <button
                        disabled={!copyTarget || lock}
                        onClick={() => {
                          const target = catalog.modules.find(
                            (m) => m.key === copyTarget,
                          )!;
                          const slot =
                            copyTarget +
                            (target.kind === "matrix" ? ":file" : "");
                          const previous =
                            draft.values[slot]?.value || defaultValue(target);
                          const fields = [
                            "matrix_source",
                            "matrix_import",
                            "samples",
                            "input_sheet",
                            "header_row",
                            "id_column",
                            "label_column",
                            "transform",
                          ];
                          const copied = Object.fromEntries(
                            Object.entries(value.settings).filter(([k]) =>
                              fields.includes(k),
                            ),
                          );
                          const inputs =
                            target.kind === "matrix"
                              ? {
                                  [copyTarget.split("_")[0] + "_matrix_file"]:
                                    value.inputs[
                                      key.split("_")[0] + "_matrix_file"
                                    ] || "",
                                }
                              : { ...value.inputs };
                          setDraft({
                            ...draft,
                            values: {
                              ...draft.values,
                              [slot]: {
                                module: copyTarget,
                                value: {
                                  inputs,
                                  settings: { ...previous.settings, ...copied },
                                },
                              },
                            },
                          });
                        }}
                      >
                        复制文件与导入规则
                      </button>
                    </details>
                  )}
                  <button
                    disabled={lock}
                    onClick={() =>
                      void perform(async () =>
                        setCheck(
                          await api("custom/check", { module: key, value }),
                        ),
                      )
                    }
                  >
                    检查与预览
                  </button>
                  <button
                    disabled={
                      lock ||
                      !check?.valid ||
                      (key === "david_enrichment" && !confirmed)
                    }
                    onClick={() =>
                      void perform(async () => {
                        setExpected("starting");
                        setDraft(
                          (d) =>
                            d && {
                              ...d,
                              results: {
                                ...d.results,
                                [variant]: {
                                  job_id: "starting",
                                  task_id: "",
                                  status: "running",
                                },
                              },
                            },
                        );
                        try {
                          const j = await api<{ id: string }>("custom/run", {
                            workspace,
                            variant,
                            scope,
                            config: {
                              schema_version: 1,
                              module: key,
                              modules: { [key]: value },
                            },
                            email,
                            confirm_online: confirmed,
                            selection_signature:
                              check?.david?.selection_signature ||
                              check?.selection_signature,
                          });
                          setExpected(j.id);
                          setDraft(
                            (d) =>
                              d && {
                                ...d,
                                results: {
                                  ...d.results,
                                  [variant]: {
                                    job_id: j.id,
                                    task_id: "",
                                    status: "running",
                                  },
                                },
                              },
                          );
                          setConfirmed(false);
                        } catch (e) {
                          setExpected("failed");
                          setDraft(
                            (d) =>
                              d && {
                                ...d,
                                results: {
                                  ...d.results,
                                  [variant]: {
                                    job_id: "failed",
                                    task_id: "",
                                    status: "failed",
                                  },
                                },
                              },
                          );
                          throw e;
                        }
                      })
                    }
                  >
                    {page === "plot" ? "开始绘图" : "开始分析"}
                  </button>
                </div>
              </fieldset>
              <button
                disabled={!running}
                onClick={() => void api("cancel", {})}
              >
                取消
              </button>
            </div>
          }
          preview={
            <PreviewTabs
              inputIdentity={JSON.stringify([
                value.inputs,
                value.settings.input_sheet,
                value.settings.header_row,
                value.settings.matrix_import,
              ])}
              input={<InputPreviewTarget />}
              check={
                <>
                  {check && (
                    <CheckView
                      result={check}
                      selectedTerms={value.settings.term_ids || ""}
                      onTerms={(terms) => set("term_ids", terms)}
                    />
                  )}
                  {resultMode && check && (
                    <textarea
                      aria-label="完整实际提交列表"
                      readOnly
                      value={(check.rows || [])
                        .map((r) => r.join("\t"))
                        .join("\n")}
                    />
                  )}
                </>
              }
              checkIdentity={check}
              resultIdentity={
                current ? job.id + "|" + job.status : resultTask || expected
              }
              result={
                page === "plot" ? (
                  <CustomInlineResults
                    workspace={workspace}
                    scope={scope}
                    module={key}
                    variant={variant}
                    progress={progress}
                    expectedJob={
                      expected ||
                      (!current && saved && saved.status !== "complete"
                        ? "failed"
                        : "")
                    }
                    onResults={onResults}
                  />
                ) : (
                  <div className="analysis-result-panel">
                    {current && job.status === "running" && <p>{job.phase}</p>}
                    {current && job.error && <p role="alert">{job.error}</p>}
                    {resultTask ? (
                      <>
                        <ResultData
                          task={resultTask}
                          prefer={
                            key === "david_enrichment"
                              ? "DAVID_results.xlsx"
                              : undefined
                          }
                        />
                        <dl>
                          {tasks
                            .find((t) => t.id === resultTask)
                            ?.records.flatMap((r) =>
                              Object.entries(r.metrics || {}),
                            )
                            .filter(([k]) =>
                              /^(foreground|background|mapped|david_species|david_mapping|david_population|species|id_type|submitted|status|result_note)/.test(
                                k,
                              ),
                            )
                            .map(([k, v], i) => (
                              <div key={i}>
                                <dt>{k}</dt>
                                <dd>{v}</dd>
                              </div>
                            ))}
                        </dl>
                        {key === "david_enrichment" ? (
                          <div className="handoff-actions">
                            <button
                              onClick={() =>
                                onTransfer(resultTask, "go_bubble")
                              }
                            >
                              用此结果绘制 GO 图
                            </button>
                            <button
                              onClick={() =>
                                onTransfer(resultTask, "kegg_bubble")
                              }
                            >
                              用此结果绘制 KEGG 图
                            </button>
                          </div>
                        ) : (
                          <>
                            <p>
                              位点统计结果与图形已按原流程生成；可在结果库继续查看数据与图片。
                            </p>
                            <button
                              onClick={() =>
                                onTransfer(resultTask, "site_volcano")
                              }
                            >
                              用此结果绘制位点火山图
                            </button>
                          </>
                        )}
                        <button onClick={() => onResults(resultTask)}>
                          结果文件与详情
                        </button>
                      </>
                    ) : (
                      <p>尚无本次来源的成功结果。</p>
                    )}
                  </div>
                )
              }
            />
          }
        />
      </section>
    </TablePreviewProvider>
  );
}

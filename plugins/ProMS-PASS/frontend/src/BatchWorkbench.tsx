import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@heroui/react";
import {
  Play,
  Square,
  Plus,
  Copy,
  Trash2,
  ArrowUp,
  ArrowDown,
  FolderOpen,
  Upload,
  Download,
  RefreshCw,
} from "lucide-react";
import { api } from "./api";
import { discardDraft, scheduleDraft } from "./draftSaves";
import BatchCustomInputs from "./BatchCustomInputs";
import {
  ParameterFields,
  FileField,
  ListInput,
  parseObject,
  type ListSpec,
} from "./CustomInputForm";
import type { WorkflowConfig } from "./workspace";
import type {
  BatchCatalog,
  BatchConfig,
  BatchPreset,
  BatchParam,
  BatchPlan,
  BatchProgress,
  BatchHistory,
  Preparation,
} from "./batchTypes";

const clone = <T,>(v: T): T => structuredClone(v);
const statuses: Record<string, string> = {
  queued: "等待",
  running: "运行中",
  complete: "完成",
  completed: "完成",
  partial: "部分完成",
  failed: "失败",
  cancelled: "已取消",
  skipped: "跳过",
  blocked: "上游未完成",
  reused: "已复用",
  pending: "待执行",
};
const choiceLabels: Record<string, Record<string, string>> = {
  analysis_mode: { preprocessed: "预处理结果", custom: "自定义基因集" },
  dataset: { protein: "蛋白组", acetyl: "乙酰化组" },
  direction: { up: "上调", down: "下调", both: "分别分析上下调" },
  background_mode: {
    david: "DAVID 默认背景",
    source: "已有分析可比较集合",
    file: "指定背景文件",
  },
  id_type: { REFSEQ_PROTEIN: "RefSeq Protein", ENTREZ_GENE_ID: "NCBI GeneID" },
  connection_mode: { system: "跟随系统代理", direct: "直接连接" },
  loc_policy: { keep: "保留", exclude: "排除" },
};
function download(text: string, name: string) {
  const url = URL.createObjectURL(
    new Blob([text], { type: "text/plain;charset=utf-8" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function Parameters({
  params,
  values,
  onChange,
  disabled,
  choose,
}: {
  params: BatchParam[];
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
  disabled: boolean;
  choose: (kind: string, apply: (p: string) => void) => void;
}) {
  return (
    <div className="batch-properties">
      {params.map((p) => (
        <label className="batch-property" key={p.key} title={p.description}>
          <span>{p.label}</span>
          <div>
            {p.choices.length > 0 ? (
              <select
                aria-label={p.label}
                disabled={disabled || p.editable === false}
                value={values[p.key] ?? p.default}
                onChange={(e) => onChange(p.key, e.target.value)}
              >
                {p.choices.map((c) => (
                  <option key={c} value={c}>
                    {choiceLabels[p.key]?.[c] || c || "请选择…"}
                  </option>
                ))}
              </select>
            ) : p.kind === "boolean" ? (
              <select
                aria-label={p.label}
                disabled={disabled}
                value={values[p.key] ?? p.default}
                onChange={(e) => onChange(p.key, e.target.value)}
              >
                <option value="true">是</option>
                <option value="false">否</option>
              </select>
            ) : (
              <>
                <input
                  aria-label={p.label}
                  disabled={disabled || p.editable === false}
                  type={
                    p.kind === "number" || p.kind === "integer"
                      ? "number"
                      : "text"
                  }
                  step={p.kind === "integer" ? 1 : "any"}
                  min={p.minimum ?? undefined}
                  max={p.maximum ?? undefined}
                  value={values[p.key] ?? p.default}
                  onChange={(e) => onChange(p.key, e.target.value)}
                />
                {(p.kind === "file" || p.kind === "folder") && (
                  <button
                    type="button"
                    disabled={disabled}
                    aria-label={`选择${p.label}`}
                    onClick={() =>
                      choose(p.kind, (path) => onChange(p.key, path))
                    }
                  >
                    …
                  </button>
                )}
              </>
            )}
          </div>
        </label>
      ))}
    </div>
  );
}

export default function BatchWorkbench({
  workspace,
  running,
  progress,
  currentInput,
  notify,
  onResults,
  restoreTask,
  onRestored,
  resultsRevision = 0,
  suspendDraft = false,
}: {
  workspace: { project: string; results_root: string };
  running: boolean;
  resultsRevision?: number;
  suspendDraft?: boolean;
  progress: BatchProgress;
  currentInput: WorkflowConfig;
  notify: (s: string) => void;
  onResults: (task: string) => void;
  restoreTask: string;
  onRestored: () => void;
}) {
  const [catalog, setCatalog] = useState<BatchCatalog | null>(null);
  const [config, setConfig] = useState<BatchConfig | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState("");
  const [draftBlocked, setDraftBlocked] = useState(false);
  const [tab, setTab] = useState("flow");
  const [module, setModule] = useState("preprocess");
  const [rowIndex, setRowIndex] = useState(0);
  const [selectedPreset, setSelectedPreset] = useState("");
  const [presetName, setPresetName] = useState("");
  const [plan, setPlan] = useState<BatchPlan>({
    errors: [],
    required: [],
    optional: [],
    preview: "",
    rows: [],
  });
  const [allFields, setAllFields] = useState(false);
  const [email, setEmail] = useState("");
  const [history, setHistory] = useState<BatchHistory[]>([]);
  const [historyId, setHistoryId] = useState("");
  const [artifacts, setArtifacts] = useState<{ label: string; path: string }[]>(
    [],
  );
  const [mapping, setMapping] = useState<Preparation["sample_mapping"]>([]);
  const [mapDataset, setMapDataset] = useState("protein");
  const [mapSource, setMapSource] = useState("");
  const [csvMode, setCsvMode] = useState("append");
  useEffect(() => {
    setMapping([]);
    setMapSource("");
  }, [rowIndex]);
  const filePreset = useRef<HTMLInputElement>(null);
  const fileCsv = useRef<HTMLInputElement>(null);
  const alive = useRef(true);
  const request = useCallback(
    async <T,>(action: string, body: unknown = {}) =>
      api<T>("batch/" + action, body),
    [],
  );
  const perform = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    alive.current = true;
    void request<BatchCatalog>("catalog")
      .then((c) => {
        if (alive.current) {
          setCatalog(c);
          setConfig(c.config);
          setPresetName(c.config.preset.name);
          setEmail(c.email);
          setHistory(c.history);
          setModule(c.config.preset.stages[0] || "preprocess");
          setDraft("已恢复批处理草稿");
          if (c.draft_error) {
            setError(c.draft_error);
            setDraftBlocked(true);
          }
        }
      })
      .catch((e) => setError(e.message));
    return () => {
      alive.current = false;
    };
  }, [request]);
  useLayoutEffect(() => {
    if (!config || draftBlocked || suspendDraft) return;
    setDraft("待保存");
    scheduleDraft("batch", {
      write: () => request("draft", { config, workspace }),
      saved: () => setDraft("已保存"),
      failed: (e) => {
        setDraft("保存失败");
        setError(e.message);
      },
    }, 450);
  }, [
    config,
    workspace.project,
    workspace.results_root,
    request,
    draftBlocked,
    suspendDraft,
  ]);
  useEffect(() => {
    if (!config) return;
    let active = true;
    const timer = setTimeout(() => {
      void request<BatchPlan>("plan", { config })
        .then((v) => {
          if (active) setPlan(v);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [config, request]);
  const job =
    progress.job?.kind === "batch" &&
    progress.job.project === workspace.project &&
    progress.job.results_root === workspace.results_root
      ? progress.job
      : null;
  useEffect(() => {
    if (job?.status === "running") return;
    void request<BatchHistory[]>("history")
      .then((entries) => {
        setHistory(entries);
        setHistoryId((value) => entries.some((entry) => entry.id === value) ? value : "");
      })
      .catch((e) => setError(e.message));
    if (!job?.task_id) {
      setArtifacts([]);
      return;
    }
    void request<{ files: { label: string; path: string }[] }>("artifacts", {
      task: job.task_id,
    })
      .then((v) => setArtifacts(v.files))
      .catch((e) => setError(e.message));
  }, [job?.status, job?.task_id, request, resultsRevision]);
  const restore = useCallback(
    async (action: string, id?: string, task?: string) => {
      const v = await request<BatchConfig>("restore", { action, id, task });
      setConfig({
        ...v,
        resume_id: action === "copy" ? "" : v.resume_id,
        replot_id: action === "copy" ? "" : v.replot_id,
      });
      setPresetName(v.preset.name);
      setRowIndex(0);
      setModule(v.preset.stages[0] || "preprocess");
      setTab(action === "resume" ? "run" : "flow");
      setError("");
    },
    [request],
  );
  useEffect(() => {
    if (!restoreTask || !catalog) return;
    void restore("copy", undefined, restoreTask)
      .catch((e) => setError(e.message))
      .finally(onRestored);
  }, [restoreTask, catalog, restore, onRestored]);
  if (!config || !catalog)
    return (
      <div className="batch-loading">{error || "正在读取批处理配置…"}</div>
    );
  const preset = config.preset;
  const locked = running || busy || !!config.resume_id || draftBlocked;
  const structural = locked || !!config.replot_id;
  const selected = catalog.modules.find((m) => m.key === module);
  const row = config.items[rowIndex];
  const fieldLabel = (key: string) =>
    catalog.fields.find((f) => f.key === key)?.label || key;
  const stageLabel = (key: string) =>
    catalog.modules.find((m) => m.key === key)?.label || key;
  const editPreset = (patch: Partial<BatchPreset>) =>
    setConfig((c) => (c ? { ...c, preset: { ...c.preset, ...patch } } : c));
  const editRow = (patch: Record<string, string>) =>
    setConfig((c) =>
      c
        ? {
            ...c,
            items: c.items.map((r, i) =>
              i === rowIndex ? { ...r, ...patch } : r,
            ),
          }
        : c,
    );
  const choose = async (kind: string, apply: (p: string) => void) => {
    await perform(async () => {
      const v = await api<{ path: string }>("choose", {
        kind: kind === "folder" ? "folder" : "file",
      });
      if (v.path) apply(v.path);
    });
  };
  const addRow = (value: Record<string, string> = {}) => {
    setConfig((c) =>
      c
        ? {
            ...c,
            items: [
              ...c.items,
              {
                ...Object.fromEntries(catalog.fields.map((f) => [f.key, ""])),
                label: `比较 ${c.items.length + 1}`,
                ...value,
              },
            ],
          }
        : c,
    );
    setRowIndex(config.items.length);
    setTab("data");
  };
  const syncPreparation = (p: BatchPreset) => {
    const datasets =
      p.workflow_mode === "protein"
        ? ["protein"]
        : p.workflow_mode === "acetyl"
          ? ["acetyl"]
          : p.workflow_mode === "joint"
            ? ["protein", "acetyl"]
            : [
                ...(p.stages.includes("preprocess") ? ["protein"] : []),
                ...(p.stages.includes("acetyl") ? ["acetyl"] : []),
              ];
    return {
      ...p,
      preparation_settings: {
        ...clone(catalog.preparation_default),
        ...p.preparation_settings,
        source_dir: "",
        datasets: datasets.length ? datasets : ["protein"],
      },
    };
  };
  const selectStage = (key: string, checked: boolean) => {
    const stages = catalog.modules
      .filter((m) => (m.key === key ? checked : preset.stages.includes(m.key)))
      .map((m) => m.key);
    editPreset(syncPreparation({ ...preset, stages, workflow_mode: "custom" }));
  };
  const setMode = (value: string) => {
    let stages = preset.stages;
    if (value !== "custom")
      stages = catalog.modules
        .filter((m) =>
          [
            ...(stages.includes("maxquant_import") ? ["maxquant_import"] : []),
            ...(value !== "acetyl" ? ["preprocess", "volcano"] : []),
            ...(value !== "protein" ? ["acetyl", "acetyl_volcano"] : []),
          ].includes(m.key),
        )
        .map((m) => m.key);
    editPreset(syncPreparation({ ...preset, workflow_mode: value, stages }));
  };
  const graphValues =
    module === "volcano"
      ? { ...preset.plot, ...preset.graph_settings[module] }
      : module === "acetyl_volcano"
        ? { ...preset.acetyl_plot, ...preset.graph_settings[module] }
        : preset.graph_settings[module] || {};
  const setGraph = (key: string, value: string) => {
    const patch: Partial<BatchPreset> = {
      graph_settings: {
        ...preset.graph_settings,
        [module]: { ...graphValues, [key]: value },
      },
    };
    if (module === "volcano") patch.plot = { ...preset.plot, [key]: value };
    if (module === "acetyl_volcano")
      patch.acetyl_plot = { ...preset.acetyl_plot, [key]: value };
    editPreset(patch);
  };
  const prep = {
    ...clone(catalog.preparation_default),
    ...preset.preparation_settings,
  };
  const manage = async (action: string) => {
    await perform(async () => {
      if (action === "export") {
        const v = await request<{ text: string; filename: string }>("presets", {
          action,
          preset,
        });
        download(v.text, v.filename);
        return;
      }
      const name = presetName.trim();
      if (["save", "update", "rename"].includes(action) && !name)
        throw new Error("请填写预设名称。");
      const v = await request<{ presets: BatchCatalog["presets"] }>("presets", {
        action,
        name: action === "save" ? name : selectedPreset,
        new_name: name,
        preset: { ...preset, name },
      });
      setCatalog({ ...catalog, presets: v.presets });
      if (action === "save" || action === "update" || action === "rename") {
        editPreset({ name });
        setSelectedPreset(name);
      }
      if (action === "delete") setSelectedPreset("");
      notify("预设已更新。");
    });
  };
  const canUpdate =
    !!selectedPreset &&
    !catalog.presets.find((p) => p.name === selectedPreset)?.builtin;
  const activeFields = ["label", ...plan.required, ...plan.optional].filter(
    (key, i, a) => a.indexOf(key) === i,
  );
  const visibleFields = catalog.fields.filter(
    (f) =>
      ![
        "preparation_overrides",
        "gene_set_inputs",
        "matrix_inputs",
        "matrix_files",
        "graph_inputs",
      ].includes(f.key) &&
      (allFields || activeFields.includes(f.key)),
  );
  const requiredMissing = plan.rows.filter((r) => r.missing.length).length;
  const selectedHistory = history.find((h) => h.id === historyId);
  const david = { ...catalog.david_defaults, ...preset.david_settings };
  const backgroundImport = parseObject<ListSpec>(david.background_import);
  const inspectSamples = async () => {
    await perform(async () => {
      if (!mapSource.trim())
        throw new Error("请先填写本组 MaxQuant 来源目录。");
      const v = await request<{
        sample_mapping: Preparation["sample_mapping"];
      }>("inspect", { source: mapSource });
      setMapping(v.sample_mapping || []);
      if (!v.sample_mapping?.length) throw new Error("未识别到可分组的样本。");
    });
  };
  const applyMapping = () => {
    try {
      const overrides = JSON.parse(row.preparation_overrides || "{}");
      if (
        !overrides ||
        Array.isArray(overrides) ||
        typeof overrides !== "object"
      )
        throw new Error("本行覆盖配置不是 JSON 对象");
      overrides[mapDataset] = {
        ...(overrides[mapDataset] ||
          preset.preparation_by_dataset?.[mapDataset] ||
          prep),
        source_key: "maxquant",
        source_dir: mapSource,
        datasets: [mapDataset],
        sample_mapping: mapping,
      };
      editRow({ preparation_overrides: JSON.stringify(overrides) });
      notify("样本分组已应用到本行。");
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <section className="batch-workspace" aria-label="新版批处理工作区">
      {draftBlocked && (
        <div className="batch-error" role="alert">
          旧批处理草稿保留，自动保存已停止。
          <button
            disabled={running || busy}
            onClick={() =>
              void perform(async () => {
                await discardDraft("batch");
                await request("draft", { workspace, config, reset: true });
                setDraftBlocked(false);
                setError("");
              })
            }
          >
            备份旧批处理草稿并新建
          </button>
        </div>
      )}
      <div className="batch-toolbar" aria-label="批处理预设">
        <label htmlFor="batch-preset">预设</label>
        <select
          id="batch-preset"
          value={selectedPreset}
          disabled={structural}
          onChange={(e) => setSelectedPreset(e.target.value)}
        >
          <option value="">当前配置</option>
          {catalog.presets.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name}
              {p.builtin ? " · 内置" : ""}
            </option>
          ))}
        </select>
        <Button
          variant="secondary"
          isDisabled={structural || !selectedPreset}
          onPress={() => {
            const p = catalog.presets.find((p) => p.name === selectedPreset);
            if (p) {
              editPreset(clone(p.value));
              setPresetName(p.name);
              setModule(p.value.stages[0] || "preprocess");
            }
          }}
        >
          载入
        </Button>
        <input
          aria-label="批处理预设名称"
          value={presetName}
          disabled={structural}
          placeholder="预设名称"
          onChange={(e) => setPresetName(e.target.value)}
          maxLength={100}
        />
        <Button
          variant="secondary"
          isDisabled={structural || !presetName.trim()}
          onPress={() => void manage("save")}
        >
          另存
        </Button>
        <details className="batch-menu">
          <summary>管理</summary>
          <div>
            <button
              disabled={structural || !canUpdate}
              onClick={() => void manage("update")}
            >
              保存修改
            </button>
            <button
              disabled={structural || !canUpdate}
              onClick={() => void manage("rename")}
            >
              重命名为所填名称
            </button>
            <button
              disabled={structural || !selectedPreset}
              onClick={() => void manage("delete")}
            >
              {catalog.presets.find((p) => p.name === selectedPreset)?.builtin
                ? "隐藏内置模板"
                : "删除预设（保留备份）"}
            </button>
            <button
              disabled={structural}
              onClick={() => filePreset.current?.click()}
            >
              导入预设 JSON…
            </button>
            <button
              disabled={busy || running}
              onClick={() => void manage("export")}
            >
              导出当前预设…
            </button>
            <button
              disabled={structural}
              onClick={() => void manage("restore_templates")}
            >
              恢复内置模板
            </button>
            <button
              disabled={structural}
              onClick={() => {
                const p = clone(catalog.presets[0]?.value || preset);
                p.name = "新建流程";
                p.stages = [];
                p.workflow_mode = "custom";
                p.source_layout = "separate";
                editPreset(p);
                setPresetName(p.name);
                setSelectedPreset("");
              }}
            >
              新建空流程
            </button>
          </div>
        </details>
        <span className="batch-draft">
          {draft}
          {selectedPreset &&
          JSON.stringify(preset) !==
            JSON.stringify(
              catalog.presets.find((p) => p.name === selectedPreset)?.value,
            )
            ? " · 预设有修改"
            : ""}
        </span>
      </div>
      <input
        ref={filePreset}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f)
            void perform(async () => {
              const v = await request<{ presets: BatchCatalog["presets"] }>(
                "presets",
                { action: "import", preset: await f.text() },
              );
              setCatalog({ ...catalog, presets: v.presets });
              notify("预设已导入，请选择并载入。");
            });
        }}
      />
      {error && (
        <div className="batch-error" role="alert">
          {error}
          <button aria-label="关闭批处理提示" onClick={() => setError("")}>
            ×
          </button>
        </div>
      )}
      {(config.resume_id || config.replot_id) && (
        <div className="batch-mode-note">
          {config.resume_id
            ? "续跑模式：沿用原批次配置，校验输入与已完成结果后继续。"
            : "补图模式：保留原流程和输入，仅修改绘图参数。"}
          <Button
            variant="secondary"
            isDisabled={running || busy}
            onPress={() =>
              setConfig({ ...config, resume_id: "", replot_id: "" })
            }
          >
            转为新批次
          </Button>
        </div>
      )}
      <div className="batch-tabs" role="tablist" aria-label="批处理页面">
        {[
          ["flow", "流程与参数"],
          ["data", `批次数据 (${config.items.length})`],
          ["run", "运行与结果"],
        ].map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
        <span>
          {preset.stages.length} 个模块 ·{" "}
          {requiredMissing
            ? `${requiredMissing} 组待补充输入`
            : `${config.items.length} 组数据`}
        </span>
      </div>
      {tab === "flow" && (
        <div className="batch-flow">
          <aside className="batch-modules">
            <div className="batch-section-heading">
              模块
              <select
                aria-label="批处理流程类型"
                value={preset.workflow_mode || "custom"}
                disabled={structural}
                onChange={(e) => setMode(e.target.value)}
              >
                <option value="protein">蛋白组</option>
                <option value="acetyl">乙酰化组</option>
                <option value="joint">联合分析</option>
                <option value="custom">自定义组合</option>
              </select>
            </div>
            {Array.from(new Set(catalog.modules.map((m) => m.group))).map(
              (group) => (
                <div key={group}>
                  <h3>{group}</h3>
                  {catalog.modules
                    .filter((m) => m.group === group)
                    .map((m) => (
                      <div
                        className={
                          "batch-module " + (module === m.key ? "selected" : "")
                        }
                        key={m.key}
                      >
                        <input
                          aria-label={`启用${m.label}`}
                          type="checkbox"
                          checked={preset.stages.includes(m.key)}
                          disabled={structural}
                          onChange={(e) => selectStage(m.key, e.target.checked)}
                        />
                        <button onClick={() => setModule(m.key)}>
                          {m.label}
                        </button>
                      </div>
                    ))}
                </div>
              ),
            )}
          </aside>
          <div className="batch-inspector">
            <div className="batch-section-heading">
              {selected?.label || "参数"}
              <span>
                {preset.stages.includes(module) ? "已启用" : "未启用"}
              </span>
            </div>
            {(module === "preprocess" || module === "acetyl") && (
              <>
                <Parameters
                  params={catalog.analysis_parameters}
                  values={preset.analysis}
                  onChange={(k, v) =>
                    editPreset({ analysis: { ...preset.analysis, [k]: v } })
                  }
                  disabled={structural}
                  choose={choose}
                />
                <div className="batch-section-heading">样本设计</div>
                <label className="batch-property">
                  <span>设计文件</span>
                  <div>
                    <input
                      aria-label="批处理样本设计文件"
                      disabled={structural}
                      value={preset.design_file}
                      onChange={(e) =>
                        editPreset({
                          design_file: e.target.value,
                          design_rows: [],
                        })
                      }
                    />
                    <button
                      disabled={structural}
                      onClick={() =>
                        void choose("file", (p) =>
                          editPreset({ design_file: p, design_rows: [] }),
                        )
                      }
                    >
                      …
                    </button>
                  </div>
                </label>
                <p className="batch-note">
                  使用所选
                  CSV；填写下方分组后，运行时生成独立设计快照。蛋白与乙酰化流程共用此设计。
                </p>
                <table className="batch-small-table">
                  <thead>
                    <tr>
                      <th>样本列名</th>
                      <th>组别</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {(preset.design_rows || []).map((r, i) => (
                      <tr key={i}>
                        <td>
                          <input
                            aria-label={`设计样本 ${i + 1}`}
                            disabled={structural}
                            value={r.column}
                            onChange={(e) =>
                              editPreset({
                                design_rows: preset.design_rows.map((v, j) =>
                                  i === j
                                    ? { ...v, column: e.target.value }
                                    : v,
                                ),
                              })
                            }
                          />
                        </td>
                        <td>
                          <input
                            aria-label={`设计组别 ${i + 1}`}
                            disabled={structural}
                            value={r.group}
                            onChange={(e) =>
                              editPreset({
                                design_rows: preset.design_rows.map((v, j) =>
                                  i === j ? { ...v, group: e.target.value } : v,
                                ),
                              })
                            }
                          />
                        </td>
                        <td>
                          <button
                            aria-label={`移除设计 ${i + 1}`}
                            disabled={structural}
                            onClick={() =>
                              editPreset({
                                design_rows: preset.design_rows.filter(
                                  (_, j) => j !== i,
                                ),
                              })
                            }
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <Button
                  variant="secondary"
                  isDisabled={structural}
                  onPress={() =>
                    editPreset({
                      design_rows: [
                        ...(preset.design_rows || []),
                        { column: "", group: "" },
                      ],
                    })
                  }
                >
                  <Plus size={13} />
                  添加样本
                </Button>
              </>
            )}
            {module === "maxquant_import" && (
              <>
                <label className="batch-property">
                  <span>来源布局</span>
                  <select
                    aria-label="MaxQuant 来源布局"
                    disabled={structural}
                    value={preset.source_layout || "legacy"}
                    onChange={(e) =>
                      editPreset({ source_layout: e.target.value })
                    }
                  >
                    <option value="separate">蛋白组与乙酰化组分别指定</option>
                    <option value="legacy">
                      共享 MaxQuant 来源（兼容原批次）
                    </option>
                  </select>
                </label>
                <Parameters
                  params={catalog.preparation_parameters}
                  values={prep.source_options}
                  onChange={(k, v) =>
                    editPreset({
                      preparation_settings: {
                        ...prep,
                        source_options: { ...prep.source_options, [k]: v },
                      },
                    })
                  }
                  disabled={structural}
                  choose={choose}
                />
                {Object.entries(catalog.dataset_parameters).map(
                  ([dataset, params]) => (
                    <div key={dataset}>
                      <div className="batch-section-heading">
                        {dataset === "protein" ? "蛋白组过滤" : "乙酰化组过滤"}
                      </div>
                      <Parameters
                        params={params}
                        values={prep.dataset_options[dataset] || {}}
                        onChange={(k, v) =>
                          editPreset({
                            preparation_settings: {
                              ...prep,
                              dataset_options: {
                                ...prep.dataset_options,
                                [dataset]: {
                                  ...prep.dataset_options[dataset],
                                  [k]: v,
                                },
                              },
                            },
                          })
                        }
                        disabled={structural}
                        choose={choose}
                      />
                    </div>
                  ),
                )}
                <p className="batch-note">
                  每组的来源和样本分组在“批次数据”中设置。参考与过滤参数为本流程缺省值。
                </p>
                <details>
                  <summary>按数据集覆盖整理规则</summary>
                  {(["protein", "acetyl"] as const).map((dataset) => {
                    const own = preset.preparation_by_dataset?.[dataset];
                    const update = (next: Preparation) =>
                      editPreset({
                        preparation_by_dataset: {
                          ...preset.preparation_by_dataset,
                          [dataset]: next,
                        },
                      });
                    return (
                      <fieldset className="custom-section" key={dataset}>
                        <legend>
                          {dataset === "protein" ? "蛋白组" : "乙酰化组"}
                        </legend>
                        <label>
                          <input
                            type="checkbox"
                            checked={!!own}
                            disabled={structural}
                            onChange={(e) => {
                              const next = { ...preset.preparation_by_dataset };
                              if (e.target.checked)
                                next[dataset] = {
                                  ...clone(prep),
                                  datasets: [dataset],
                                };
                              else delete next[dataset];
                              editPreset({ preparation_by_dataset: next });
                            }}
                          />
                          为此数据集单独配置
                        </label>
                        {own && (
                          <>
                            <FileField
                              label={dataset + "覆盖来源目录"}
                              kind="folder"
                              value={own.source_dir || ""}
                              disabled={structural}
                              onChange={(v) =>
                                update({ ...own, source_dir: v })
                              }
                            />
                            <ParameterFields
                              params={catalog.preparation_parameters}
                              values={own.source_options || {}}
                              disabled={structural}
                              onChange={(k, v) =>
                                update({
                                  ...own,
                                  source_options: {
                                    ...own.source_options,
                                    [k]: v,
                                  },
                                })
                              }
                            />
                            <ParameterFields
                              params={catalog.dataset_parameters[dataset]}
                              values={own.dataset_options?.[dataset] || {}}
                              disabled={structural}
                              onChange={(k, v) =>
                                update({
                                  ...own,
                                  dataset_options: {
                                    ...own.dataset_options,
                                    [dataset]: {
                                      ...own.dataset_options?.[dataset],
                                      [k]: v,
                                    },
                                  },
                                })
                              }
                            />
                            {own.sample_mapping?.map((sample, index) => (
                              <label className="batch-property" key={index}>
                                <span>{sample.experiment}</span>
                                <select
                                  aria-label={
                                    dataset + "覆盖分组 " + sample.experiment
                                  }
                                  value={sample.group}
                                  disabled={structural}
                                  onChange={(e) =>
                                    update({
                                      ...own,
                                      sample_mapping: own.sample_mapping.map(
                                        (row, i) =>
                                          i === index
                                            ? { ...row, group: e.target.value }
                                            : row,
                                      ),
                                    })
                                  }
                                >
                                  <option value="case">实验组</option>
                                  <option value="control">对照组</option>
                                  <option value="exclude">排除</option>
                                </select>
                              </label>
                            ))}
                          </>
                        )}
                      </fieldset>
                    );
                  })}
                </details>
              </>
            )}
            {module === "david_enrichment" && (
              <>
                <Parameters
                  params={[
                    {
                      key: "analysis_mode",
                      label: "分析模式",
                      default: "preprocessed",
                      choices: ["preprocessed", "custom"],
                      kind: "text",
                    },
                    {
                      key: "dataset",
                      label: "数据集",
                      default: "protein",
                      choices: ["protein", "acetyl"],
                      kind: "text",
                    },
                    {
                      key: "species",
                      label: "物种",
                      default: "",
                      choices: ["", ...catalog.species],
                      kind: "text",
                    },
                    {
                      key: "id_type",
                      label: "提交编号",
                      default: "REFSEQ_PROTEIN",
                      choices: ["REFSEQ_PROTEIN", "ENTREZ_GENE_ID"],
                      kind: "text",
                    },
                    {
                      key: "direction",
                      label: "方向",
                      default: "up",
                      choices: ["up", "down", "both"],
                      kind: "text",
                    },
                    {
                      key: "background_mode",
                      label: "背景",
                      default: "david",
                      choices: ["david", "file", "source"],
                      kind: "text",
                    },
                    {
                      key: "connection_mode",
                      label: "连接方式",
                      default: "system",
                      choices: Object.keys(catalog.connection_modes),
                      kind: "text",
                    },
                    {
                      key: "ease_threshold",
                      label: "EASE 阈值",
                      default: "1.0",
                      choices: [],
                      kind: "number",
                    },
                    {
                      key: "min_count",
                      label: "最少基因数",
                      default: "2",
                      choices: [],
                      kind: "integer",
                    },
                    ...(david.analysis_mode === "preprocessed"
                      ? [
                          {
                            key: "foreground_file",
                            label: "额外前景文件",
                            default: "",
                            choices: [],
                            kind: "file",
                          },
                          {
                            key: "loc_policy",
                            label: "LOC 条目",
                            default: "keep",
                            choices: ["keep", "exclude"],
                            kind: "text",
                          },
                        ]
                      : []),
                  ]}
                  values={david}
                  onChange={(k, v) =>
                    editPreset({ david_settings: { ...david, [k]: v } })
                  }
                  disabled={structural}
                  choose={choose}
                />
                {david.analysis_mode === "preprocessed" &&
                  david.background_mode === "file" && (
                    <>
                      {backgroundImport.error && (
                        <p className="batch-error" role="alert">
                          {backgroundImport.error}
                        </p>
                      )}
                      <ListInput
                        label="背景"
                        spec={{
                          ...backgroundImport.data,
                          path: david.background_file,
                        }}
                        onChange={({ path = "", ...selection }) => {
                          const hasSelection =
                            !!selection.sheet ||
                            !!selection.header_row ||
                            selection.has_header !== undefined ||
                            selection.column !== undefined;
                          editPreset({
                            david_settings: {
                              ...david,
                              background_file: path,
                              background_import:
                                path === david.background_file && hasSelection
                                  ? JSON.stringify(selection)
                                  : "",
                            },
                          });
                        }}
                        disabled={structural}
                        fileOnly
                      />
                    </>
                  )}
                <label className="batch-property">
                  <span>DAVID 注册邮箱</span>
                  <div>
                    <input
                      aria-label="批处理 DAVID 邮箱"
                      value={email}
                      disabled={running || busy}
                      type="email"
                      onChange={(e) => setEmail(e.target.value)}
                    />
                    <button
                      disabled={running || busy}
                      onClick={() =>
                        void perform(async () => {
                          await request("email", { email });
                          notify("邮箱已保存到本机偏好。");
                        })
                      }
                    >
                      记住
                    </button>
                  </div>
                </label>
                <p className="batch-note">
                  启动包含 DAVID
                  的批次将提交本次输入。邮箱仅用于本次连接或本机偏好。
                </p>
                <p className="batch-note">
                  自定义基因集请在“批次数据 →
                  本组逐图输入与参数”中逐组导入文件或粘贴编号，配置前景和背景并预览实际列表。已有规则保留为缺省值。
                </p>
              </>
            )}
            {!!selected?.parameters.length && (
              <Parameters
                params={selected.parameters.filter(
                  (p) =>
                    ![
                      "matrix_import",
                      "samples",
                      "label_column",
                      "x_column",
                      "y_column",
                      "input_sheet",
                      "header_row",
                      "gene_column",
                      "id_column",
                      "fc_column",
                      "p_column",
                      "fc_scale",
                      "sheet_a",
                      "sheet_b",
                      "header_row_a",
                      "header_row_b",
                      "column_a",
                      "column_b",
                      "term_ids",
                    ].includes(p.key),
                )}
                values={graphValues}
                onChange={setGraph}
                disabled={locked}
                choose={choose}
              />
            )}
            {module === "site_count" && (
              <p className="batch-note">
                按现有位点统计模块运行；输入在批次表中指定。
              </p>
            )}
            {preset.migration_note && (
              <p className="batch-note">{preset.migration_note}</p>
            )}
          </div>
        </div>
      )}
      {tab === "data" && (
        <div className="batch-data">
          <div className="batch-toolbar">
            <Button
              variant="secondary"
              isDisabled={structural}
              onPress={() => addRow()}
            >
              <Plus size={13} />
              添加组
            </Button>
            <Button
              variant="secondary"
              isDisabled={structural || !currentInput.source}
              onPress={() =>
                addRow({
                  [currentInput.mode === "prepare"
                    ? preset.source_layout !== "separate"
                      ? "preparation_source"
                      : currentInput.dataset === "acetyl"
                        ? "acetyl_maxquant_dir"
                        : "protein_maxquant_dir"
                    : currentInput.mode === "preprocess"
                      ? currentInput.dataset === "acetyl"
                        ? "ace_file"
                        : "protein_file"
                      : currentInput.dataset === "acetyl"
                        ? "acetyl_dir"
                        : "preprocess_dir"]: currentInput.source,
                })
              }
            >
              从当前分析添加
            </Button>
            <Button
              variant="secondary"
              isDisabled={structural || !row}
              onPress={() => addRow({ ...row, label: row.label + " 副本" })}
            >
              <Copy size={13} />
              复制
            </Button>
            <Button
              variant="secondary"
              isDisabled={structural || !row}
              onPress={() => {
                setConfig({
                  ...config,
                  items: config.items.filter((_, i) => i !== rowIndex),
                });
                setRowIndex(Math.max(0, rowIndex - 1));
              }}
            >
              <Trash2 size={13} />
              移除
            </Button>
            <Button
              variant="secondary"
              isDisabled={structural || rowIndex === 0 || !row}
              aria-label="上移批次行"
              onPress={() => {
                const a = [...config.items];
                [a[rowIndex - 1], a[rowIndex]] = [a[rowIndex], a[rowIndex - 1]];
                setConfig({ ...config, items: a });
                setRowIndex(rowIndex - 1);
              }}
            >
              <ArrowUp size={13} />
            </Button>
            <Button
              variant="secondary"
              isDisabled={
                structural || rowIndex >= config.items.length - 1 || !row
              }
              aria-label="下移批次行"
              onPress={() => {
                const a = [...config.items];
                [a[rowIndex + 1], a[rowIndex]] = [a[rowIndex], a[rowIndex + 1]];
                setConfig({ ...config, items: a });
                setRowIndex(rowIndex + 1);
              }}
            >
              <ArrowDown size={13} />
            </Button>
            <span className="batch-toolbar-spacer" />
            <select
              aria-label="CSV 导入方式"
              disabled={structural}
              value={csvMode}
              onChange={(e) => setCsvMode(e.target.value)}
            >
              <option value="append">CSV 追加</option>
              <option value="replace">CSV 替换列表</option>
            </select>
            <Button
              variant="secondary"
              isDisabled={structural}
              onPress={() => fileCsv.current?.click()}
            >
              <Upload size={13} />
              导入 CSV
            </Button>
            <Button
              variant="secondary"
              isDisabled={busy}
              onPress={() =>
                void perform(async () => {
                  const v = await request<{ text: string; filename: string }>(
                    "export-csv",
                    { config },
                  );
                  download(v.text, v.filename);
                })
              }
            >
              <Download size={13} />
              导出 CSV
            </Button>
          </div>
          <input
            ref={fileCsv}
            type="file"
            accept=".csv,text/csv"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f)
                void perform(async () => {
                  const v = await request<{ items: Record<string, string>[] }>(
                    "import-csv",
                    { text: await f.text() },
                  );
                  setConfig({
                    ...config,
                    items:
                      csvMode === "append"
                        ? [...config.items, ...v.items]
                        : v.items,
                  });
                  setRowIndex(0);
                  notify(`已导入 ${v.items.length} 组数据。`);
                });
            }}
          />
          <div className="batch-input-table">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>比较名称</th>
                  {plan.required.map((k) => (
                    <th key={k}>{fieldLabel(k)}</th>
                  ))}
                  <th>输入检查</th>
                </tr>
              </thead>
              <tbody>
                {config.items.map((r, i) => (
                  <tr
                    key={i}
                    tabIndex={0}
                    aria-selected={rowIndex === i}
                    onClick={() => {
                      setRowIndex(i);
                      setMapping([]);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") setRowIndex(i);
                    }}
                  >
                    <td>{i + 1}</td>
                    <td>{r.label || "未命名"}</td>
                    {plan.required.map((k) => (
                      <td key={k} title={r[k]}>
                        {r[k] || "—"}
                      </td>
                    ))}
                    <td
                      className={
                        plan.rows[i]?.missing.length ? "batch-pending" : ""
                      }
                    >
                      {plan.rows[i]?.missing.length
                        ? "缺少 " +
                          plan.rows[i].missing.map(fieldLabel).join("、")
                        : "待运行校验"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!config.items.length && (
              <div className="batch-empty">
                添加数据组，或导入原有批次 CSV。
              </div>
            )}
          </div>
          {row && (
            <div className="batch-row-editor">
              <div className="batch-section-heading">
                第 {rowIndex + 1} 组 · {row.label || "未命名"}
                <label>
                  <input
                    type="checkbox"
                    checked={allFields}
                    onChange={(e) => setAllFields(e.target.checked)}
                  />{" "}
                  显示全部字段
                </label>
              </div>
              <div className="batch-row-fields">
                {visibleFields.map((f) => (
                  <label className="batch-property" key={f.key}>
                    <span>
                      {f.label}
                      {plan.required.includes(f.key) ? " *" : ""}
                    </span>
                    <div>
                      <input
                        aria-label={`批次${f.label}`}
                        disabled={structural}
                        value={row[f.key] || ""}
                        onChange={(e) => editRow({ [f.key]: e.target.value })}
                      />
                      {(f.kind === "file" || f.kind === "folder") && (
                        <button
                          aria-label={`浏览批次${f.label}`}
                          disabled={structural}
                          onClick={() =>
                            void choose(f.kind, (p) => editRow({ [f.key]: p }))
                          }
                        >
                          …
                        </button>
                      )}
                    </div>
                  </label>
                ))}
              </div>
              <BatchCustomInputs
                config={config}
                rowIndex={rowIndex}
                disabled={locked}
                inputsLocked={structural}
                onChange={setConfig}
              />
              {preset.stages.includes("maxquant_import") && (
                <details className="batch-mapping">
                  <summary>本组 MaxQuant 样本分组</summary>
                  <div className="batch-toolbar">
                    <select
                      aria-label="样本整理数据集"
                      value={mapDataset}
                      disabled={structural}
                      onChange={(e) => {
                        setMapDataset(e.target.value);
                        setMapping([]);
                      }}
                    >
                      <option value="protein">蛋白组</option>
                      <option value="acetyl">乙酰化组</option>
                    </select>
                    <input
                      aria-label="样本检测来源"
                      value={mapSource}
                      disabled={structural}
                      placeholder="MaxQuant 来源目录"
                      onChange={(e) => {
                        setMapSource(e.target.value);
                        setMapping([]);
                      }}
                    />
                    <Button
                      variant="secondary"
                      isDisabled={structural}
                      onPress={() => {
                        setMapSource(
                          row[
                            mapDataset === "protein"
                              ? "protein_maxquant_dir"
                              : "acetyl_maxquant_dir"
                          ] ||
                            row.preparation_source ||
                            "",
                        );
                        setMapping([]);
                      }}
                    >
                      使用本行来源
                    </Button>
                    <Button
                      variant="secondary"
                      isDisabled={structural}
                      onPress={() => void inspectSamples()}
                    >
                      检测样本
                    </Button>
                  </div>
                  <table className="batch-small-table">
                    <thead>
                      <tr>
                        <th>样本</th>
                        <th>组别</th>
                      </tr>
                    </thead>
                    <tbody>
                      {mapping.map((r, i) => (
                        <tr key={i}>
                          <td>{r.experiment}</td>
                          <td>
                            <select
                              disabled={structural}
                              aria-label={`批次样本 ${r.experiment}`}
                              value={r.group}
                              onChange={(e) =>
                                setMapping(
                                  mapping.map((v, j) =>
                                    i === j
                                      ? { ...v, group: e.target.value }
                                      : v,
                                  ),
                                )
                              }
                            >
                              <option value="case">实验组</option>
                              <option value="control">对照组</option>
                              <option value="exclude">排除</option>
                            </select>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <Button
                    variant="secondary"
                    isDisabled={structural || !mapping.length}
                    onPress={applyMapping}
                  >
                    应用到本行
                  </Button>
                  <p className="batch-note">
                    分组保存在本行整理覆盖配置中，原批次 CSV 格式继续兼容。
                  </p>
                </details>
              )}
            </div>
          )}
        </div>
      )}
      {tab === "run" && (
        <div className="batch-run">
          <div className="batch-toolbar">
            <label htmlFor="batch-history">批次历史</label>
            <select
              id="batch-history"
              value={historyId}
              disabled={running || busy}
              onChange={(e) => setHistoryId(e.target.value)}
            >
              <option value="">选择本项目批次…</option>
              {history.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.time.slice(0, 16).replace("T", " ")} · {h.title} ·{" "}
                  {statuses[h.status] || h.status}
                </option>
              ))}
            </select>
            <Button
              variant="secondary"
              isDisabled={running || busy || !selectedHistory}
              onPress={() => void perform(() => restore("copy", historyId))}
            >
              复制配置
            </Button>
            <Button
              variant="secondary"
              isDisabled={running || busy || !selectedHistory?.resumable}
              onPress={() => void perform(() => restore("resume", historyId))}
            >
              继续未完成步骤
            </Button>
            <Button
              variant="secondary"
              isDisabled={running || busy || !selectedHistory}
              onPress={() => void perform(() => restore("replot", historyId))}
            >
              修改参数补图
            </Button>
            <Button
              variant="secondary"
              aria-label="刷新批次历史"
              isDisabled={busy}
              onPress={() =>
                void perform(async () =>
                  setHistory(await request<BatchHistory[]>("history")),
                )
              }
            >
              <RefreshCw size={13} />
            </Button>
          </div>
          <div className="batch-section-heading">
            {job?.title || "当前批次"}
            <span>
              {job
                ? `${statuses[job.status] || job.status} · ${job.elapsed.toFixed(1)} s`
                : "尚未启动"}
            </span>
          </div>
          {job?.batch && (
            <>
              <div className="batch-run-summary">
                <span>{job.phase}</span>
                <span>
                  完成/跳过 {job.batch.completed_steps} /{" "}
                  {job.batch.total * job.batch.modules} 步
                </span>
              </div>
              <div className="batch-progress-table">
                <table>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>比较名称</th>
                      <th>状态</th>
                      <th>当前 / 最后模块</th>
                      <th>错误</th>
                    </tr>
                  </thead>
                  <tbody>
                    {job.batch.rows.map((r) => (
                      <tr key={r.index}>
                        <td>{r.index}</td>
                        <td>{r.label}</td>
                        <td>
                          <span className={"batch-status " + r.status}>
                            {statuses[r.status] || r.status}
                          </span>
                        </td>
                        <td>{stageLabel(r.stage)}</td>
                        <td className="batch-error-text">{r.error}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {job.error && (
                <p className="batch-error" role="alert">
                  {job.error}
                </p>
              )}
              <div className="batch-artifacts">
                {job.task_id && (
                  <>
                    <Button
                      variant="secondary"
                      isDisabled={running}
                      onPress={() => onResults(job.task_id!)}
                    >
                      结果图集
                    </Button>
                    <Button
                      variant="secondary"
                      isDisabled={running}
                      onPress={() =>
                        void perform(async () => {
                          await api("open", { task: job.task_id });
                        })
                      }
                    >
                      <FolderOpen size={13} />
                      结果文件夹
                    </Button>
                    <Button
                      variant="secondary"
                      isDisabled={running}
                      onPress={() =>
                        void perform(async () => {
                          await api("open", {
                            task: job.task_id,
                            kind: "overview",
                          });
                        })
                      }
                    >
                      网页总览
                    </Button>
                    {artifacts.map((f) => (
                      <Button
                        variant="secondary"
                        key={f.path}
                        isDisabled={running}
                        onPress={() =>
                          void perform(async () => {
                            await api("open", {
                              task: job.task_id,
                              path: f.path,
                            });
                          })
                        }
                      >
                        {f.label}
                      </Button>
                    ))}
                  </>
                )}
              </div>
              <div className="batch-section-heading">运行日志</div>
              <div className="batch-log" role="log">
                {progress.events.map((e, i) => (
                  <div key={i}>
                    <time>{e.time}</time>
                    {e.message}
                  </div>
                ))}
                {!progress.events.length && <span>等待运行</span>}
              </div>
            </>
          )}
          {!job && (
            <div className="batch-empty">
              配置流程与批次数据后启动；每组独立记录执行状态和错误。
            </div>
          )}
        </div>
      )}
      <footer className="batch-execution">
        <div>
          <span>{plan.preview || "请选择处理模块。"}</span>
          {plan.errors.map((e) => (
            <p className="batch-error-text" key={e}>
              {e}
            </p>
          ))}
        </div>
        <Button
          variant="secondary"
          isDisabled={!running || progress.job?.kind !== "batch"}
          onPress={() =>
            void perform(async () => {
              await api("cancel", {});
              notify("已请求取消，等待当前步骤安全退出。");
            })
          }
        >
          <Square size={13} />
          取消
        </Button>
        <Button
          isDisabled={
            running ||
            busy ||
            !config.items.length ||
            !preset.stages.length ||
            !!plan.errors.length
          }
          onPress={() =>
            void perform(async () => {
              await request("run", { config, email, workspace });
              setTab("run");
              setArtifacts([]);
              notify("批处理已启动。");
            })
          }
        >
          <Play size={13} />
          {config.resume_id
            ? "开始续跑"
            : config.replot_id
              ? "执行补图"
              : "启动批处理"}
        </Button>
      </footer>
    </section>
  );
}

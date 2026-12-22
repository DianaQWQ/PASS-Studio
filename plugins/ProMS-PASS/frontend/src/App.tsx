import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Button,
  Card,
  Input,
  Label,
  Spinner,
  Tabs,
  TextField,
} from "@heroui/react";
import {
  ArrowDownToLine,
  ArrowRight,
  BarChart3,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronRight,
  Command,
  Database,
  FileSpreadsheet,
  Files,
  FlaskConical,
  Folder,
  FolderOpen,
  Image as ImageIcon,
  Layers3,
  ListTodo,
  Maximize2,
  MoreHorizontal,
  Play,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api, imageUrl, initialPage } from "./api";
import { discardDraft, flushDrafts, scheduleDraft } from "./draftSaves";
import BatchWorkbench from "./BatchWorkbench";
import SeparatedWorkspace from "./SeparatedWorkspace";
import PerformancePanel from "./PerformancePanel";
import { PreviewTabs, WorkspacePanes } from "./WorkspacePanes";
import ModuleRail from "./ModuleRail";
import type { BatchJob } from "./batchTypes";
import PlotPreview from "./PlotPreview";
import RuntimePanel from "./RuntimePanel";
import InputPreview from "./InputPreview";
import PresetToolbar from "./PresetToolbar";
import ResultData from "./ResultData";
import { SampleQuality } from "./DataTable";
import type { WorkflowConfig, Preset, RuntimeReport } from "./workspace";

type Page =
  "overview" | "analysis" | "custom" | "batch" | "results" | "settings";
type Mode = "prepare" | "preprocess" | "graph";
type Param = {
  key: string;
  label: string;
  default: string;
  choices: string[];
  description?: string;
  kind: string;
};
type Chart = {
  key: string;
  label: string;
  description: string;
  parameters: Param[];
};
type Figure = {
  sources?: Record<string, string>;
  source_dir?: string;
  title: string;
  display_title?: string;
  files: Record<string, string>;
  description?: string;
};
type Task = {
  legacy?: boolean;
  custom_module?: string;
  workflow_module?: string;
  workflow_job_id?: string;
  has_config?: boolean;
  has_batch_config?: boolean;
  has_overview?: boolean;
  has_custom_config?: boolean;
  custom_scope?: string;
  id: string;
  title: string;
  project: string;
  dataset: string;
  status: string;
  created_at: string;
  folder: string;
  figures: Figure[];
  records: {
    metrics: Record<string, string>;
    files?: { path: string; label: string }[];
  }[];
  warnings: string[];
};
type Bootstrap = {
  workflow_drafts: {
    selected: string;
    modules: Record<string, WorkflowConfig>;
    results?: Record<string, Attempt>;
  };
  workflow_draft_error?: string;
  version: string;
  portable: boolean;
  settings: { project: string; results_root: string; rscript?: string };
  settings_recovery?: string;
  runtime: RuntimeReport;
  draft?: WorkflowConfig | null;
  draft_error?: string;
  presets: Preset[];
  analysis_defaults: Record<string, string>;
  charts: Record<string, Chart[]>;
  preparation: Param[];
  native: boolean;
};
type Job = BatchJob & {
  started: string;
};
type Progress = {
  job: Job | null;
  events: { message: string; time: string }[];
};
type Report = {
  errors: string[];
  warnings: string[];
  metrics: Record<string, unknown>;
};
type Attempt = { job_id: string; task_id: string; status: string };
const labels: Record<string, string> = {
  protein: "蛋白组",
  acetyl: "乙酰化组",
  joint: "联合分析",
  batch: "批处理",
  complete: "已完成",
  completed: "已完成",
  failed: "未完成",
  partial: "部分完成",
  cancelled: "已取消",
  incomplete: "未完成",
  missing: "文件缺失",
};
const modes: { key: Mode; name: string; description: string }[] = [
  {
    key: "prepare",
    name: "原始结果整理",
    description: "读取 MaxQuant 输出，确认样本分组。",
  },
  {
    key: "preprocess",
    name: "数据预处理",
    description: "检查输入，完成差异分析与丰度矫正。",
  },
  {
    key: "graph",
    name: "绘图与导出",
    description: "复用分析结果，生成论文图表。",
  },
];
function date(value: string) {
  return value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "—";
}
function Status({ value }: { value: string }) {
  return (
    <span className={"status status-" + value}>
      <span />
      {labels[value] || value}
    </span>
  );
}
function Field({
  label,
  value,
  onChange,
  hint,
  placeholder,
  fullWidth = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  hint?: string;
  placeholder?: string;
  fullWidth?: boolean;
}) {
  return (
    <TextField
      className={"field" + (fullWidth ? " full-width" : "")}
      value={value}
      onChange={onChange}
    >
      <Label>{label}</Label>
      <Input placeholder={placeholder} />
      {hint && <span className="field-hint">{hint}</span>}
    </TextField>
  );
}
function PathField({
  label,
  value,
  onChange,
  kind = "file",
  hint,
  notify,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  kind?: string;
  hint?: string;
  notify: (s: string) => void;
}) {
  return (
    <div className="path-field">
      <Label>{label}</Label>
      <div className="path-input">
        <Folder size={16} />
        <Input
          aria-label={label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="选择文件，或粘贴本地路径"
        />
        <Button
          variant="ghost"
          size="sm"
          aria-label={"选择" + label}
          onPress={async () => {
            try {
              const r = await api<{ path: string }>("choose", { kind });
              if (r.path) onChange(r.path);
            } catch (e) {
              notify((e as Error).message);
            }
          }}
        >
          <MoreHorizontal size={18} />
        </Button>
      </div>
      {hint && <p className="field-hint">{hint}</p>}
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState<Page>("overview");
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [progress, setProgress] = useState<Progress>({ job: null, events: [] });
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [busy, setBusy] = useState(false);
  const [singleExpected, setSingleExpected] = useState("");
  const [mode, setMode] = useState<Mode>("preprocess");
  const [dataset, setDataset] = useState("protein");
  const [source, setSource] = useState("");
  const [design, setDesign] = useState("");
  const [protein, setProtein] = useState("");
  const [analysis, setAnalysis] = useState<Record<string, string>>({});
  const [chosen, setChosen] = useState<string[]>(["pca"]);
  const [graphSettings, setGraphSettings] = useState<
    Record<string, Record<string, string>>
  >({});
  const [editingChart, setEditingChart] = useState("pca");
  const [report, setReport] = useState<Report | null>(null);
  const [mapping, setMapping] = useState<
    { experiment: string; group: string }[]
  >([]);
  const [inspectNote, setInspectNote] = useState("");
  const [sourceOptions, setSourceOptions] = useState<Record<string, string>>(
    {},
  );
  const [designRows, setDesignRows] = useState<WorkflowConfig["design_rows"]>(
    [],
  );
  const [designDirty, setDesignDirty] = useState(false);
  const [draftReady, setDraftReady] = useState(false);
  const [draftStatus, setDraftStatus] = useState("");
  const [selectedTask, setSelectedTask] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<Task | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [resultsRevision, setResultsRevision] = useState(0);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const [batchRestoreTask, setBatchRestoreTask] = useState("");
  const [plotTransfer, setPlotTransfer] = useState<{
    task: string;
    graph: string;
  }>();
  const [activeAnalysis, setActiveAnalysis] = useState("protein");
  const workflowModules = useRef<Record<string, WorkflowConfig>>({});
  const workflowResults = useRef<Record<string, Attempt>>({});
  const [resultRevision, setResultRevision] = useState(0);
  const [customRestoreTask, setCustomRestoreTask] = useState("");
  const [plotRestoreRevision, setPlotRestoreRevision] = useState(0);
  const [omicsRestoreTask, setOmicsRestoreTask] = useState("");
  const [omicsFiles, setOmicsFiles] = useState(false);
  const omicsRestored = useCallback(() => setOmicsRestoreTask(""), []);
  const customRestored = useCallback(() => setCustomRestoreTask(""), []);
  const batchRestored = useCallback(() => setBatchRestoreTask(""), []);
  const [selectedFigure, setSelectedFigure] = useState(0);
  const [query, setQuery] = useState("");
  const [commandQuery, setCommandQuery] = useState("");
  const [resultFilter, setResultFilter] = useState("all");
  const [zoom, setZoom] = useState(1);
  const [projectDraft, setProjectDraft] = useState("");
  const [rootDraft, setRootDraft] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const searchDialog = useRef<HTMLDialogElement>(null);
  const previousStatus = useRef("");
  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const running = progress.job?.status === "running";
  const job = progress.job;
  const stepCount = job?.batch ? job.batch.total * job.batch.modules : 0;
  const taskPercent = job?.status === "complete" ? 100
    : stepCount > 0 && job?.batch && (!running || stepCount > 1)
      ? Math.min(99, Math.floor(100 * job.batch.completed_steps / stepCount))
      : running ? undefined : 0;
  const notify = useCallback((message: string) => {
    setToast(message);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(""), 5500);
  }, []);
  const refresh = useCallback(async () => {
    try {
      setTasks(await api<Task[]>("tasks"));
    } catch (e) {
      notify((e as Error).message);
    }
  }, [notify]);
  useEffect(() => {
    if (!deleteTarget) return;
    const dialog = deleteDialog.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, [deleteTarget]);
  const recycleResult = async () => {
    if (!deleteTarget || deleting || running) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await api("results/recycle", { task: deleteTarget.id, folder: deleteTarget.folder });
      setTasks((previous) => previous.filter((task) => task.id !== deleteTarget.id));
      setProgress((previous) => previous.job?.task_id === deleteTarget.id
        ? { job: null, events: [] } : previous);
      setSelectedTask("");
      setSelectedFigure(0);
      setDeleteTarget(null);
      setResultsRevision((revision) => revision + 1);
      await refresh();
      notify("结果已移入回收站。");
    } catch (error) {
      setDeleteError((error as Error).message);
    } finally {
      setDeleting(false);
    }
  };
  const applyConfig = useCallback(
    (config: WorkflowConfig, defaults: Record<string, string>) => {
      setMode(config.mode);
      setActiveAnalysis(
        config.mode === "prepare" ? "maxquant" : config.dataset,
      );
      setOmicsFiles(false);
      setDataset(config.dataset);
      setSource(config.source || "");
      setDesign(config.design || "");
      setProtein(config.protein || "");
      setAnalysis({ ...defaults, ...config.analysis });
      setChosen(config.charts || ["pca"]);
      setGraphSettings(config.graph_settings || {});
      setMapping(config.sample_mapping || []);
      setSourceOptions(config.source_options || {});
      setDesignRows(config.design_rows || []);
      setDesignDirty(config.design_dirty || false);
      setEditingChart(config.editing_chart || config.charts?.[0] || "pca");
      setReport(null);
      setInspectNote("");
      setPage("analysis");
    },
    [],
  );
  const load = useCallback(async () => {
    setDraftReady(false);
    try {
      const b = await api<Bootstrap>("bootstrap");
      setBoot(b);
      workflowModules.current = b.workflow_drafts?.modules || {};
      workflowResults.current = b.workflow_drafts?.results || {};
      setAnalysis(b.analysis_defaults);
      setProjectDraft(b.settings.project);
      setRootDraft(b.settings.results_root);
      if (b.draft) {
        applyConfig(b.draft, b.analysis_defaults);
        setDraftStatus("已恢复上次配置");
      } else {
        applyConfig(
          {
            mode: "preprocess",
            dataset: "protein",
            source: "",
            design: "",
            protein: "",
            analysis: b.analysis_defaults,
            charts: ["pca"],
            graph_settings: {},
            sample_mapping: [],
            source_options: {},
            design_rows: [],
            design_dirty: false,
          },
          b.analysis_defaults,
        );
        setPage("overview");
        setDraftStatus("");
      }
      const savedPage = sessionStorage.getItem(
        "proms-page:" + b.settings.project + "|" + b.settings.results_root,
      );
      setOmicsFiles(
        sessionStorage.getItem(
          "proms-omics-view:" +
            b.settings.project +
            "|" +
            b.settings.results_root,
        ) === "files",
      );
      if (
        savedPage &&
        [
          "overview",
          "analysis",
          "custom",
          "batch",
          "results",
          "settings",
        ].includes(savedPage)
      )
        setPage(savedPage as Page);
      if (initialPage === "batch") setPage("batch");
      const selected = b.workflow_drafts?.selected || "protein";
      if (workflowModules.current[selected])
        applyConfig(workflowModules.current[selected], b.analysis_defaults);
      else if (["maxquant", "protein", "acetyl"].includes(selected))
        applyConfig(
          {
            mode: selected === "maxquant" ? "prepare" : "preprocess",
            dataset: selected === "acetyl" ? "acetyl" : "protein",
            source: "",
            design: "",
            protein: "",
            analysis: b.analysis_defaults,
            charts: ["pca"],
            graph_settings: {},
            sample_mapping: [],
            source_options: {},
            design_rows: [],
            design_dirty: false,
          },
          b.analysis_defaults,
        );
      setActiveAnalysis(selected);
      setOmicsFiles(["david_enrichment", "site_count"].includes(selected));
      if (savedPage) setPage(savedPage as Page);
      if (b.draft_error) notify(b.draft_error);
      if (b.settings_recovery) {
        setPage("settings");
        notify(b.settings_recovery);
      }
      setError("");
      setDraftReady(true);
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  }, [refresh, applyConfig, notify]);
  const workflow = useMemo<WorkflowConfig>(
    () => ({
      mode,
      dataset,
      source,
      design,
      protein,
      analysis,
      charts: chosen,
      graph_settings: graphSettings,
      editing_chart: editingChart,
      sample_mapping: mapping,
      source_options: sourceOptions,
      design_rows: designRows,
      design_dirty: designDirty,
    }),
    [
      mode,
      dataset,
      source,
      design,
      protein,
      analysis,
      chosen,
      graphSettings,
      editingChart,
      mapping,
      sourceOptions,
      designRows,
      designDirty,
    ],
  );
  useLayoutEffect(() => {
    if (
      !boot ||
      !draftReady ||
      boot.draft_error ||
      boot.settings_recovery ||
      (!boot.draft && !source && page !== "analysis")
    )
      return;
    setDraftStatus("保存中…");
    scheduleDraft("workspace", {
      write: () => api("draft", { workspace: boot.settings, config: workflow }),
      saved: () => setDraftStatus("配置已保存"),
      failed: (e) => {
        setDraftStatus("配置未保存");
        notify(e.message);
      },
    }, 450);
  }, [workflow, boot, draftReady, notify, source, page]);
  useEffect(() => {
    void load();
    return () => clearTimeout(toastTimer.current);
  }, [load]);
  useEffect(() => {
    if (!boot) return;
    let alive = true;
    const poll = async () => {
      try {
        const p = await api<Progress>("progress");
        if (!alive) return;
        setProgress(p);
        if (p.job && p.job.id + ":" + p.job.status !== previousStatus.current) {
          if (p.job.status !== "running") {
            void refresh();
            if (p.job.error) notify(p.job.error);
          }
          previousStatus.current = p.job.id + ":" + p.job.status;
        }
      } catch {
        /* A later poll can reconnect without interrupting the form. */
      }
    };
    void poll();
    const id = setInterval(poll, 1000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [boot, refresh, notify]);
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      }
      if (e.key === "Escape") setSearchOpen(false);
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);
  useEffect(() => {
    if (searchOpen) {
      setCommandQuery("");
      searchDialog.current?.showModal();
    } else searchDialog.current?.close();
  }, [searchOpen]);
  useEffect(() => {
    setZoom(1);
  }, [selectedTask, selectedFigure, resultFilter, query]);
  useEffect(() => {
    setReport(null);
  }, [source, design, protein, dataset, mode, analysis, chosen, graphSettings]);
  useEffect(() => {
    if (boot)
      sessionStorage.setItem(
        "proms-page:" +
          boot.settings.project +
          "|" +
          boot.settings.results_root,
        page,
      );
  }, [page, boot]);
  useEffect(() => {
    if (boot && draftReady)
      sessionStorage.setItem(
        "proms-omics-view:" +
          boot.settings.project +
          "|" +
          boot.settings.results_root,
        omicsFiles ? "files" : "workflow",
      );
  }, [omicsFiles, boot, draftReady]);
  const navigate = (target: Page) => {
    setPage(target);
    setQuery("");
  };
  const startAnalysis = (nextMode: Mode) => {
    if (nextMode === "graph") {
      navigate("custom");
      return;
    }
    selectAnalysis(
      nextMode === "prepare"
        ? "maxquant"
        : dataset === "acetyl"
          ? "acetyl"
          : "protein",
    );
    navigate("analysis");
  };
  useEffect(() => {
    const j = progress.job;
    if (
      j?.kind !== "single" ||
      !j.workflow_module ||
      j.project !== boot?.settings.project ||
      j.results_root !== boot?.settings.results_root
    )
      return;
    const value = { job_id: j.id, task_id: j.task_id || "", status: j.status };
    if (
      JSON.stringify(workflowResults.current[j.workflow_module]) !==
      JSON.stringify(value)
    ) {
      workflowResults.current[j.workflow_module] = value;
      setResultRevision((n) => n + 1);
    }
  }, [progress.job?.id, progress.job?.status, progress.job?.task_id, boot]);
  useEffect(() => {
    let changed = false;
    for (const [module, attempt] of Object.entries(workflowResults.current)) {
      const task = tasks.find((t) => t.workflow_job_id === attempt.job_id);
      if (
        task &&
        task.status !== "running" &&
        (attempt.status !== task.status || attempt.task_id !== task.id)
      ) {
        workflowResults.current[module] = {
          job_id: attempt.job_id,
          task_id: task.id,
          status: task.status,
        };
        changed = true;
      }
    }
    if (changed) setResultRevision((n) => n + 1);
  }, [tasks]);
  const selectAnalysis = (key: string) => {
    if (!boot) return;
    setSingleExpected("");
    if (!omicsFiles && mode !== "graph")
      workflowModules.current[activeAnalysis] = workflow;
    if (!["david_enrichment", "site_count"].includes(key)) {
      const next = workflowModules.current[key] || {
        ...workflow,
        mode: key === "maxquant" ? "prepare" : "preprocess",
        dataset: key === "acetyl" ? "acetyl" : "protein",
        source: "",
        design: "",
        protein: "",
        sample_mapping: [],
        source_options: {},
        design_rows: [],
        design_dirty: false,
      };
      applyConfig(next as WorkflowConfig, boot.analysis_defaults);
    }
    setActiveAnalysis(key);
    setOmicsFiles(["david_enrichment", "site_count"].includes(key));
  };
  useLayoutEffect(() => {
    if (!boot || !draftReady || boot.workflow_draft_error || boot.settings_recovery) return;
    if (!omicsFiles && mode !== "graph")
      workflowModules.current[activeAnalysis] = workflow;
    const config = {
      selected: activeAnalysis,
      modules: { ...workflowModules.current },
      results: { ...workflowResults.current },
    };
    scheduleDraft("workflow", {
      write: () => api("workflow-draft", { workspace: boot.settings, config }),
      saved: () => {},
      failed: (e) => notify(e.message),
    });
  }, [
    workflow,
    activeAnalysis,
    boot,
    draftReady,
    omicsFiles,
    notify,
    resultRevision,
  ]);
  const openTask = (task: Task) => {
    setResultFilter("all");
    setSelectedTask(task.id);
    setSelectedFigure(0);
    navigate("results");
  };
  const action = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const payload = () => workflow;
  const restoreWorkflow = async (config: WorkflowConfig) => {
    if (!boot) return;
    if (config.mode === "graph") {
      await flushDrafts();
      await api("custom/separated-restore-workflow", {
        page: "plot",
        workspace: boot.settings,
        config,
      });
      setPlotRestoreRevision((n) => n + 1);
      navigate("custom");
    } else applyConfig(config, boot.analysis_defaults);
  };
  const handoffPreparation = (id: string) => {
    if (!boot) return;
    const task = tasks.find((t) => t.id === id);
    if (!task) return;
    const dataset = task.dataset === "acetyl" ? "acetyl" : "protein";
    const files = task.records.flatMap((r) => r.files || []);
    const input = files.find((f) =>
      new RegExp(
        dataset === "acetyl" ? "ace\\.xlsx$" : "pro\\.xlsx$",
        "i",
      ).test(f.path),
    );
    if (!input) {
      notify("未登记可直接预处理的标准输入，请在结果库核对文件。");
      return;
    }
    const design = files.find((f) => /sample[-_]design\.csv$/i.test(f.path));
    selectAnalysis(dataset);
    applyConfig(
      {
        ...workflow,
        ...workflowModules.current[dataset],
        mode: "preprocess",
        dataset,
        source: input.path,
        design: dataset === "protein" ? design?.path || "" : "",
        protein: "",
        design_rows: [],
        design_dirty: false,
      },
      boot.analysis_defaults,
    );
  };
  const check = () =>
    action(async () => {
      if (mode === "prepare") {
        const info = await api<{
          sample_mapping: typeof mapping;
          samples: string[];
          datasets: Record<string, { available: boolean }>;
          suggested_options: Record<string, string>;
        }>("inspect", { source });
        setMapping(info.sample_mapping);
        setSourceOptions((prev) => ({
          ...info.suggested_options,
          ...Object.fromEntries(
            Object.entries(prev).filter(([, v]) => v !== ""),
          ),
        }));
        setInspectNote(
          `已识别 ${info.samples.length} 个样本，请确认各样本的分组。`,
        );
      } else {
        const r = await api<Report>("check", payload());
        setReport(r);
        notify(r.errors.length ? "请修正检查中发现的问题。" : "输入检查通过。");
      }
    });
  const run = () =>
    action(async () => {
      setSingleExpected("starting");
      const module = activeAnalysis;
      workflowResults.current[module] = {
        job_id: "starting",
        task_id: "",
        status: "running",
      };
      setResultRevision((n) => n + 1);
      try {
        const j = await api<Job>("run", payload());
        setSingleExpected(j.id);
        workflowResults.current[module] = {
          job_id: j.id,
          task_id: "",
          status: "running",
        };
      } catch (e) {
        setSingleExpected("failed");
        workflowResults.current[module] = {
          job_id: "failed",
          task_id: "",
          status: "failed",
        };
        setResultRevision((n) => n + 1);
        throw e;
      }
      const p = await api<Progress>("progress");
      setProgress(p);
    });
  const filteredTasks = tasks.filter(
    (t) =>
      (resultFilter === "all" || t.dataset === resultFilter) &&
      `${t.title} ${t.created_at} ${t.dataset}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const singleCurrent =
    progress.job?.kind === "single" &&
    progress.job.workflow_module === activeAnalysis;
  const attempt = workflowResults.current[activeAnalysis];
  const latestSingle = tasks
    .filter((t) => t.workflow_module === activeAnalysis)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const singleResult = attempt
    ? attempt.status === "complete"
      ? attempt.task_id
      : ""
    : singleExpected === "starting" || singleExpected === "failed"
      ? ""
      : singleCurrent
        ? progress.job!.status === "complete"
          ? progress.job!.task_id || ""
          : ""
        : latestSingle?.status === "complete"
          ? latestSingle.id
          : "";
  const currentTask =
    filteredTasks.find((t) => t.id === selectedTask) || filteredTasks[0];
  const actualFigureIndex = currentTask?.figures[selectedFigure]
    ? selectedFigure
    : 0;
  const currentFigure = currentTask?.figures[actualFigureIndex];
  const currentPng = currentFigure?.files?.[".png"];
  const selectedChart = boot?.charts[dataset]?.find(
    (c) => c.key === editingChart,
  );
  const chartSetting = (key: string, value: string) =>
    setGraphSettings((prev) => ({
      ...prev,
      [editingChart]: { ...prev[editingChart], [key]: value },
    }));
  if (!boot)
    return (
      <div className="boot-screen">
        <div className="brand-symbol">
          <Layers3 />
        </div>
        {error ? (
          <>
            <h2>暂时无法打开工作区</h2>
            <p>{error}</p>
            <Button onPress={() => void load()}>重新连接</Button>
          </>
        ) : (
          <>
            <Spinner />
            <p>正在打开工作区</p>
          </>
        )}
      </div>
    );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <strong>ProMS PASS</strong>
        </div>
        <Button
          className="project-switch"
          variant="ghost"
          aria-label="当前项目设置"
          onPress={() => navigate("settings")}
        >
          <FolderOpen size={15} />
          <span className="project-switch-copy">
            <strong>{boot.settings.project}</strong>
          </span>
          <Settings2 size={13} />
        </Button>

        <nav aria-label="主导航">
          {(
            [
              { key: "overview", name: "工作台", icon: Files },
              { key: "analysis", name: "数据分析", icon: FlaskConical },
              { key: "custom", name: "绘图", icon: BarChart3 },
              { key: "batch", name: "批处理", icon: ListTodo },
              { key: "results", name: "结果库", icon: ImageIcon },
            ] as const
          ).map((item) => (
            <Button
              key={item.key}
              aria-label={item.name}
              variant="ghost"
              className={"nav-button " + (page === item.key ? "selected" : "")}
              onPress={() => navigate(item.key)}
            >
              <item.icon size={15} />
              <span>{item.name}</span>
              {item.key === "results" && tasks.length > 0 && (
                <span className="nav-count">{tasks.length}</span>
              )}
            </Button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <Button
            variant="ghost"
            className={"nav-button " + (page === "settings" ? "selected" : "")}
            onPress={() => navigate("settings")}
          >
            <Settings2 size={15} />
            <span>设置</span>
          </Button>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <span>{boot.settings.project}</span>
            <ChevronRight size={12} />
            <h1>
              {
                {
                  overview: "工作台",
                  analysis: "数据分析",
                  custom: "绘图",
                  batch: "批处理",
                  results: "结果库",
                  settings: "设置",
                }[page]
              }
            </h1>
          </div>
          <div className="topbar-actions">
            <Button
              variant="ghost"
              className="search-button"
              onPress={() => setSearchOpen(true)}
            >
              <Search size={15} />
              <span>搜索任务</span>
              <kbd>Ctrl K</kbd>
            </Button>
          </div>
        </header>
        <main className={"page page-" + page}>
          <div hidden={page !== "batch"} className="batch-page-holder">
            <BatchWorkbench
              resultsRevision={resultsRevision}
              key={boot.settings.project + "|" + boot.settings.results_root}
              suspendDraft={Boolean(boot.settings_recovery)}
              workspace={boot.settings}
              running={running}
              progress={progress}
              currentInput={workflow}
              notify={notify}
              restoreTask={batchRestoreTask}
              onRestored={batchRestored}
              onResults={(task) => {
                setSelectedTask(task);
                setSelectedFigure(0);
                navigate("results");
              }}
            />
          </div>
          <div hidden={page !== "custom"} className="custom-page-holder">
            <SeparatedWorkspace
              resultsRevision={resultsRevision}
              restoreTask={customRestoreTask}
              suspendDraft={Boolean(boot.settings_recovery)}
              onRestored={customRestored}
              page="plot"
              key={
                "plot|" +
                boot.settings.project +
                boot.settings.results_root +
                plotRestoreRevision
              }
              workspace={boot.settings}
              running={running}
              progress={progress}
              transfer={plotTransfer}
              onTransferConsumed={() => setPlotTransfer(undefined)}
              onTransfer={() => {}}
              onBatch={() => navigate("batch")}
              onResults={(task) => {
                setSelectedTask(task);
                navigate("results");
              }}
            />
          </div>
          {page === "analysis" && (
            <ModuleRail
              items={[
                ["maxquant", "MaxQuant 数据整理"],
                ["protein", "蛋白组预处理"],
                ["acetyl", "乙酰化组预处理"],
                ["site_count", "位点数量统计"],
                ["david_enrichment", "DAVID 富集分析"],
              ].map(([key, label]) => ({ key, label }))}
              value={activeAnalysis}
              onChange={selectAnalysis}
              className="analysis-module-nav"
              label="分析模块"
            />
          )}
          {boot.workflow_draft_error && page === "analysis" && (
            <div role="alert" className="workflow-draft-error">
              {boot.workflow_draft_error}
              <button
                onClick={() =>
                  void action(async () => {
                      await discardDraft("workflow");
                    await api("workflow-draft", {
                      workspace: boot.settings,
                      config: {
                        selected: activeAnalysis,
                        modules: workflowModules.current,
                        results: workflowResults.current,
                      },
                      reset: true,
                    });
                    setBoot({ ...boot, workflow_draft_error: "" });
                  })
                }
              >
                备份旧分析模块草稿并保存当前配置
              </button>
            </div>
          )}
          <div
            hidden={page !== "analysis" || !omicsFiles}
            className="omics-files-holder"
          >
            <SeparatedWorkspace
              resultsRevision={resultsRevision}
              key={JSON.stringify(["analysis", boot.settings.project, boot.settings.results_root])}
              suspendDraft={Boolean(boot.settings_recovery)}
              restoreTask={omicsRestoreTask}
              onRestored={omicsRestored}
              page="analysis"
              activeModule={omicsFiles ? activeAnalysis : undefined}
              workspace={boot.settings}
              running={running}
              progress={progress}
              onTransfer={(task, graph) => {
                setPlotTransfer({ task, graph });
                navigate("custom");
              }}
              onBatch={() => navigate("batch")}
              onResults={(task) => {
                setSelectedTask(task);
                navigate("results");
              }}
            />
          </div>
          {page === "overview" && (
            <>
              <section className="overview-workflow">
                <div className="workflow-cards">
                  {modes.map((item, index) => {
                    const Icon = [Database, FlaskConical, BarChart3][index];
                    return (
                      <button
                        className="workflow-card"
                        key={item.key}
                        onClick={() => startAnalysis(item.key)}
                      >
                        <Icon size={15} />
                        <span className="workflow-name">{item.name}</span>
                      </button>
                    );
                  })}
                </div>
              </section>
              <section className="recent-section">
                <div className="section-heading">
                  <h2>
                    最近任务
                    <span className="small-count">{tasks.length}</span>
                  </h2>
                  <Button
                    variant="ghost"
                    size="sm"
                    onPress={() => navigate("results")}
                  >
                    查看全部
                    <ArrowRight size={14} />
                  </Button>
                </div>
                <div className="task-table">
                  <table aria-label="最近任务">
                    <thead>
                      <tr>
                        <th>任务名称</th>
                        <th>数据集</th>
                        <th>图形</th>
                        <th>状态</th>
                        <th>创建时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tasks.slice(0, 12).map((t) => (
                        <tr className="task-row" key={t.id}>
                          <td>
                            <button
                              className="task-open"
                              onClick={() => openTask(t)}
                            >
                              {t.title}
                            </button>
                          </td>
                          <td>{labels[t.dataset] || t.dataset}</td>
                          <td>{t.figures.length}</td>
                          <td>
                            <Status value={t.status} />
                          </td>
                          <td>{date(t.created_at)}</td>
                        </tr>
                      ))}
                      {!tasks.length && (
                        <tr>
                          <td colSpan={5} className="empty-recent">
                            暂无任务
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}

          {page === "analysis" && !omicsFiles && (
            <div className={"analysis-flow mode-" + mode}>
              {boot.draft_error && (
                <div className="batch-error" role="alert">
                  {boot.draft_error} 自动保存已停止。
                  <button
                    disabled={running || busy}
                    onClick={() =>
                      void action(async () => {
                          await discardDraft("workspace");
                        await api("draft", {
                          workspace: boot.settings,
                          config: workflow,
                          reset: true,
                        });
                        setBoot({ ...boot, draft_error: "" });
                        notify("原草稿已完整备份。");
                      })
                    }
                  >
                    备份旧组学草稿并新建
                  </button>
                </div>
              )}
              <PresetToolbar
                presets={boot.presets}
                config={workflow}
                running={running || busy}
                draftStatus={draftStatus}
                notify={notify}
                onPresets={(presets) =>
                  setBoot((prev) => (prev ? { ...prev, presets } : prev))
                }
                onApply={(config) =>
                  void action(() =>
                    restoreWorkflow({
                      ...config,
                      source:
                        config.mode === mode && config.dataset === dataset
                          ? source
                          : "",
                      protein: config.dataset === dataset ? protein : "",
                      design_dirty: !!config.design_rows.length,
                    }),
                  )
                }
              />
              {mode === "graph" &&
                (/\.(xlsx|csv|tsv|txt)$/i.test(source) ||
                  chosen.some(
                    (key) => graphSettings[key]?.matrix_source === "自定义文件",
                  )) && (
                  <div role="alert" className="batch-error">
                    此草稿含独立文件输入，原值已保留。请在绘图页核对字段后执行。
                    <button
                      disabled={running || busy}
                      onClick={() =>
                        void action(async () => {
                          const saved = await api<{
                            draft: {
                              schema_version: number;
                              module: string;
                              modules: Record<
                                string,
                                {
                                  inputs: Record<string, string>;
                                  settings: Record<string, string>;
                                }
                              >;
                            };
                          }>("custom/catalog", {});
                          const modules = { ...saved.draft.modules };
                          let active = "";
                          for (const chart of chosen) {
                            if (
                              !/\.(xlsx|csv|tsv|txt)$/i.test(source) &&
                              graphSettings[chart]?.matrix_source !==
                                "自定义文件"
                            )
                              continue;
                            const key =
                              chart === "volcano"
                                ? dataset === "protein"
                                  ? "volcano"
                                  : "acetyl_volcano"
                                : dataset + "_" + chart;
                            const settings = { ...graphSettings[chart] };
                            const inputs =
                              chart === "volcano"
                                ? {
                                    [dataset === "protein"
                                      ? "preprocess_dir"
                                      : "acetyl_dir"]: source,
                                  }
                                : { [dataset + "_matrix_file"]: source };
                            if (chart !== "volcano")
                              settings.matrix_source = "自定义文件";
                            modules[key] = { inputs, settings };
                            active = active || key;
                          }
                          await api("custom/draft", {
                            workspace: boot.settings,
                            config: {
                              schema_version: 1,
                              module: active || "protein_pca",
                              modules,
                            },
                          });
                          setCustomRestoreTask("draft");
                          navigate("custom");
                        })
                      }
                    >
                      在绘图页恢复这些设置
                    </button>
                  </div>
                )}
              <WorkspacePanes
                storageKey="analysis-workflow"
                config={
                  <div className="analysis-form">
                    <Card className="form-panel">
                      <Card.Header>
                        <div className="panel-heading">
                          <div>
                            <Card.Title>输入数据</Card.Title>
                          </div>
                        </div>
                      </Card.Header>
                      <Card.Content>
                        <Tabs
                          className="dataset-tabs"
                          selectedKey={dataset}
                          onSelectionChange={(key) => {
                            setDataset(String(key));
                            setMapping([]);
                            setSource("");
                            setDesignRows([]);
                            setDesignDirty(false);
                          }}
                        >
                          <Tabs.List aria-label="数据类型">
                            <Tabs.Tab id="protein">
                              蛋白组
                              <Tabs.Indicator />
                            </Tabs.Tab>
                            <Tabs.Tab id="acetyl">
                              乙酰化组
                              <Tabs.Indicator />
                            </Tabs.Tab>
                          </Tabs.List>
                        </Tabs>
                        <fieldset disabled={running}>
                          <PathField
                            label={
                              mode === "prepare"
                                ? "MaxQuant 输出目录"
                                : mode === "graph"
                                  ? "已有预处理结果目录"
                                  : dataset === "protein"
                                    ? "蛋白组 Excel"
                                    : "乙酰化位点 Excel"
                            }
                            value={source}
                            onChange={(v) => {
                              setSource(v);
                              setMapping([]);
                              setSourceOptions({});
                              setInspectNote("");
                              setDesignRows([]);
                              setDesignDirty(false);
                            }}
                            kind={
                              mode === "prepare" || mode === "graph"
                                ? "folder"
                                : "file"
                            }
                            notify={notify}
                          />
                          {mode === "preprocess" && dataset === "protein" && (
                            <PathField
                              label="样本设计 CSV"
                              value={design}
                              onChange={(value) => {
                                setDesign(value);
                                setDesignRows([]);
                                setDesignDirty(false);
                              }}
                              notify={notify}
                              hint="使用 column、group 两列定义样本和分组。"
                            />
                          )}
                          {mode === "preprocess" && dataset === "acetyl" && (
                            <PathField
                              label="对应蛋白组中心化结果"
                              value={protein}
                              onChange={setProtein}
                              notify={notify}
                              hint="选择 pro_centered.xlsx，样本身份需与乙酰化输入一致。"
                            />
                          )}
                        </fieldset>
                        {mode === "prepare" && (
                          <>
                            <p className="form-note">
                              支持选择工程根目录、combined 或 txt 目录。
                            </p>
                            <details className="source-settings">
                              <summary>参考文件与整理规则</summary>
                              {boot.preparation.map((p) =>
                                p.kind === "file" ? (
                                  <PathField
                                    key={p.key}
                                    label={p.label}
                                    hint={p.description}
                                    value={sourceOptions[p.key] ?? p.default}
                                    onChange={(v) =>
                                      setSourceOptions((prev) => ({
                                        ...prev,
                                        [p.key]: v,
                                      }))
                                    }
                                    notify={notify}
                                  />
                                ) : (
                                  <div className="field" key={p.key}>
                                    <Label>{p.label}</Label>
                                    <select
                                      value={sourceOptions[p.key] ?? p.default}
                                      onChange={(e) =>
                                        setSourceOptions((prev) => ({
                                          ...prev,
                                          [p.key]: e.target.value,
                                        }))
                                      }
                                    >
                                      {p.choices.map((c) => (
                                        <option key={c} value={c}>
                                          {c === "true"
                                            ? "是"
                                            : c === "false"
                                              ? "否"
                                              : c}
                                        </option>
                                      ))}
                                    </select>
                                  </div>
                                ),
                              )}
                            </details>
                            {inspectNote && (
                              <p className="success-note">
                                <CheckCircle2 size={14} />
                                {inspectNote}
                              </p>
                            )}
                            {mapping.length > 0 && (
                              <div className="sample-table">
                                <div>
                                  <span>样本名称</span>
                                  <span>分组</span>
                                </div>
                                {mapping.map((m, i) => (
                                  <div key={m.experiment}>
                                    <span title={m.experiment}>
                                      {m.experiment}
                                    </span>
                                    <select
                                      aria-label={m.experiment + "分组"}
                                      value={m.group}
                                      onChange={(e) =>
                                        setMapping((prev) =>
                                          prev.map((x, n) =>
                                            n === i
                                              ? { ...x, group: e.target.value }
                                              : x,
                                          ),
                                        )
                                      }
                                    >
                                      <option value="case">实验组</option>
                                      <option value="control">对照组</option>
                                      <option value="exclude">不使用</option>
                                    </select>
                                  </div>
                                ))}
                              </div>
                            )}
                          </>
                        )}
                      </Card.Content>
                    </Card>
                    {mode === "preprocess" && (
                      <Card className="form-panel">
                        <Card.Header>
                          <div className="panel-heading">
                            <div>
                              <Card.Title>分析参数</Card.Title>
                            </div>
                          </div>
                        </Card.Header>
                        <Card.Content>
                          {dataset === "protein" ? (
                            <div className="parameter-grid">
                              {[
                                ["case_group", "实验组名称"],
                                ["control_group", "对照组名称"],
                                ["up_fc", "上调 FC 阈值"],
                                ["down_fc", "下调 FC 阈值"],
                                ["p_threshold", "原始 P 值阈值"],
                                ["min_nonzero_per_group", "每组最少非零样本"],
                              ].map(([k, l]) => (
                                <Field
                                  key={k}
                                  label={l}
                                  value={analysis[k] || ""}
                                  onChange={(v) =>
                                    setAnalysis((prev) => ({ ...prev, [k]: v }))
                                  }
                                />
                              ))}
                            </div>
                          ) : (
                            <div className="method-note">
                              <ShieldCheck size={20} />
                              <div>
                                <strong>固定参数</strong>
                                <p>
                                  两组各 3 个重复，每组至少 2 个有效矫正值。
                                  <br />
                                  上调 FC ≥ 1.5，下调 FC ≤ 0.667，原始 P &lt;
                                  0.05。
                                </p>
                              </div>
                            </div>
                          )}
                        </Card.Content>
                      </Card>
                    )}
                    {mode === "graph" && (
                      <Card className="form-panel">
                        <Card.Header>
                          <div className="panel-heading">
                            <div>
                              <Card.Title>图形</Card.Title>
                            </div>
                          </div>
                        </Card.Header>
                        <Card.Content className="graph-editor">
                          <div className="chart-grid">
                            {(boot.charts[dataset] || []).map((chart) => (
                              <div
                                className={
                                  "chart-option " +
                                  (chosen.includes(chart.key)
                                    ? "chosen "
                                    : "") +
                                  (editingChart === chart.key ? "editing" : "")
                                }
                                key={chart.key}
                              >
                                <button
                                  className="chart-toggle"
                                  aria-pressed={chosen.includes(chart.key)}
                                  onClick={() =>
                                    setChosen((prev) =>
                                      prev.includes(chart.key)
                                        ? prev.filter((x) => x !== chart.key)
                                        : [...prev, chart.key],
                                    )
                                  }
                                >
                                  <span className="check-box">
                                    {chosen.includes(chart.key) && (
                                      <Check size={12} />
                                    )}
                                  </span>
                                  <span>{chart.label}</span>
                                </button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  isIconOnly
                                  aria-label={chart.label + "参数"}
                                  aria-pressed={editingChart === chart.key}
                                  onPress={() => setEditingChart(chart.key)}
                                >
                                  <Settings2 size={14} />
                                </Button>
                              </div>
                            ))}
                          </div>
                          {selectedChart && (
                            <details className="chart-settings" open>
                              <summary>
                                <Settings2 size={14} />
                                {selectedChart.label} · 图形参数
                              </summary>
                              <div className="parameter-grid">
                                {selectedChart.parameters
                                  .filter(
                                    (p) =>
                                      ![
                                        "matrix_import",
                                        "matrix_source",
                                        "input_sheet",
                                        "header_row",
                                        "gene_column",
                                        "id_column",
                                        "fc_column",
                                        "p_column",
                                        "fc_scale",
                                        "fc_comparison",
                                        "custom_up_fc",
                                        "custom_down_fc",
                                        "custom_p_threshold",
                                      ].includes(p.key),
                                  )
                                  .map((p) =>
                                    p.choices.length ? (
                                      <div className="field" key={p.key}>
                                        <Label>{p.label}</Label>
                                        <select
                                          value={
                                            graphSettings[editingChart]?.[
                                              p.key
                                            ] ?? p.default
                                          }
                                          onChange={(e) =>
                                            chartSetting(p.key, e.target.value)
                                          }
                                        >
                                          {p.choices.map((c) => (
                                            <option key={c}>{c}</option>
                                          ))}
                                        </select>
                                      </div>
                                    ) : (
                                      <Field
                                        key={p.key}
                                        label={p.label}
                                        fullWidth={p.key === "title"}
                                        value={
                                          graphSettings[editingChart]?.[
                                            p.key
                                          ] ?? p.default
                                        }
                                        onChange={(v) => chartSetting(p.key, v)}
                                      />
                                    ),
                                  )}
                              </div>
                            </details>
                          )}
                        </Card.Content>
                      </Card>
                    )}
                    <div className="form-actions">
                      <Button
                        variant="secondary"
                        isDisabled={busy || running || !source || designDirty}
                        onPress={() => void check()}
                      >
                        {busy ? (
                          <Spinner size="sm" />
                        ) : (
                          <ShieldCheck size={16} />
                        )}
                        检查输入
                      </Button>
                      <Button
                        className="start-button"
                        isDisabled={
                          busy ||
                          running ||
                          !source ||
                          designDirty ||
                          (mode === "prepare" && !mapping.length)
                        }
                        onPress={() => void run()}
                      >
                        {running ? <Spinner size="sm" /> : <Play size={15} />}
                        开始
                        {mode === "graph"
                          ? "绘图"
                          : mode === "prepare"
                            ? "整理"
                            : "分析"}
                      </Button>
                    </div>
                  </div>
                }
                preview={
                  <PreviewTabs
                    inputIdentity={source + "|" + dataset + "|" + design}
                    input={
                      <InputPreview
                        config={workflow}
                        running={running || busy}
                        notify={notify}
                        onRows={(rows, dirty) => {
                          setDesignRows(rows);
                          setDesignDirty(dirty);
                        }}
                        onApplied={(result) => {
                          setSource(result.source);
                          setDesign(result.design);
                          setDesignRows([]);
                          setDesignDirty(false);
                        }}
                      />
                    }
                    check={
                      <>
                        {report && (
                          <Card
                            className={
                              "check-report " +
                              (report.errors.length ? "has-errors" : "")
                            }
                          >
                            <Card.Content>
                              <h3>
                                {report.errors.length ? (
                                  <XCircle size={17} />
                                ) : (
                                  <CheckCheck size={17} />
                                )}{" "}
                                {report.errors.length
                                  ? "输入需要调整"
                                  : "输入检查通过"}
                              </h3>
                              {report.errors.map((s, i) => (
                                <p className="error-text" key={i}>
                                  {s}
                                </p>
                              ))}
                              {report.warnings.map((s, i) => (
                                <p key={i}>{s}</p>
                              ))}
                              {Object.entries(report.metrics)
                                .filter(
                                  ([, v]) =>
                                    typeof v === "string" ||
                                    typeof v === "number",
                                )
                                .slice(0, 7)
                                .map(([k, v]) => (
                                  <p className="report-metric" key={k}>
                                    <span>{k}</span>
                                    <strong>{String(v)}</strong>
                                  </p>
                                ))}
                              <SampleQuality samples={report.metrics.samples} />
                            </Card.Content>
                          </Card>
                        )}
                      </>
                    }
                    checkIdentity={report}
                    resultIdentity={
                      singleCurrent
                        ? progress.job!.id + "|" + progress.job!.status
                        : singleResult || ""
                    }
                    result={
                      <div className="analysis-result-panel">
                        {singleCurrent && progress.job?.status === "running" ? (
                          <p>{progress.job.phase}</p>
                        ) : singleResult ? (
                          <>
                            <ResultData task={singleResult} />
                            {mode === "prepare" && (
                              <Button
                                onPress={() => handoffPreparation(singleResult)}
                              >
                                用此结果进行预处理
                              </Button>
                            )}
                            {mode === "preprocess" && (
                              <div className="handoff-actions">
                                <Button
                                  onPress={() => {
                                    setPlotTransfer({
                                      task: singleResult,
                                      graph: "pca",
                                    });
                                    navigate("custom");
                                  }}
                                >
                                  用此结果绘制 PCA
                                </Button>
                                <Button
                                  onPress={() => {
                                    setPlotTransfer({
                                      task: singleResult,
                                      graph: "volcano",
                                    });
                                    navigate("custom");
                                  }}
                                >
                                  用此结果绘制火山图
                                </Button>
                              </div>
                            )}
                            <Button
                              onPress={() => {
                                setSelectedTask(singleResult);
                                navigate("results");
                              }}
                            >
                              结果文件与详情
                            </Button>
                          </>
                        ) : (
                          <p>
                            {singleCurrent
                              ? progress.job?.error || progress.job?.phase
                              : "尚无本模块的成功结果。"}
                          </p>
                        )}
                      </div>
                    }
                  />
                }
              />
            </div>
          )}

          {page === "results" && (
            <>
              <div className="results-toolbar">
                <div className="result-search">
                  <Search size={16} />
                  <Input
                    aria-label="搜索结果"
                    placeholder="搜索任务名称、时间…"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </div>
                <div className="filter-buttons">
                  {[
                    ["all", "全部"],
                    ["protein", "蛋白组"],
                    ["acetyl", "乙酰化组"],
                  ].map(([k, l]) => (
                    <Button
                      size="sm"
                      variant="ghost"
                      key={k}
                      className={resultFilter === k ? "active" : ""}
                      onPress={() => setResultFilter(k)}
                    >
                      {l}
                    </Button>
                  ))}
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label="刷新结果"
                  onPress={() => void refresh()}
                >
                  <RefreshCw size={15} />
                  刷新
                </Button>
              </div>
              {tasks.length ? (
                <div className="results-layout">
                  <div className="task-list">
                    {filteredTasks.map((t) => (
                      <button
                        key={t.id}
                        className={
                          "result-task " +
                          (currentTask?.id === t.id ? "active" : "")
                        }
                        onClick={() => {
                          setSelectedTask(t.id);
                          setSelectedFigure(0);
                        }}
                      >
                        <h3>{t.title}</h3>
                        <p>
                          {labels[t.dataset] || t.dataset}
                          <span>·</span>
                          {date(t.created_at)}
                        </p>
                        <footer>
                          <Status value={t.status} />
                          <span>{t.figures.length} 张图</span>
                        </footer>
                      </button>
                    ))}
                    {!filteredTasks.length && (
                      <p className="no-match">没有找到匹配的任务。</p>
                    )}
                  </div>
                  {currentTask && (
                    <div className="result-content">
                      <section className="preview-panel">
                        <div className="preview-header">
                          <div>
                            <h2>{currentTask.title}</h2>
                            <p>
                              {labels[currentTask.dataset] ||
                                currentTask.dataset}{" "}
                              · {date(currentTask.created_at)}
                            </p>
                          </div>
                          <div className="preview-header-actions">
                            <Button
                              variant="secondary"
                              size="sm"
                              isDisabled={
                                busy ||
                                running ||
                                (!currentTask.has_config &&
                                  !currentTask.has_batch_config)
                              }
                              aria-label="复制参数"
                              onPress={() =>
                                void action(async () => {
                                  if (currentTask.has_custom_config) {
                                    if (
                                      [
                                        "david_enrichment",
                                        "site_count",
                                      ].includes(
                                        currentTask.custom_module || "",
                                      )
                                    ) {
                                      setActiveAnalysis(
                                        currentTask.custom_module!,
                                      );
                                      setOmicsRestoreTask(currentTask.id);
                                      setOmicsFiles(true);
                                      navigate("analysis");
                                      return;
                                    }
                                    setCustomRestoreTask(currentTask.id);
                                    navigate("custom");
                                    return;
                                  }
                                  if (currentTask.has_batch_config) {
                                    setBatchRestoreTask(currentTask.id);
                                    navigate("batch");
                                    return;
                                  }
                                  const config = await api<WorkflowConfig>(
                                    "task-config",
                                    { task: currentTask.id },
                                  );
                                  await restoreWorkflow(config);
                                  notify(
                                    "已复制任务配置；重新执行会创建新任务。",
                                  );
                                })
                              }
                            >
                              复制参数
                            </Button>
                            {currentTask.has_overview && (
                              <Button
                                variant="secondary"
                                size="sm"
                                onPress={() =>
                                  void action(async () => {
                                    await api("open", { task: currentTask.id, kind: "overview" });
                                  })
                                }
                              >
                                网页总览
                              </Button>
                            )}
                            <Button
                              variant="secondary"
                              size="sm"
                              onPress={() =>
                                void action(async () => {
                                  await api("open", { task: currentTask.id });
                                })
                              }
                            >
                              <FolderOpen size={15} />
                              打开文件夹
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              className="delete-result-button"
                              isDisabled={busy || running || deleting || currentTask.legacy ||
                                !["complete", "partial", "failed", "cancelled", "missing"].includes(currentTask.status)}
                              onPress={() => {
                                setDeleteError("");
                                setDeleteTarget(currentTask);
                              }}
                            >
                              <Trash2 size={15} />
                              删除结果…
                            </Button>
                          </div>
                        </div>
                        {currentTask.figures.length ? (
                          <>
                            <div className="figure-tabs">
                              {currentTask.figures.map((f, i) => (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  key={i}
                                  className={
                                    actualFigureIndex === i ? "active" : ""
                                  }
                                  onPress={() => setSelectedFigure(i)}
                                >
                                  {f.display_title || f.title}
                                </Button>
                              ))}
                            </div>
                            {currentPng ? (
                              <PlotPreview
                                key={currentPng}
                                src={imageUrl(currentTask.id, currentPng)}
                                alt={
                                  currentFigure.display_title ||
                                  currentFigure.title
                                }
                                zoom={zoom}
                              />
                            ) : (
                              <div className="empty-figure">
                                <ImageIcon size={35} />
                                <p>此图没有 PNG 预览，请打开对应格式。</p>
                              </div>
                            )}
                            <div className="preview-toolbar">
                              <div>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  isIconOnly
                                  aria-label="缩小"
                                  onPress={() =>
                                    setZoom((v) => Math.max(0.4, v - 0.2))
                                  }
                                >
                                  <ZoomOut size={16} />
                                </Button>
                                <span>{Math.round(zoom * 100)}%</span>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  isIconOnly
                                  aria-label="放大"
                                  onPress={() =>
                                    setZoom((v) => Math.min(3, v + 0.2))
                                  }
                                >
                                  <ZoomIn size={16} />
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  isIconOnly
                                  aria-label="适应窗口"
                                  onPress={() => setZoom(1)}
                                >
                                  <Maximize2 size={15} />
                                </Button>
                              </div>
                              <div>
                                {Object.entries(currentFigure.files)
                                  .filter(([k]) =>
                                    [".png", ".pdf", ".svg"].includes(k),
                                  )
                                  .map(([extension, path]) => (
                                    <Button
                                      key={extension}
                                      variant="secondary"
                                      size="sm"
                                      onPress={() =>
                                        void action(async () => {
                                          await api("open", {
                                            task: currentTask.id,
                                            path,
                                          });
                                        })
                                      }
                                    >
                                      <ArrowDownToLine size={14} />
                                      {extension.slice(1).toUpperCase()}
                                    </Button>
                                  ))}
                              </div>
                            </div>
                          </>
                        ) : (
                          <div className="empty-figure">
                            <FileSpreadsheet size={38} />
                            <h3>此任务没有图形</h3>
                            <p>数据表、参数与运行日志保存在任务文件夹中。</p>
                          </div>
                        )}
                        {currentTask.warnings.length > 0 && (
                          <div className="task-warnings">
                            {currentTask.warnings.map((s, i) => (
                              <p key={i}>{s}</p>
                            ))}
                          </div>
                        )}
                      </section>
                      <ResultData
                        key={currentTask.id}
                        task={currentTask.id}
                        sourceFiles={
                          currentFigure?.sources || currentFigure?.files
                        }
                      />
                    </div>
                  )}
                </div>
              ) : (
                <div className="library-empty">
                  <ImageIcon size={28} />
                  <p>暂无结果</p>
                  <Button
                    variant="secondary"
                    onPress={() => startAnalysis("preprocess")}
                  >
                    <Plus size={15} />
                    新建分析
                  </Button>
                </div>
              )}
            </>
          )}

          {page === "settings" && (
            <>
              <div className="settings-layout">
                <Card className="form-panel">
                  <Card.Header>
                    <Card.Title>当前项目</Card.Title>
                  </Card.Header>
                  <Card.Content>
                    {boot.settings_recovery && (
                      <p role="alert" className="workflow-draft-error">
                        {boot.settings_recovery}
                      </p>
                    )}
                    <Field
                      label="项目名称"
                      value={projectDraft}
                      onChange={setProjectDraft}
                    />
                    <PathField
                      label="结果保存位置"
                      value={rootDraft}
                      onChange={setRootDraft}
                      kind="folder"
                      notify={notify}
                      hint="仅影响后续任务"
                    />
                    <Button
                      isDisabled={busy || running}
                      onPress={() =>
                        void action(async () => {
                          await flushDrafts();
                          await api<Bootstrap["settings"]>(
                            "settings",
                            {
                              project: projectDraft,
                              results_root: rootDraft,
                              recover: Boolean(boot.settings_recovery),
                            },
                          );
                          await load();
                          notify("工作区设置已保存。");
                        })
                      }
                    >
                      <Check size={15} />
                      {boot.settings_recovery ? "备份原文件并恢复设置" : "保存设置"}
                    </Button>
                  </Card.Content>
                </Card>
                {!boot.portable && (
                  <Card className="form-panel">
                    <Card.Header>
                      <Card.Title>运行环境</Card.Title>
                    </Card.Header>
                    <Card.Content>
                      {!boot.portable && (
                        <RuntimePanel
                          runtime={boot.runtime}
                          running={running}
                          notify={notify}
                          onUpdate={(runtime) =>
                            setBoot((prev) =>
                              prev
                                ? {
                                    ...prev,
                                    runtime,
                                    settings: {
                                      ...prev.settings,
                                      rscript: runtime.saved
                                        ? runtime.configured_path
                                        : prev.settings.rscript,
                                    },
                                  }
                                : prev,
                            )
                          }
                        />
                      )}
                    </Card.Content>
                  </Card>
                )}
              </div>
            </>
          )}
        </main>
        <footer className="workspace-statusbar" aria-label="工作区状态">
          <button
            className="status-path"
            title={boot.settings.results_root}
            onClick={() => navigate("settings")}
          >
            <Folder size={12} />
            <span>{boot.settings.results_root}</span>
          </button>
          <span className="status-task-count">{tasks.length} 个任务</span>
          {!boot.portable && (
            <button
              className={
                "status-runtime " +
                (boot.runtime.ready ? "environment-ok" : "environment-pending")
              }
              onClick={() => navigate("settings")}
            >
              R{" "}
              {boot.runtime.ready
                ? "已就绪"
                : boot.runtime.available
                  ? boot.runtime.checked_at
                    ? "依赖未就绪"
                    : "待检查依赖"
                  : "未检测到"}
            </button>
          )}
          <button
            className="status-job"
            title={job?.phase || undefined}
            onClick={() => {
              if (
                progress.job?.kind === "custom" &&
                progress.job.custom_scope === "omics"
              ) {
                setOmicsFiles(true);
                navigate("analysis");
                return;
              }
              navigate(
                progress.job?.kind === "custom"
                  ? "custom"
                  : progress.job?.kind === "batch"
                    ? "batch"
                    : "analysis",
              );
            }}
          >
            <span className={"state-dot " + (running ? "pulsing" : "")} />
            {running
              ? `运行中 · ${Math.round(progress.job!.elapsed)} s`
              : progress.job
                ? labels[progress.job.status] || progress.job.status
                : "未运行"}
          </button>
          {job && taskPercent !== undefined && (
            <span className="status-task-percent">{taskPercent}%</span>
          )}
          <span
            className="status-version"
            aria-label="软件版本"
            title={"ProMS PASS v" + boot.version}
          >
            v{boot.version}
          </span>
        </footer>
      </div>
      <PerformancePanel progress={progress} />
      <progress className="task-progress" max={100} value={taskPercent}
        aria-label="整体任务进度" aria-valuetext={taskPercent === undefined ? job?.phase :
          `${taskPercent}%${job?.phase ? ` · ${job.phase}` : ""}`} />
      {deleteTarget && (
        <dialog ref={deleteDialog} className="delete-result-dialog"
          aria-labelledby="delete-result-title" aria-describedby="delete-result-description"
          onCancel={(event) => {
            event.preventDefault();
            if (!deleting) setDeleteTarget(null);
          }}>
          <h2 id="delete-result-title">删除这次运行结果？</h2>
          <p id="delete-result-description">此任务的结果目录将移入 Windows 回收站。</p>
          <p className="delete-result-path">{deleteTarget.folder}</p>
          {deleteError && <p role="alert">{deleteError}</p>}
          <div className="delete-result-actions">
            <button autoFocus type="button" disabled={deleting} onClick={() => setDeleteTarget(null)}>取消</button>
            <Button size="sm" variant="danger" isDisabled={deleting || running}
              onPress={() => void recycleResult()}>
              {deleting ? "正在删除…" : "移入回收站"}
            </Button>
          </div>
        </dialog>
      )}
      {toast && (
        <div className="workspace-notice" role="status">
          <span>{toast}</span>
          <Button
            isIconOnly
            size="sm"
            variant="ghost"
            aria-label="关闭提示"
            onPress={() => setToast("")}
          >
            <X size={15} />
          </Button>
        </div>
      )}
      <dialog
        className="command-dialog"
        ref={searchDialog}
        onCancel={() => setSearchOpen(false)}
        onClick={(e) => {
          if (e.target === e.currentTarget) setSearchOpen(false);
        }}
      >
        <div className="command-search">
          <Search size={19} />
          <Input
            autoFocus
            aria-label="搜索全部任务"
            placeholder="搜索当前项目的任务…"
            value={commandQuery}
            onChange={(e) => setCommandQuery(e.target.value)}
          />
          <Button
            variant="ghost"
            size="sm"
            onPress={() => setSearchOpen(false)}
          >
            <kbd>Esc</kbd>
          </Button>
        </div>
        <div className="command-results">
          {tasks
            .filter((t) => t.title.includes(commandQuery))
            .map((t) => (
              <button
                key={t.id}
                onClick={() => {
                  openTask(t);
                  setSearchOpen(false);
                }}
              >
                <FileSpreadsheet size={18} />
                <span>
                  {t.title}
                  <small>{date(t.created_at)}</small>
                </span>
                <ArrowRight size={14} />
              </button>
            ))}
          {!tasks.length && <p>暂无任务</p>}
          {tasks.length > 0 &&
            !tasks.some((t) => t.title.includes(commandQuery)) && (
              <p>没有匹配的任务。</p>
            )}
        </div>
        <footer>
          <Command size={13} /> 任务搜索
        </footer>
      </dialog>
    </div>
  );
}

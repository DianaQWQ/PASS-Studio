import { useEffect, useState } from "react";
import { api, imageUrl } from "./api";
import PlotPreview from "./PlotPreview";
import type { BatchProgress } from "./batchTypes";

type Figure = {
  title: string;
  display_title?: string;
  files: Record<string, string>;
};
type Task = {
  id: string;
  title: string;
  status: string;
  created_at: string;
  custom_module?: string;
  custom_variant?: string;
  custom_scope?: string;
  figures: Figure[];
};
export default function CustomInlineResults({
  workspace,
  scope,
  module,
  variant,
  progress,
  expectedJob,
  onResults,
}: {
  workspace: { project: string; results_root: string };
  scope: string;
  module: string;
  variant?: string;
  progress: BatchProgress;
  expectedJob: string;
  onResults: (task: string) => void;
}) {
  const [task, setTask] = useState<Task | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false);
  const [index, setIndex] = useState(0),
    [zoom, setZoom] = useState(1);
  const job = progress.job;
  const current =
    job?.kind === "custom" &&
    job.custom_scope === scope &&
    job.custom_module === module &&
    (!variant || (job.custom_variant || module) === variant) &&
    job.project === workspace.project &&
    job.results_root === workspace.results_root;
  const waiting =
    expectedJob === "starting" ||
    !!(expectedJob && !["failed", job?.id].includes(expectedJob)) ||
    (current && job.status === "running");
  const failed = expectedJob === "failed";
  const identity = current ? `${job.id}|${job.status}|${job.task_id}` : "";
  useEffect(() => {
    let live = true;
    setTask(null);
    setError("");
    setIndex(0);
    setZoom(1);
    if (waiting || failed) {
      setLoading(false);
      return;
    }
    setLoading(true);
    void api<Task[]>("tasks")
      .then((tasks) => {
        if (!live) return;
        const found = tasks
          .filter(
            (t) =>
              t.custom_module === module &&
              t.custom_scope === scope &&
              (!variant || (t.custom_variant || t.custom_module) === variant),
          )
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
        setTask(
          current && job.task_id
            ? found.find((t) => t.id === job.task_id) || null
            : found[0] || null,
        );
      })
      .catch((e) => {
        if (live) setError(e.message);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [
    workspace.project,
    workspace.results_root,
    scope,
    module,
    variant,
    identity,
    expectedJob,
    waiting,
    failed,
  ]);
  const figures = (task?.figures || []).filter((f) =>
    Object.values(f.files).some((p) => /\.(png|svg)$/i.test(p)),
  );
  const figure = figures[index] || figures[0];
  const paths = Object.values(figure?.files || {});
  const file =
    paths.find((p) => /\.png$/i.test(p)) ||
    paths.find((p) => /\.svg$/i.test(p));
  return (
    <aside className="custom-inline-results" aria-label="绘图结果预览">
      <div className="custom-inline-toolbar">
        <strong>绘图结果</strong>
        {file && (
          <>
            <button
              aria-label="缩小预览"
              onClick={() => setZoom((z) => Math.max(0.25, z - 0.25))}
            >
              −
            </button>
            <button onClick={() => setZoom(1)}>适合窗口</button>
            <button
              aria-label="放大预览"
              onClick={() => setZoom((z) => Math.min(4, z + 0.25))}
            >
              ＋
            </button>
          </>
        )}
      </div>
      {figures.length > 1 && (
        <select
          aria-label="预览图形"
          value={index}
          onChange={(e) => {
            setIndex(Number(e.target.value));
            setZoom(1);
          }}
        >
          {figures.map((f, i) => (
            <option key={i} value={i}>
              {f.display_title || f.title}
            </option>
          ))}
        </select>
      )}
      {file && task ? (
        <>
          <PlotPreview
            key={task.id + "|" + file}
            src={imageUrl(task.id, file)}
            alt={figure.display_title || figure.title}
            zoom={zoom}
          />
          <div className="custom-inline-caption">
            <span>{figure.display_title || figure.title}</span>
            <span>{new Date(task.created_at).toLocaleString("zh-CN")}</span>
            <button onClick={() => onResults(task.id)}>结果图集与数据</button>
            <button
              onClick={() =>
                void api("open", { task: task.id, path: file }).catch((e) =>
                  setError(e.message),
                )
              }
            >
              打开图片
            </button>
          </div>
        </>
      ) : (
        <div className="custom-inline-empty" role="status">
          {waiting
            ? "正在绘图，完成后自动显示…"
            : loading
              ? "正在读取结果…"
              : error ||
                (failed
                  ? "本次未生成图片。"
                  : task
                    ? "本次任务没有可预览图片，请查看运行信息。"
                    : "绘图完成后，图片将在此自动显示。")}
        </div>
      )}
      {error && file && (
        <p role="alert" className="batch-error">
          {error}
        </p>
      )}
    </aside>
  );
}

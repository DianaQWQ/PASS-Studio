import { useEffect, useState } from "react";
import { api } from "./api";
import type { BatchProgress } from "./batchTypes";

export default function PerformancePanel({
  progress,
}: {
  progress: BatchProgress;
}) {
  const [collapsed, setCollapsed] = useState(() => window.innerWidth < 1280),
    [error, setError] = useState("");
  useEffect(() => {
    const resize = () => {
      if (window.innerWidth < 1280) setCollapsed(true);
    };
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  const job = progress.job;
  const status: Record<string, string> = {
    running: "运行中",
    complete: "已完成",
    failed: "失败",
    cancelled: "已取消",
    partial: "部分完成",
  };
  const seconds = (v?: number | null) =>
    v == null ? "—" : Math.round(v) + " s";
  const mb = (v?: number | null) =>
    v == null ? "—" : (v / 1048576).toFixed(1) + " MB";
  return (
    <aside
      className={"performance-panel" + (collapsed ? " collapsed" : "")}
      aria-label="性能与运行"
    >
      <button
        className="performance-toggle"
        aria-expanded={!collapsed}
        onClick={() => setCollapsed(!collapsed)}
      >
        {collapsed ? "运行 ›" : "性能与运行 ‹"}
      </button>
      <div className="performance-content">
        <strong>{job?.title || "暂无任务"}</strong>
        <small>{job?.project || "—"}</small>
        <dl>
          <dt>状态</dt>
          <dd>
            {job
              ? job.cancel_requested && job.status === "running"
                ? "已请求取消，等待步骤结束"
                : status[job.status] || job.status
              : "空闲"}
          </dd>
          <dt>阶段</dt>
          <dd>{job?.phase || "—"}</dd>
          <dt>总耗时</dt>
          <dd>{seconds(job?.elapsed)}</dd>
          <dt>阶段耗时</dt>
          <dd>{seconds(job?.phase_elapsed)}</dd>
        </dl>
        {job?.network_wait && (
          <p role="status">
            DAVID {job.network_wait.method} · 等待响应{" "}
            {seconds(job.network_wait.seconds)}
          </p>
        )}
        {job?.batch ? (
          <p>
            {job.batch.completed_steps} / {job.batch.total * job.batch.modules}{" "}
            步
          </p>
        ) : job?.step_total != null && job.step_current != null ? (
          <p>
            {job.step_current} / {job.step_total}
          </p>
        ) : null}
        {(["python", "r"] as const).map((group) => {
          const v = job?.resources?.[group];
          return (
            <section key={group}>
              <h3>
                {group === "python" ? "Python 主进程" : "R 子进程"}
                {v ? ` (${v.processes})` : ""}
              </h3>
              <dl>
                <dt>CPU</dt>
                <dd>
                  {v?.cpu_percent == null
                    ? "—"
                    : v.cpu_percent.toFixed(1) + "%"}
                </dd>
                <dt>当前内存</dt>
                <dd>{mb(v?.rss_bytes)}</dd>
                <dt>采样峰值</dt>
                <dd>{mb(v?.peak_rss_bytes)}</dd>
              </dl>
            </section>
          );
        })}
        <p className="resource-scope">
          {job?.resources?.scope || "尚未采集资源指标"}
        </p>
        <button
          disabled={job?.status !== "running" || job.cancel_requested}
          onClick={() =>
            void api("cancel", {}).catch((e) => setError(e.message))
          }
        >
          取消当前任务
        </button>
        {error && <p role="alert">{error}</p>}
        {job?.error && <p role="alert">{job.error}</p>}
        <details>
          <summary>详细日志</summary>
          <pre>
            {progress.events.map((e) => e.time + " " + e.message).join("\n") ||
              "暂无日志"}
          </pre>
        </details>
      </div>
    </aside>
  );
}

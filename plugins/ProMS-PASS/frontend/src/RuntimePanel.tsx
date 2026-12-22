import { useState } from "react";
import { Button, Input, Spinner } from "@heroui/react";
import { api } from "./api";
import type { RuntimeReport } from "./workspace";

export default function RuntimePanel({
  runtime,
  running,
  onUpdate,
  notify,
}: {
  runtime: RuntimeReport;
  running: boolean;
  onUpdate: (report: RuntimeReport) => void;
  notify: (s: string) => void;
}) {
  const [path, setPath] = useState(runtime.configured_path || "");
  const [report, setReport] = useState(runtime);
  const [busy, setBusy] = useState(false);
  const check = async (save: boolean) => {
    setBusy(true);
    try {
      const result = await api<RuntimeReport>("runtime", { path, save });
      setReport(result);
      if (result.saved || path === (runtime.configured_path || ""))
        onUpdate(result);
      if (save)
        notify(
          result.saved
            ? "R 路径已保存，后续任务立即生效。"
            : result.error || "未保存 R 路径，请检查运行程序。",
        );
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="runtime-inspector" aria-label="运行环境检查">
      <label htmlFor="rscript-path">Rscript 路径</label>
      <div className="runtime-path-row">
        <Input
          id="rscript-path"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="留空自动查找 Rscript"
          disabled={running || busy}
        />
        <Button
          variant="secondary"
          isDisabled={running || busy}
          aria-label="选择 Rscript"
          onPress={async () => {
            try {
              const result = await api<{ path: string }>("choose", {
                kind: "file",
              });
              if (result.path) setPath(result.path);
            } catch (e) {
              notify((e as Error).message);
            }
          }}
        >
          浏览…
        </Button>
      </div>
      <div className="inline-toolbar">
        <Button
          variant="secondary"
          isDisabled={running || busy}
          onPress={() => void check(false)}
        >
          {busy && <Spinner size="sm" />}检查环境
        </Button>
        <Button
          variant="secondary"
          isDisabled={running || busy}
          onPress={() => void check(true)}
        >
          保存 R 路径
        </Button>
      </div>
      <p className="form-note">
        检查读取版本和依赖状态。留空使用自动查找；保存后用于新任务。
      </p>
      <div className="environment-row">
        <span>R {report.version || ""}</span>
        <span
          className={report.ready ? "environment-ok" : "environment-pending"}
        >
          {report.checked_at
            ? report.ready
              ? "依赖齐全"
              : report.available
                ? "缺少依赖"
                : "不可用"
            : report.available
              ? "待检查依赖"
              : "未检测到"}
        </span>
      </div>
      {report.error && (
        <p className="error-text runtime-error">{report.error}</p>
      )}
      {report.path && <p className="environment-path">{report.path}</p>}
      {report.python?.length || report.packages?.length ? (
        <table className="dependency-table" aria-label="依赖检查结果">
          <thead>
            <tr>
              <th>依赖</th>
              <th>版本</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Python</td>
              <td>{report.python_version}</td>
              <td>当前运行环境</td>
            </tr>
            {[...(report.python || []), ...(report.packages || [])].map((p) => (
              <tr key={p.name}>
                <td>{p.name}</td>
                <td>{p.version || "—"}</td>
                <td
                  className={p.ready ? "environment-ok" : "environment-pending"}
                >
                  {p.ready ? "可用" : p.error || "缺失或无法加载"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {report.packages?.some((p) => !p.ready) && (
        <p className="form-note">
          预处理需要 readxl / writexl；火山图需要 ggplot2 / ggrepel；热图需要
          readxl / pheatmap / gtable。PCA、Pearson、RSD 使用 Python。
        </p>
      )}
      {report.libraries?.length ? (
        <details className="runtime-libraries">
          <summary>R 包搜索位置</summary>
          {report.libraries.map((p) => (
            <p className="environment-path" key={p}>
              {p}
            </p>
          ))}
        </details>
      ) : null}
    </section>
  );
}

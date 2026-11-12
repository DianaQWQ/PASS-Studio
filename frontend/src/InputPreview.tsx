import { useEffect, useRef, useState } from "react";
import { Button, Spinner } from "@heroui/react";
import { api } from "./api";
import DataTable from "./DataTable";
import type { InputView, WorkflowConfig } from "./workspace";

export default function InputPreview({
  config,
  running,
  onRows,
  onApplied,
  notify,
}: {
  config: WorkflowConfig;
  running: boolean;
  onRows: (rows: WorkflowConfig["design_rows"], dirty: boolean) => void;
  onApplied: (result: { source: string; design: string }) => void;
  notify: (s: string) => void;
}) {
  const [data, setData] = useState<InputView | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [header, setHeader] = useState(
    config.dataset === "acetyl" && config.mode === "preprocess" ? "2" : "1",
  );
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    setData(null);
    setOpen(false);
    setBusy(false);
    setError("");
    setHeader(
      config.dataset === "acetyl" && config.mode === "preprocess" ? "2" : "1",
    );
  }, [config.source, config.dataset, config.mode]);
  useEffect(
    () => () => {
      generation.current++;
    },
    [],
  );
  const read = async (options = {}, resetRows = false) => {
    const id = ++generation.current;
    setBusy(true);
    setError("");
    setOpen(true);
    try {
      const result = await api<InputView>("input-preview", {
        ...config,
        header_row: Number(header),
        ...options,
      });
      if (id !== generation.current) return;
      setData(result);
      setHeader(String(result.header_row));
      if (
        config.mode === "preprocess" &&
        (!config.design_rows.length || resetRows)
      )
        onRows(
          result.samples.map((x) => ({ column: x.column, group: x.group })),
          !config.design || resetRows,
        );
    } catch (e) {
      if (id === generation.current) {
        setError((e as Error).message);
        setData(null);
      }
    } finally {
      if (id === generation.current) setBusy(false);
    }
  };
  const apply = async () => {
    if (!data) return;
    const id = ++generation.current;
    setBusy(true);
    try {
      const result = await api<{
        source: string;
        design: string;
        quality: { rows: number };
      }>("apply-design", {
        ...config,
        source: data.path,
        sheet: data.sheet,
        header_row: data.header_row,
      });
      if (id !== generation.current) return;
      onApplied(result);
      notify(
        `已保存标准化输入和样本设计（${result.quality.rows} 行），原始文件未修改。`,
      );
    } catch (e) {
      if (id === generation.current) notify((e as Error).message);
    } finally {
      if (id === generation.current) setBusy(false);
    }
  };
  const rows = config.design_rows;
  useEffect(() => {
    if (config.source)
      void read({
        header_row:
          config.dataset === "acetyl" && config.mode === "preprocess" ? 2 : 1,
      });
  }, [config.source, config.dataset, config.mode, config.design]);
  const groups =
    config.dataset === "acetyl"
      ? ["SCRaV", "Con"]
      : [config.analysis.case_group, config.analysis.control_group];
  return (
    <section className="input-inspector" aria-label="输入数据预览与分组">
      <div className="inline-toolbar">
        <Button
          variant="secondary"
          isDisabled={!config.source || busy || running}
          onPress={() => (data ? setOpen((v) => !v) : void read())}
        >
          {busy && <Spinner size="sm" />}
          {data && open ? "收起预览" : "预览数据"}
        </Button>
        {config.design_dirty && (
          <span className="environment-pending">样本设计尚未应用</span>
        )}
      </div>
      {open && (
        <>
          <div className="table-controls">
            {data && (
              <>
                <select
                  aria-label="输入数据表"
                  value={data.path}
                  disabled={busy}
                  onChange={(e) => {
                    onRows([], true);
                    void read(
                      {
                        file: e.target.value,
                        sheet: "",
                        header_row: Number(header),
                      },
                      true,
                    );
                  }}
                >
                  {data.files.map((f) => (
                    <option key={f.path} value={f.path}>
                      {f.label}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="输入工作表"
                  value={data.sheet}
                  disabled={busy}
                  onChange={(e) => {
                    onRows([], true);
                    void read({ file: data.path, sheet: e.target.value }, true);
                  }}
                >
                  {data.sheets.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </>
            )}
            <label>
              表头行{" "}
              <input
                aria-label="输入表头行"
                type="number"
                min={1}
                max={1000}
                value={header}
                onChange={(e) => setHeader(e.target.value)}
              />
            </label>
            <Button
              variant="secondary"
              isDisabled={busy || running}
              onPress={() => {
                if (config.mode === "preprocess") onRows([], true);
                void read({ file: data?.path, sheet: data?.sheet }, true);
              }}
            >
              读取预览
            </Button>
          </div>
          {error && <p className="error-text">{error}</p>}
          {data && (
            <>
              <p className="table-scope">
                预览前 {data.read_rows} 行 · {data.columns.length} 列
                {data.column_truncated ? "（列数达到预览上限）" : ""}
                。样本统计仅基于这些预览行。
              </p>
              <DataTable data={data} label="输入数据预览" />
              {config.mode === "preprocess" && data.samples.length > 0 && (
                <div className="design-editor">
                  <div className="inline-toolbar">
                    <strong>样本分组</strong>
                    <span>
                      {groups
                        .map(
                          (g) =>
                            `${g || "未命名组"}：${rows.filter((r) => r.group === g).length}`,
                        )
                        .join(" / ")}
                    </span>
                  </div>
                  <div className="sample-design-scroll">
                    <table
                      className="sample-design-table"
                      aria-label="样本分组"
                    >
                      <thead>
                        <tr>
                          <th>样本列</th>
                          <th>分组</th>
                          <th>正值</th>
                          <th>零值</th>
                          <th>缺失</th>
                          <th>无效</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.samples.map((sample) => {
                          const selected =
                            rows.find((r) => r.column === sample.column)
                              ?.group || "";
                          return (
                            <tr key={sample.column}>
                              <td title={sample.column}>{sample.column}</td>
                              <td>
                                <select
                                  aria-label={sample.column + "所属分组"}
                                  value={selected}
                                  disabled={busy || running}
                                  onChange={(e) =>
                                    onRows(
                                      data.samples.map((s) => ({
                                        column: s.column,
                                        group:
                                          s.column === sample.column
                                            ? e.target.value
                                            : rows.find(
                                                (r) => r.column === s.column,
                                              )?.group || "",
                                      })),
                                      true,
                                    )
                                  }
                                >
                                  <option value="">不使用／未分组</option>
                                  {groups.filter(Boolean).map((g) => (
                                    <option key={g}>{g}</option>
                                  ))}
                                  {selected && !groups.includes(selected) && (
                                    <option value={selected}>
                                      {selected}（需重新确认）
                                    </option>
                                  )}
                                </select>
                              </td>
                              <td>{sample.positive}</td>
                              <td>{sample.zeros}</td>
                              <td>{sample.missing}</td>
                              <td>{sample.invalid}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <div className="inline-toolbar">
                    <Button
                      variant="secondary"
                      isDisabled={busy || running || !rows.length}
                      onPress={() => void apply()}
                    >
                      应用样本设计
                    </Button>
                    <span className="form-note">
                      生成新输入与设计表，并完整检查所选样本。
                      {config.dataset === "acetyl" &&
                        "乙酰化要求两组各 3 个重复。"}
                    </span>
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

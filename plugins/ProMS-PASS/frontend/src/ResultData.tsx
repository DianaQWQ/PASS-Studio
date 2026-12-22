import { useEffect, useState } from "react";
import { Button } from "@heroui/react";
import { api } from "./api";
import DataTable from "./DataTable";
import type { FileOption, TableView } from "./workspace";

export default function ResultData({
  task,
  sourceFiles,
  prefer,
}: {
  task: string;
  sourceFiles?: Record<string, string>;
  prefer?: string;
}) {
  const sourceKey = JSON.stringify(Object.values(sourceFiles || {}).sort());
  const [files, setFiles] = useState<FileOption[]>([]);
  const [path, setPath] = useState("");
  const [sheet, setSheet] = useState("");
  const [query, setQuery] = useState("");
  const [column, setColumn] = useState(-1);
  const [sort, setSort] = useState(-1);
  const [direction, setDirection] = useState("asc");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<TableView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    setFiles([]);
    setPath("");
    setData(null);
    setError("");
    api<FileOption[]>("result-tables", { task })
      .then((result) => {
        if (alive) {
          setFiles(result);
        }
      })
      .catch((e) => {
        if (alive) setError(e.message);
      });
    return () => {
      alive = false;
    };
  }, [task]);
  useEffect(() => {
    const identity = (value: string) =>
      value.replace(/\\/g, "/").replace(/\/$/, "").toLowerCase();
    const sources = new Set((JSON.parse(sourceKey) as string[]).map(identity));
    const target =
      files.find(
        (file) =>
          prefer && file.path.replace(/\\/g, "/").endsWith("/" + prefer),
      ) ||
      files.find((file) =>
        file.figure_files?.some((path) => sources.has(identity(path))),
      ) ||
      files[0];
    // A manual file choice remains available until the selected figure changes.
    if (!target || target.path === path) return;
    setPath(target.path);
    setSheet("");
    setQuery("");
    setColumn(-1);
    setSort(-1);
    setDirection("asc");
    setOffset(0);
    setData(null);
  }, [files, sourceKey, prefer]);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setBusy(true);
    setError("");
    const timer = setTimeout(
      () => {
        api<TableView>("result-table", {
          task,
          path,
          sheet,
          query,
          search_column: column,
          sort_column: sort,
          sort_direction: direction,
          offset,
          limit: 50,
        })
          .then((result) => {
            if (alive) setData(result);
          })
          .catch((e) => {
            if (alive) {
              setError(e.message);
              setData(null);
            }
          })
          .finally(() => {
            if (alive) setBusy(false);
          });
      },
      query ? 300 : 0,
    );
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [task, path, sheet, query, column, sort, direction, offset]);
  const reset = () => {
    setData(null);
    setQuery("");
    setColumn(-1);
    setSort(-1);
    setOffset(0);
    setDirection("asc");
  };
  return (
    <section
      className="result-data-panel"
      aria-label="结果数据表"
      aria-busy={busy}
    >
      <header className="data-panel-heading">
        <h2>结果数据</h2>
        {busy && <span>读取中…</span>}
      </header>
      {error && <p className="error-text table-error">{error}</p>}
      {!files.length && !error && (
        <p className="table-empty">此任务没有已登记的数据表。</p>
      )}
      {!!files.length && (
        <>
          <div className="table-controls">
            <select
              aria-label="结果数据文件"
              value={path}
              onChange={(e) => {
                if (e.target.value === path) return;
                reset();
                setSheet("");
                setPath(e.target.value);
              }}
            >
              {files.map((f) => (
                <option key={f.path} value={f.path}>
                  {f.label}
                </option>
              ))}
            </select>
            {data && (
              <select
                aria-label="结果工作表"
                value={data.sheet}
                onChange={(e) => {
                  if (e.target.value === data.sheet) return;
                  reset();
                  setSheet(e.target.value);
                }}
              >
                {data.sheets.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            )}
          </div>
          <div className="table-controls">
            <input
              aria-label="搜索蛋白或基因"
              placeholder="搜索蛋白、基因或其他值…"
              value={query}
              onChange={(e) => {
                setOffset(0);
                setQuery(e.target.value);
              }}
            />
            <select
              aria-label="结果搜索列"
              value={column}
              onChange={(e) => {
                setOffset(0);
                setColumn(Number(e.target.value));
              }}
            >
              <option value={-1}>全部列</option>
              {data?.columns.map((c, i) => (
                <option key={i} value={i}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          {data && (
            <>
              <DataTable
                data={data}
                label="结果数据"
                sortColumn={sort}
                direction={direction}
                onSort={(index) => {
                  setOffset(0);
                  setSort(index);
                  setDirection(
                    sort === index && direction === "asc" ? "desc" : "asc",
                  );
                }}
              />
              <div className="table-pagination">
                <span>
                  {data.total ? data.offset + 1 : 0}–
                  {Math.min(data.offset + data.rows.length, data.total)} /{" "}
                  {data.total}
                </span>
                <Button
                  variant="ghost"
                  isDisabled={busy || data.offset === 0}
                  onPress={() => setOffset(Math.max(0, data.offset - 50))}
                >
                  上一页
                </Button>
                <Button
                  variant="ghost"
                  isDisabled={busy || data.offset + 50 >= data.total}
                  onPress={() => setOffset(data.offset + 50)}
                >
                  下一页
                </Button>
                <Button
                  variant="secondary"
                  onPress={async () => {
                    try {
                      await api("open", { task, path });
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  }}
                >
                  打开原表
                </Button>
              </div>
              {(data.truncated || data.column_truncated) && (
                <p className="table-scope">
                  达到浏览上限，仅在已读取的 {data.read_rows} 行、
                  {data.columns.length} 列中搜索和排序；完整数据请打开原表。
                </p>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

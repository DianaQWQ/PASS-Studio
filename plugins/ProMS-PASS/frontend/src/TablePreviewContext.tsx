import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import { api } from "./api";

export type RawTable = {
  source?: string;
  sheets: string[];
  sheet?: string;
  needs_sheet: boolean;
  columns: string[];
  rows: [number, unknown[]][];
  original_rows?: [number, unknown[]][];
  row_count: number;
  original_row_count?: number;
  limited: boolean;
};
type TableEntry = {
  path: string;
  sheet: string;
  header: number | string;
  hasHeader: boolean;
  prefix: string;
  table: RawTable | null;
  error: string;
  onSheet: (v: string) => void;
  onHeader: (v: string) => void;
};
type Binding = {
  label: string;
  options: string[];
  selected: string[];
  change: (v: string) => void;
};
type Context = {
  targetId: string;
  notify: () => void;
  publish: (key: string, table: TableEntry | null) => void;
  fields: Map<string, () => Binding>;
  activate: (id: string) => void;
  register: (id: string, get: () => Binding) => () => void;
};
const PreviewContext = createContext<Context | null>(null);
export const usePreviewContext = () => useContext(PreviewContext);
export function InputPreviewTarget() {
  const context = usePreviewContext();
  return <div id={context?.targetId} className="input-preview-target" />;
}
export function columnOptions(columns: string[]) {
  const names = columns.map((c) => c.split(": ").slice(1).join(": "));
  return names.map((n, i) =>
    names.filter((x) => x === n).length > 1 ? `@col:${i + 1}:${n}` : n,
  );
}
export function useColumnBinding(id: string, binding: Binding, enabled = true) {
  const context = usePreviewContext(),
    latest = useRef(binding);
  latest.current = binding;
  useEffect(
    () => (enabled ? context?.register(id, () => latest.current) : undefined),
    [context?.register, id, enabled],
  );
  const identity = JSON.stringify([
    binding.label,
    binding.options,
    binding.selected,
  ]);
  useEffect(() => {
    if (enabled) context?.notify();
  }, [context?.notify, identity, enabled]);
  return () => context?.activate(id);
}

export function TablePreviewProvider({ children }: { children: ReactNode }) {
  const [tables, setTables] = useState<Record<string, TableEntry>>({}),
    [selected, setSelected] = useState(""),
    [active, setActive] = useState(""),
    [, setVersion] = useState(0);
  const fields = useRef(new Map<string, () => Binding>()).current;
  const publish = useCallback(
    (key: string, table: TableEntry | null) =>
      setTables((old) => {
        const next = { ...old };
        if (table) next[key] = table;
        else delete next[key];
        return next;
      }),
    [],
  );
  const register = useCallback(
    (id: string, get: () => Binding) => {
      fields.set(id, get);
      setVersion((n) => n + 1);
      return () => {
        fields.delete(id);
        setVersion((n) => n + 1);
      };
    },
    [fields],
  );
  const notify = useCallback(() => setVersion((n) => n + 1), []);
  const targetId = useId();
  const context = {
    targetId,
    notify,
    publish,
    fields,
    activate: setActive,
    register,
  };
  const entry = tables[selected] || Object.values(tables)[0];
  return (
    <PreviewContext.Provider value={context}>
      {children}
      <RawPreviewBridge
        targetId={targetId}
        entry={entry}
        tables={tables}
        selected={selected}
        select={setSelected}
        binding={fields.get(active)?.()}
        bindings={[...fields.values()].map((get) => get())}
      />
    </PreviewContext.Provider>
  );
}

// The bridge renders into the persistent input tab via a React portal.
import { createPortal } from "react-dom";
function RawPreviewBridge({
  targetId,
  entry,
  tables,
  selected,
  select,
  binding,
  bindings,
}: {
  targetId: string;
  entry?: TableEntry;
  tables: Record<string, TableEntry>;
  selected: string;
  select: (v: string) => void;
  binding?: Binding;
  bindings: Binding[];
}) {
  const [target, setTarget] = useState<HTMLElement | null>(null),
    [page, setPage] = useState(0),
    [data, setData] = useState<RawTable | null>(null),
    [error, setError] = useState("");
  const signature = entry
    ? [entry.path, entry.sheet, entry.header, entry.hasHeader].join("|")
    : "";
  useEffect(() => {
    setTarget(document.getElementById(targetId));
  });
  useEffect(() => {
    setPage(0);
    setData(null);
    setError("");
  }, [signature]);
  useEffect(() => {
    let live = true;
    if (!entry || !page) {
      setData(null);
      return;
    }
    void api<RawTable>("custom/table", {
      path: entry.path,
      sheet: entry.sheet,
      header_row: entry.header,
      has_header: entry.hasHeader,
      offset: page * 50,
    })
      .then((t) => {
        if (live) setData(t);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [page, signature]);
  if (!target) return null;
  if (!entry)
    return createPortal(
      <p>
        选择输入文件后显示原表。固定格式模块按原格式检查；文件夹请先选择具体结果。
      </p>,
      target,
    );
  const t = data || entry.table;
  const options = columnOptions(t?.columns || []);
  const valueAt = (b: Binding, index: number) =>
    t?.columns.length === b.options.length &&
    t.columns.every((c) => b.options.includes(c))
      ? t.columns[index]
      : options[index];
  const choose = (index: number) => {
    if (!binding) return;
    const candidate = valueAt(binding, index);
    const value = binding.options.includes(candidate) ? candidate : "";
    if (value) binding.change(value);
  };
  return createPortal(
    <div className="raw-preview">
      {Object.keys(tables).length > 1 && (
        <select
          aria-label="预览输入来源"
          value={selected || Object.keys(tables)[0]}
          onChange={(e) => select(e.target.value)}
        >
          {Object.entries(tables).map(([k, v]) => (
            <option key={k} value={k}>
              {v.prefix || v.path.split(/[\\/]/).pop()}
            </option>
          ))}
        </select>
      )}
      <strong>{entry.path.split(/[\\/]/).pop()}</strong>
      <div className="preview-controls">
        <label>
          工作表
          <select
            aria-label="原表工作表"
            value={entry.sheet || t?.sheet || ""}
            onChange={(e) => entry.onSheet(e.target.value)}
          >
            <option value="">请选择…</option>
            {t?.sheets.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          表头行
          <input
            aria-label="原表表头行"
            type="number"
            min={1}
            value={entry.header}
            onChange={(e) => entry.onHeader(e.target.value)}
          />
        </label>
      </div>
      <p>
        {t?.row_count ?? "—"} 条数据 × {t?.columns.length ?? "—"} 列 ·
        仅预览每页 50 行，正式校验读取全文件。
      </p>
      {binding && (
        <p className="binding-active">
          已激活：{binding.label}。点击对应表头绑定；重复列名按位置区分。
        </p>
      )}
      {(entry.error || error) && <p role="alert">{entry.error || error}</p>}
      {t?.needs_sheet && (
        <p>请选择有效工作表。保留的旧工作表／字段映射需要明确修正。</p>
      )}
      <div className="raw-table-scroll">
        <table aria-label="输入原表">
          <thead>
            <tr>
              <th>原始行</th>
              {t?.columns.map((name, i) => {
                const bound = bindings.filter(
                  (b) =>
                    b.selected.includes(name) ||
                    b.selected.includes(options[i]),
                );
                return (
                  <th key={i} className={bound.length ? "bound-column" : ""}>
                    <button onClick={() => choose(i)}>{name}</button>
                    {bound.map((b) => (
                      <small key={b.label}>{b.label}</small>
                    ))}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {(t?.original_rows || t?.rows || []).map(([n, row]) => (
              <tr key={n}>
                <th>
                  <button
                    title="用此行作表头"
                    onClick={() => entry.onHeader(String(n))}
                  >
                    {n}
                  </button>
                </th>
                {(t?.columns || []).map((_, i) => (
                  <td key={i}>{row[i] == null ? "" : String(row[i])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="preview-controls">
        <button disabled={!page} onClick={() => setPage((n) => n - 1)}>
          上一页
        </button>
        <span>第 {page + 1} 页</span>
        <button
          disabled={
            !t || (page + 1) * 50 >= (t.original_row_count || t.row_count)
          }
          onClick={() => setPage((n) => n + 1)}
        >
          下一页
        </button>
      </div>
    </div>,
    target,
  );
}

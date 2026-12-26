import { useEffect, useId, useRef, useState } from "react";
import {
  usePreviewContext,
  useColumnBinding,
  columnOptions,
} from "./TablePreviewContext";
import { api } from "./api";
import type { BatchParam } from "./batchTypes";
import GenericPlotForm from "./GenericPlotForm";

export type CustomModule = {
  key: string;
  label: string;
  kind: string;
  group: string;
  description: string;
  runner: string;
  inputs: { key: string; label: string; kind: string }[];
  parameters: BatchParam[];
};
export type ModuleValue = {
  inputs: Record<string, string>;
  settings: Record<string, string>;
};
export type CustomCatalog = {
  modules: CustomModule[];
  species: string[];
  connection_modes: Record<string, string>;
  email: string;
  draft: CustomDraft;
  draft_error: string;
};
export type CustomDraft = {
  schema_version: number;
  module: string;
  modules: Record<string, ModuleValue>;
};
type RawTable = {
  sheets: string[];
  sheet?: string;
  needs_sheet: boolean;
  columns: string[];
  rows: [number, unknown[]][];
  row_count: number;
  limited: boolean;
};
type Sample = {
  column: string;
  sample: string;
  group: string;
  order: number | string;
};
type MatrixRules = {
  sheet?: string;
  header_row?: number | string;
  id_column?: string;
  label_column?: string;
  scale?: string;
  case_group?: string;
  control_group?: string;
  samples?: Sample[];
  fc_column?: string;
  p_column?: string;
  fc_scale?: string;
  comparison?: string;
  up_fc?: string;
  down_fc?: string;
  p_threshold?: string;
};
export type ListSpec = {
  column_header?: string;
  path?: string;
  text?: string;
  sheet?: string;
  header_row?: number | string;
  has_header?: boolean;
  column?: number | string;
  source_dir?: string;
  source_dataset?: string;
  mapping_source?: string;
  mapping_dataset?: string;
  conversion?: string;
  conditions?: unknown[];
};
type DavidInputs = {
  set_name?: string;
  background_mode?: string;
  foreground?: ListSpec;
  background?: ListSpec;
  allow_valid_only?: boolean;
  expected_selection_signature?: string;
};
export type CustomCheck = {
  valid: boolean;
  summary: string;
  details?: Record<string, unknown>;
  columns?: string[];
  rows?: unknown[][];
  tables?: RawTable[];
  terms?: Record<string, string>[];
  david?: {
    selection_signature: string;
    issue_count: number;
    background_missing: string[];
    foreground: ListPreview;
    background: ListPreview | null;
  };
};
type ListPreview = {
  identifiers: string[];
  unique_count: number;
  raw_count: number;
  selected_count: number;
  counts: Record<string, number>;
  audit: {
    source_row: string;
    raw_id: string;
    submitted_id: string;
    decision: string;
  }[];
};

export const defaultValue = (m: CustomModule): ModuleValue => ({
  inputs: {},
  settings:
    m.kind === "matrix"
      ? { matrix_source: "自定义文件" }
      : m.kind === "david"
        ? {
            analysis_mode: "custom",
            id_type: "REFSEQ_PROTEIN",
            species: "",
            background_mode: "david",
            ease_threshold: "1.0",
            min_count: "2",
            connection_mode: "system",
          }
        : {},
});
export function TextField({
  label,
  value,
  onChange,
  type = "text",
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  type?: string;
  disabled?: boolean;
}) {
  return (
    <label className="batch-property">
      <span>{label}</span>
      <div>
        <input
          aria-label={label}
          value={value}
          type={type}
          step="any"
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
        />
      </div>
    </label>
  );
}
export function SelectField({
  label,
  value,
  options,
  onChange,
  disabled = false,
  empty = "请选择…",
  optionLabels = {},
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (v: string) => void;
  disabled?: boolean;
  empty?: string;
  optionLabels?: Record<string, string>;
}) {
  const choices = [...new Set(options)];
  const bindingId = useId();
  const isColumn =
    label.includes("列") && !label.includes("列表") && !label.includes("类型");
  const activate = useColumnBinding(
    bindingId,
    { label, options, selected: value ? [value] : [], change: onChange },
    isColumn,
  );
  return (
    <label className="batch-property">
      <span>
        {label}
        {isColumn && (
          <button
            type="button"
            className="bind-column"
            onClick={activate}
            disabled={disabled}
          >
            在原表选取
          </button>
        )}
      </span>
      <div>
        <select
          aria-label={label}
          value={value}
          disabled={disabled}
          onFocus={isColumn ? activate : undefined}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">{empty}</option>
          {value && !choices.includes(value) && (
            <option value={value}>{value}（已保存，请核对）</option>
          )}
          {choices.filter(Boolean).map((v) => (
            <option key={v} value={v}>
              {optionLabels[v] ||
                (
                  {
                    file: "文件",
                    paste: "粘贴",
                    david: "DAVID 默认背景",
                    source: "已有分析全部可比较集合",
                    REFSEQ_PROTEIN: "RefSeq Protein",
                    ENTREZ_GENE_ID: "NCBI GeneID",
                    system: "跟随系统代理",
                    direct: "直接连接",
                    protein: "蛋白组",
                    acetyl: "乙酰化组",
                    true: "是",
                    false: "否",
                  } as Record<string, string>
                )[v] ||
                (v.startsWith("@col:") ? v.replace(/^@col:(\d+):/, "$1: ") : v)}
            </option>
          ))}
        </select>
      </div>
      {isColumn && value && !choices.includes(value) && (
        <p role="alert" className="mapping-invalid">
          已保存的字段不在当前表头中，原选择已保留，请重新绑定。
        </p>
      )}
    </label>
  );
}
export function FileField({
  label,
  value,
  onChange,
  disabled = false,
  kind = "file",
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  kind?: string;
}) {
  const [error, setError] = useState("");
  return (
    <div>
      <label className="batch-property">
        <span>{label}</span>
        <div>
          <input
            aria-label={label}
            value={value}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value)}
          />
          <button
            type="button"
            disabled={disabled}
            aria-label={"选择" + label}
            onClick={() =>
              void api<{ path: string }>("choose", { kind })
                .then((r) => {
                  if (r.path) onChange(r.path);
                  setError("");
                })
                .catch((e) => setError(e.message))
            }
          >
            …
          </button>
        </div>
      </label>
      {error && (
        <p role="alert" className="batch-error">
          {error}
        </p>
      )}
    </div>
  );
}
export function ParameterFields({
  params,
  values,
  onChange,
  disabled = false,
}: {
  params: BatchParam[];
  values: Record<string, string>;
  onChange: (k: string, v: string) => void;
  disabled?: boolean;
}) {
  return (
    <div className="batch-properties">
      {params.map((p) =>
        p.choices?.length ? (
          <SelectField
            key={p.key}
            label={p.label}
            value={values[p.key] ?? p.default}
            options={p.choices}
            onChange={(v) => onChange(p.key, v)}
            disabled={disabled || p.editable === false}
          />
        ) : p.kind === "boolean" ? (
          <SelectField
            key={p.key}
            label={p.label}
            value={values[p.key] ?? p.default}
            options={["true", "false"]}
            onChange={(v) => onChange(p.key, v)}
            disabled={disabled || p.editable === false}
          />
        ) : p.kind === "file" || p.kind === "folder" ? (
          <FileField
            key={p.key}
            label={p.label}
            value={values[p.key] ?? p.default}
            onChange={(v) => onChange(p.key, v)}
            kind={p.kind}
            disabled={disabled || p.editable === false}
          />
        ) : (
          <TextField
            key={p.key}
            label={p.label}
            value={values[p.key] ?? p.default}
            onChange={(v) => onChange(p.key, v)}
            type={
              p.kind === "integer" || p.kind === "number" ? "number" : "text"
            }
            disabled={disabled || p.editable === false}
          />
        ),
      )}
    </div>
  );
}
export function PreviewTable({
  columns,
  rows,
  label = "数据预览",
}: {
  columns: string[];
  rows: unknown[][];
  label?: string;
}) {
  return (
    <div className="custom-table-scroll">
      <table className="batch-small-table" aria-label={label}>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={i}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 50).map((r, i) => (
            <tr key={i}>
              {columns.map((_, j) => (
                <td key={j}>{r[j] == null ? "" : String(r[j])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function rawPreview(t: RawTable, label: string) {
  return (
    <>
      <p className="batch-note">
        {t.row_count} 行，展示前 {Math.min(50, t.row_count)}{" "}
        行；完整校验在“检查与预览”执行。
      </p>
      <PreviewTable
        label={label}
        columns={["原始行", ...t.columns]}
        rows={t.rows.map(([n, row]) => [n, ...row])}
      />
    </>
  );
}
const pendingTables = new Map<string, Promise<RawTable>>();
function readPreviewTable(spec: {
  path: string;
  sheet: string;
  header_row: number | string;
  has_header: boolean;
}) {
  const key = JSON.stringify({ ...spec, header_row: String(spec.header_row) });
  const current = pendingTables.get(key);
  if (current) return current;
  const request = api<RawTable>("custom/table", spec);
  pendingTables.set(key, request);
  const clear = () => {
    if (pendingTables.get(key) === request) pendingTables.delete(key);
  };
  void request.then(clear, clear);
  return request;
}
export function useTable(
  path: string,
  sheet: string,
  header: number | string,
  hasHeader = true,
) {
  const [table, setTable] = useState<RawTable | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let live = true;
    setTable(null);
    setError("");
    if (!path) return;
    const timer = setTimeout(() => {
      setLoading(true);
      void readPreviewTable({
        path,
        sheet,
        header_row: header,
        has_header: hasHeader,
      })
        .then((r) => {
          if (live) setTable(r);
        })
        .catch((e) => {
          if (live) setError(e.message);
        })
        .finally(() => {
          if (live) setLoading(false);
        });
    }, 300);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [path, sheet, header, hasHeader]);
  return { table, error, loading };
}
export function TableFields({
  path,
  sheet,
  header,
  onSheet,
  onHeader,
  disabled,
  hasHeader = true,
  prefix = "",
}: {
  path: string;
  sheet: string;
  header: number | string;
  onSheet: (v: string) => void;
  onHeader: (v: string) => void;
  disabled: boolean;
  hasHeader?: boolean;
  prefix?: string;
}) {
  const state = useTable(path, sheet, header, hasHeader);
  const preview = usePreviewContext();
  const latest = useRef({ onSheet, onHeader });
  latest.current = { onSheet, onHeader };
  const slot = useId();
  useEffect(() => {
    preview?.publish(slot, {
      path,
      sheet,
      header,
      hasHeader,
      prefix,
      table: state.table,
      error: state.error,
      onSheet: (v) => latest.current.onSheet(v),
      onHeader: (v) => latest.current.onHeader(v),
    });
  }, [
    preview?.publish,
    slot,
    path,
    sheet,
    header,
    hasHeader,
    prefix,
    state.table,
    state.error,
  ]);
  useEffect(() => () => preview?.publish(slot, null), [preview?.publish, slot]);
  return (
    <>
      <div className="batch-properties">
        <SelectField
          label={prefix + "工作表"}
          value={sheet}
          options={state.table?.sheets || []}
          onChange={onSheet}
          disabled={disabled}
        />
        <TextField
          label={prefix + (hasHeader ? "表头行" : "数据起始行")}
          value={String(header)}
          onChange={onHeader}
          type="number"
          disabled={disabled}
        />
      </div>
      {state.loading && <p className="batch-note">正在读取表格…</p>}
      {state.error && (
        <p className="batch-error" role="alert">
          {state.error}
        </p>
      )}
      {state.table?.needs_sheet && (
        <p className="batch-note">此文件有多个工作表，请明确选择。</p>
      )}
      {!preview &&
        state.table &&
        !state.table.needs_sheet &&
        rawPreview(state.table, prefix + "原表预览")}
    </>
  );
}
export function parseObject<T extends object>(
  raw: string | undefined,
): { data: T; error: string } {
  try {
    const data = JSON.parse(raw || "{}");
    if (!data || typeof data !== "object" || Array.isArray(data))
      throw Error("需要字段配置");
    return { data, error: "" };
  } catch {
    return {
      data: {} as T,
      error: "已有导入设置无法转换为表单，原值已保留。请重新配置此导入设置。",
    };
  }
}
function MappingError({
  message,
  onRepair,
  disabled,
}: {
  message: string;
  onRepair: () => void;
  disabled: boolean;
}) {
  return (
    <div className="batch-error" role="alert">
      {message}
      <button disabled={disabled} type="button" onClick={onRepair}>
        重新配置此导入设置
      </button>
    </div>
  );
}

function MatrixForm({
  path,
  rules,
  onChange,
  disabled,
}: {
  path: string;
  rules: MatrixRules;
  onChange: (r: MatrixRules) => void;
  disabled: boolean;
}) {
  const r = rules;
  const set = (patch: Partial<MatrixRules>) => onChange({ ...r, ...patch });
  const state = useTable(path, r.sheet || "", r.header_row || 1);
  const columns = columnOptions(state.table?.columns || []);
  const samples =
    r.samples ||
    Array.from({ length: 6 }, (_, i) => ({
      column: "",
      sample: "",
      group: "",
      order: i + 1,
    }));
  const bad = Object.keys(r).filter(
    (k) =>
      ![
        "sheet",
        "header_row",
        "id_column",
        "label_column",
        "scale",
        "case_group",
        "control_group",
        "samples",
        "fc_column",
        "p_column",
        "fc_scale",
        "comparison",
        "up_fc",
        "down_fc",
        "p_threshold",
      ].includes(k),
  );
  return (
    <>
      <TableFields
        path={path}
        sheet={r.sheet || ""}
        header={r.header_row || 1}
        onSheet={(v) => set({ sheet: v })}
        onHeader={(v) => set({ header_row: v })}
        disabled={disabled}
      />
      {bad.length > 0 && (
        <MappingError
          disabled={disabled}
          message={"无法呈现的旧字段：" + bad.join("、") + "。有效字段已保留。"}
          onRepair={() =>
            onChange(
              Object.fromEntries(
                Object.entries(r).filter(([k]) => !bad.includes(k)),
              ),
            )
          }
        />
      )}
      <div className="batch-properties">
        <SelectField
          label="特征编号列"
          value={r.id_column || ""}
          options={columns}
          onChange={(v) => set({ id_column: v })}
          disabled={disabled}
        />
        <SelectField
          label="标签列"
          value={r.label_column || ""}
          options={columns}
          empty="沿用编号"
          onChange={(v) => set({ label_column: v })}
          disabled={disabled}
        />
        <SelectField
          label="矩阵尺度"
          value={r.scale || ""}
          options={["原始强度", "归一化强度", "log2值"]}
          onChange={(v) => set({ scale: v })}
          disabled={disabled}
        />
        <TextField
          label="实验组名称"
          value={r.case_group || ""}
          onChange={(v) => set({ case_group: v })}
          disabled={disabled}
        />
        <TextField
          label="对照组名称"
          value={r.control_group || ""}
          onChange={(v) => set({ control_group: v })}
          disabled={disabled}
        />
      </div>
      <div className="custom-table-scroll">
        <table className="batch-small-table" aria-label="自定义矩阵样本分组">
          <thead>
            <tr>
              <th>样本列</th>
              <th>样本名称</th>
              <th>分组</th>
              <th>绘图顺序</th>
            </tr>
          </thead>
          <tbody>
            {samples.map((s, i) => {
              const edit = (patch: Partial<Sample>) =>
                set({
                  samples: samples.map((x, j) =>
                    j === i ? { ...x, ...patch } : x,
                  ),
                });
              return (
                <tr key={i}>
                  <td>
                    <SelectField
                      label={"样本列 " + (i + 1)}
                      value={s.column}
                      options={columns}
                      onChange={(v) =>
                        edit({ column: v, sample: s.sample || v })
                      }
                      disabled={disabled}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={"样本名称 " + (i + 1)}
                      value={s.sample}
                      disabled={disabled}
                      onChange={(e) => edit({ sample: e.target.value })}
                    />
                  </td>
                  <td>
                    <SelectField
                      label={"样本分组 " + (i + 1)}
                      value={s.group}
                      options={[r.case_group || "", r.control_group || ""]}
                      onChange={(v) => edit({ group: v })}
                      disabled={disabled}
                    />
                  </td>
                  <td>
                    <SelectField
                      label={"绘图顺序 " + (i + 1)}
                      value={String(s.order)}
                      options={["1", "2", "3", "4", "5", "6"]}
                      onChange={(v) => edit({ order: v })}
                      disabled={disabled}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
function DifferenceFields({
  r,
  onChange,
  columns,
  disabled,
}: {
  r: MatrixRules;
  onChange: (r: MatrixRules) => void;
  columns: string[];
  disabled: boolean;
}) {
  const set = (p: Partial<MatrixRules>) => onChange({ ...r, ...p });
  return (
    <div className="batch-properties">
      <SelectField
        label="FC 列"
        value={r.fc_column || ""}
        options={columns}
        onChange={(v) => set({ fc_column: v })}
        disabled={disabled}
      />
      <SelectField
        label="P 值列"
        value={r.p_column || ""}
        options={columns}
        onChange={(v) => set({ p_column: v })}
        disabled={disabled}
      />
      <SelectField
        label="FC 尺度"
        value={r.fc_scale || ""}
        options={["FC", "log2FC"]}
        onChange={(v) => set({ fc_scale: v })}
        disabled={disabled}
      />
      <SelectField
        label="输入 FC 比较方向"
        value={r.comparison || ""}
        options={
          r.case_group && r.control_group
            ? [
                r.case_group + "/" + r.control_group,
                r.control_group + "/" + r.case_group,
              ]
            : []
        }
        onChange={(v) => set({ comparison: v })}
        disabled={disabled}
      />
      {(["up_fc", "down_fc", "p_threshold"] as const).map((k, i) => (
        <TextField
          key={k}
          label={["上调 FC 阈值", "下调 FC 阈值", "P 值阈值"][i]}
          value={r[k] || ["1.5", "0.667", "0.05"][i]}
          type="number"
          onChange={(v) => set({ [k]: v })}
          disabled={disabled}
        />
      ))}
    </div>
  );
}
function MatrixInput({
  module,
  value,
  onChange,
  disabled,
}: {
  module: CustomModule;
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
}) {
  const raw = value.settings.matrix_import;
  const parsed = parseObject<MatrixRules>(raw);
  const r = parsed.data;
  const field = module.key.split("_", 1)[0] + "_matrix_file";
  const path = value.inputs[field] || "";
  const state = useTable(path, r.sheet || "", r.header_row || 1);
  const save = (r: MatrixRules) =>
    onChange({
      ...value,
      settings: { ...value.settings, matrix_import: JSON.stringify(r) },
    });
  return (
    <>
      <FileField
        label="矩阵文件"
        value={path}
        onChange={(v) =>
          onChange({ ...value, inputs: { ...value.inputs, [field]: v } })
        }
        disabled={disabled}
      />
      {parsed.error ? (
        <MappingError
          message={parsed.error}
          onRepair={() => save({})}
          disabled={disabled}
        />
      ) : (
        <>
          <MatrixForm
            path={path}
            rules={r}
            onChange={save}
            disabled={disabled}
          />
          {module.key.includes("heatmap_") && (
            <DifferenceFields
              r={r}
              onChange={save}
              columns={(state.table?.columns || []).map((c) =>
                c.split(": ").slice(1).join(": "),
              )}
              disabled={disabled}
            />
          )}
          <p className="batch-note">
            两组各 3 个样本。PCA、Pearson、RSD
            使用非负线性强度；热图沿用输入尺度和原有 FC/P 筛选。
          </p>
        </>
      )}
    </>
  );
}
function VolcanoInput({
  module,
  value,
  onChange,
  disabled,
  batch = false,
}: {
  module: CustomModule;
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
  batch?: boolean;
}) {
  const s = value.settings;
  const field = module.key === "volcano" ? "preprocess_dir" : "acetyl_dir";
  const path = value.inputs[field] || "";
  const state = useTable(path, s.input_sheet || "", s.header_row || 1);
  const columns = columnOptions(state.table?.columns || []);
  const set = (k: string, v: string) =>
    onChange({ ...value, settings: { ...s, [k]: v } });
  const [sourceMode, setSourceMode] = useState(
    batch && !/\.(xlsx|csv|tsv|txt)$/i.test(path)
      ? "本软件分析结果"
      : "自定义文件",
  );
  return (
    <>
      {batch && (
        <SelectField
          label="火山图输入来源"
          value={sourceMode}
          options={["本软件分析结果", "自定义文件"]}
          onChange={setSourceMode}
          disabled={disabled}
        />
      )}
      <FileField
        kind={sourceMode === "本软件分析结果" ? "folder" : "file"}
        label={sourceMode === "本软件分析结果" ? "本图结果目录" : "FC/P 表文件"}
        value={path}
        onChange={(v) =>
          onChange({ ...value, inputs: { ...value.inputs, [field]: v } })
        }
        disabled={disabled}
      />
      <TableFields
        path={path}
        sheet={s.input_sheet || ""}
        header={s.header_row || 1}
        onSheet={(v) => set("input_sheet", v)}
        onHeader={(v) => set("header_row", v)}
        disabled={disabled}
      />
      <div className="batch-properties">
        {[
          ["id_column", "编号列"],
          ["gene_column", "标签列"],
          ["fc_column", "FC 列"],
          ["p_column", "P 值列"],
        ].map(([k, l]) => (
          <SelectField
            key={k}
            label={l}
            value={s[k] || ""}
            options={columns}
            onChange={(v) => set(k, v)}
            disabled={disabled}
            empty={
              k === "id_column" || k === "gene_column"
                ? "沿用原识别规则"
                : "请选择…"
            }
          />
        ))}
        <SelectField
          label="FC 尺度"
          value={s.fc_scale || "自动"}
          options={["自动", "FC", "log2FC"]}
          onChange={(v) => set("fc_scale", v)}
          disabled={disabled}
        />
        <SelectField
          label="输入 FC 比较方向"
          value={s.fc_comparison || "实验组/对照组"}
          options={["实验组/对照组", "对照组/实验组"]}
          onChange={(v) => set("fc_comparison", v)}
          disabled={disabled}
        />
      </div>
    </>
  );
}
export function ListInput({
  label,
  spec,
  onChange,
  disabled,
  fileOnly = false,
}: {
  label: string;
  spec: ListSpec;
  onChange: (v: ListSpec) => void;
  disabled: boolean;
  fileOnly?: boolean;
}) {
  const state = useTable(
    spec.path || "",
    spec.sheet || "",
    spec.header_row || 1,
    spec.has_header !== false,
  );
  const [mode, setMode] = useState(spec.text && !spec.path ? "paste" : "file");
  const guarded = {
    ...spec,
    column_header:
      spec.column_header ||
      (typeof spec.column === "number"
        ? state.table?.columns[spec.column]
        : ""),
  };
  const invalid =
    (spec.conversion && spec.conversion !== "direct") ||
    !!spec.conditions?.length;
  return (
    <fieldset className="custom-section">
      <legend>{label}</legend>
      {invalid && (
        <MappingError
          disabled={disabled}
          message="旧编号转换或条件筛选已移除，须明确移除该旧规则并重新检查；编号列表及其他规则保留。"
          onRepair={() => {
            const copy = { ...spec };
            copy.conversion = "direct";
            copy.conditions = [];
            onChange(copy);
          }}
        />
      )}
      {!fileOnly && (
        <SelectField
          label={label + "输入方式"}
          value={mode}
          options={["file", "paste"]}
          onChange={(v) => {
            setMode(v);
            onChange(
              v === "paste" ? { ...spec, path: "" } : { ...spec, text: "" },
            );
          }}
          disabled={disabled}
        />
      )}
      {!fileOnly && mode === "paste" ? (
        <label className="custom-paste">
          <span>{label}编号列表</span>
          <textarea
            aria-label={label + "编号列表"}
            disabled={disabled}
            rows={5}
            value={spec.text || ""}
            onChange={(e) =>
              onChange({ ...spec, path: "", text: e.target.value })
            }
          />
        </label>
      ) : (
        <>
          <FileField
            label={label + "文件"}
            value={spec.path || ""}
            onChange={(v) => onChange({ ...guarded, path: v, text: "" })}
            disabled={disabled}
          />
          <label className="batch-note">
            <input
              type="checkbox"
              checked={spec.has_header !== false}
              disabled={disabled}
              onChange={(e) =>
                onChange({ ...guarded, has_header: e.target.checked })
              }
            />
            包含表头
          </label>
          <TableFields
            path={spec.path || ""}
            sheet={spec.sheet || ""}
            header={spec.header_row || 1}
            hasHeader={spec.has_header !== false}
            onSheet={(v) => onChange({ ...guarded, sheet: v })}
            onHeader={(v) => onChange({ ...guarded, header_row: v })}
            disabled={disabled}
            prefix={label}
          />
          <SelectField
            label={label + "编号列"}
            value={
              spec.column_header ||
              (typeof spec.column === "number"
                ? state.table?.columns[spec.column] || String(spec.column + 1)
                : spec.column || "")
            }
            options={state.table?.columns || []}
            onChange={(v) =>
              onChange({
                ...spec,
                column: v ? state.table?.columns.indexOf(v) : undefined,
                column_header: v,
              })
            }
            disabled={disabled}
          />
        </>
      )}
    </fieldset>
  );
}
function DavidInput({
  value,
  onChange,
  disabled,
  species,
}: {
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
  species: string[];
}) {
  const parsed = parseObject<DavidInputs>(value.inputs.gene_set_inputs);
  const rules = parseObject<DavidInputs>(value.settings.custom_rules);
  const r = {
    ...rules.data,
    ...parsed.data,
    foreground: {
      ...rules.data.foreground,
      ...parsed.data.foreground,
      ...(value.inputs.foreground_file
        ? { path: value.inputs.foreground_file, text: "" }
        : {}),
    },
    background: {
      ...rules.data.background,
      ...parsed.data.background,
      ...(value.inputs.background_file
        ? { path: value.inputs.background_file, text: "" }
        : {}),
    },
  };
  const s = value.settings;
  const set = (k: string, v: string) =>
    onChange({ ...value, settings: { ...s, [k]: v } });
  const save = (p: Partial<DavidInputs>) =>
    onChange({
      ...value,
      inputs: {
        ...value.inputs,
        foreground_file: "",
        background_file: "",
        gene_set_inputs: JSON.stringify({
          ...r,
          ...p,
          expected_selection_signature: undefined,
        }),
      },
    });
  if (parsed.error || rules.error)
    return (
      <MappingError
        message={parsed.error || rules.error}
        disabled={disabled}
        onRepair={() =>
          onChange({
            ...value,
            inputs: { ...value.inputs, gene_set_inputs: "" },
            settings: { ...s, custom_rules: "{}" },
          })
        }
      />
    );
  return (
    <>
      <div className="batch-properties">
        <TextField
          label="集合名称"
          value={value.inputs.gene_set_name || r.set_name || ""}
          onChange={(v) =>
            onChange({
              ...value,
              inputs: { ...value.inputs, gene_set_name: v },
            })
          }
          disabled={disabled}
        />
        <SelectField
          label="物种"
          value={s.species || ""}
          options={species}
          onChange={(v) => set("species", v)}
          disabled={disabled}
        />
        <SelectField
          label="提交编号类型"
          value={s.id_type || ""}
          options={["REFSEQ_PROTEIN", "ENTREZ_GENE_ID"]}
          onChange={(v) => set("id_type", v)}
          disabled={disabled}
        />
        <SelectField
          label="背景方式"
          value={r.background_mode || s.background_mode || "david"}
          options={["david", "file", "source"]}
          onChange={(v) => save({ background_mode: v })}
          disabled={disabled}
        />
        <SelectField
          label="连接方式"
          value={s.connection_mode || "system"}
          options={["system", "direct"]}
          onChange={(v) => set("connection_mode", v)}
          disabled={disabled}
        />
        <TextField
          label="EASE 阈值"
          value={s.ease_threshold || "1.0"}
          type="number"
          onChange={(v) => set("ease_threshold", v)}
          disabled={disabled}
        />
        <TextField
          label="最少基因数"
          value={s.min_count || "2"}
          type="number"
          onChange={(v) => set("min_count", v)}
          disabled={disabled}
        />
      </div>
      <ListInput
        label="前景"
        spec={{
          ...r.foreground,
          ...(value.inputs.foreground_file
            ? { path: value.inputs.foreground_file, text: "" }
            : {}),
        }}
        onChange={(v) => save({ foreground: v })}
        disabled={disabled}
      />
      {(r.background_mode || s.background_mode) === "file" && (
        <ListInput
          label="背景"
          spec={{
            ...r.background,
            ...(value.inputs.background_file
              ? { path: value.inputs.background_file, text: "" }
              : {}),
          }}
          onChange={(v) => save({ background: v })}
          disabled={disabled}
        />
      )}
      {(r.background_mode || s.background_mode) === "source" && (
        <>
          <FileField
            label="背景分析结果目录"
            value={r.background.source_dir || r.background.mapping_source || ""}
            kind="folder"
            onChange={(v) =>
              save({ background: { ...r.background, source_dir: v } })
            }
            disabled={disabled}
          />
          <SelectField
            label="背景组学"
            value={
              r.background.source_dataset ||
              r.background.mapping_dataset ||
              "protein"
            }
            options={["protein", "acetyl"]}
            onChange={(v) =>
              save({ background: { ...r.background, source_dataset: v } })
            }
            disabled={disabled}
          />
        </>
      )}
      <label className="batch-note">
        <input
          type="checkbox"
          checked={!!r.allow_valid_only}
          disabled={disabled}
          onChange={(e) => save({ allow_valid_only: e.target.checked })}
        />
        仅使用可确定的有效条目（须先核对问题和实际列表）
      </label>
      <p className="batch-note">
        david：DAVID
        默认背景；file：独立背景文件／粘贴；source：已有分析全部可比较集合。RefSeq
        Protein 或 NCBI GeneID；不提供编号转换或额外筛选。
      </p>
    </>
  );
}
function VennInput({
  value,
  onChange,
  disabled,
}: {
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
}) {
  return (
    <>
      {(["a", "b"] as const).map((role, i) => {
        const field = i ? "external_file_2" : "external_file";
        const s = value.settings;
        const path = value.inputs[field] || "";
        const sheet =
          s["sheet_" + role] ?? (i ? "Site_quant Normalized" : "Protein_quant");
        const header = s["header_row_" + role] ?? (i ? "2" : "1");
        return (
          <VennTable
            key={role}
            path={path}
            sheet={sheet}
            header={header}
            column={s["column_" + role] || "Protein accession"}
            prefix={i ? "第二表" : "第一表"}
            disabled={disabled}
            onPath={(v) =>
              onChange({ ...value, inputs: { ...value.inputs, [field]: v } })
            }
            onSetting={(k, v) =>
              onChange({ ...value, settings: { ...s, [k + "_" + role]: v } })
            }
          />
        );
      })}
    </>
  );
}
function VennTable({
  path,
  sheet,
  header,
  column,
  prefix,
  disabled,
  onPath,
  onSetting,
}: {
  path: string;
  sheet: string;
  header: string;
  column: string;
  prefix: string;
  disabled: boolean;
  onPath: (v: string) => void;
  onSetting: (k: string, v: string) => void;
}) {
  const state = useTable(path, sheet, header);
  return (
    <fieldset className="custom-section">
      <legend>{prefix}</legend>
      <FileField
        label={prefix + "文件"}
        value={path}
        onChange={onPath}
        disabled={disabled}
      />
      <TableFields
        path={path}
        sheet={sheet}
        header={header}
        onSheet={(v) => onSetting("sheet", v)}
        onHeader={(v) => onSetting("header_row", v)}
        prefix={prefix}
        disabled={disabled}
      />
      <SelectField
        label={prefix + "编号列"}
        value={column}
        options={(state.table?.columns || []).map((c) =>
          c.split(": ").slice(1).join(": "),
        )}
        onChange={(v) => onSetting("column", v)}
        disabled={disabled}
      />
    </fieldset>
  );
}
function EnrichmentInput({
  module,
  value,
  onChange,
  disabled,
}: {
  module: CustomModule;
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
}) {
  const s = value.settings;
  const path = value.inputs.enrichment_path || "";
  const state = useTable(path, s.input_sheet || "", 1);
  return (
    <>
      <FileField
        label="富集表文件"
        value={path}
        onChange={(v) =>
          onChange({
            ...value,
            inputs: { ...value.inputs, enrichment_path: v },
          })
        }
        disabled={disabled}
      />
      {module.key === "go_bubble" && (
        <FileField
          label="GO 分类表目录"
          value={path}
          kind="folder"
          onChange={(v) =>
            onChange({
              ...value,
              inputs: { ...value.inputs, enrichment_path: v },
            })
          }
          disabled={disabled}
        />
      )}
      <SelectField
        label="富集表工作表"
        value={s.input_sheet || ""}
        options={state.table?.sheets || []}
        empty="沿用原分类表读取规则"
        onChange={(v) =>
          onChange({ ...value, settings: { ...s, input_sheet: v } })
        }
        disabled={disabled}
      />
      <p className="batch-note">
        沿用 DAVID Chart 标准列，表头在前 25 行自动识别；双表工作簿的工作表与
        Up/Down 方向必须一致。检查后可在通路表勾选稳定 ID。
      </p>
    </>
  );
}

export default function CustomInputForm({
  module,
  value,
  onChange,
  disabled = false,
  species = [],
  batch = false,
}: {
  module: CustomModule;
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled?: boolean;
  species?: string[];
  batch?: boolean;
}) {
  if (module.kind === "generic")
    return (
      <GenericPlotForm
        module={module}
        value={value}
        onChange={onChange}
        disabled={disabled}
      />
    );
  const s = value.settings;
  const set = (k: string, v: string) =>
    onChange({ ...value, settings: { ...s, [k]: v } });
  let hidden = ["matrix_source", "matrix_import", "custom_rules"];
  if (s.matrix_source === "自定义文件") hidden.push("qc_level");
  if (module.kind === "volcano")
    hidden.push(
      "input_sheet",
      "header_row",
      "gene_column",
      "id_column",
      "fc_column",
      "p_column",
      "fc_scale",
      "fc_comparison",
    );
  if (module.kind === "external_pair")
    hidden.push(
      "sheet_a",
      "sheet_b",
      "header_row_a",
      "header_row_b",
      "column_a",
      "column_b",
    );
  if (module.kind === "enrichment") hidden.push("input_sheet", "term_ids");
  const unknown = Object.keys(s).filter(
    (k) =>
      !module.parameters.some((p) => p.key === k) && module.kind !== "david",
  );
  return (
    <div className="custom-input-form">
      <p className="batch-note">{module.description}</p>
      {unknown.length > 0 && (
        <div role="alert" className="batch-error">
          无法呈现的旧参数已保留：{unknown.join("、")}
          。请逐项移除或在原版本核对。
          {unknown.map((k) => (
            <button
              disabled={disabled}
              key={k}
              onClick={() => {
                const next = { ...s };
                delete next[k];
                onChange({ ...value, settings: next });
              }}
            >
              移除 {k}
            </button>
          ))}
        </div>
      )}
      {module.kind === "matrix" && batch && (
        <SelectField
          label="矩阵输入来源"
          value={s.matrix_source || "本软件分析结果"}
          options={["本软件分析结果", "自定义文件"]}
          onChange={(v) => set("matrix_source", v)}
          disabled={disabled}
        />
      )}
      {module.kind === "matrix" &&
      (!batch || s.matrix_source === "自定义文件") ? (
        <MatrixInput
          module={module}
          value={value}
          onChange={onChange}
          disabled={disabled}
        />
      ) : module.kind === "matrix" ? (
        <FileField
          label="本图结果目录"
          value={
            value.inputs[
              module.key.startsWith("protein_")
                ? "preprocess_dir"
                : "acetyl_dir"
            ] || ""
          }
          kind="folder"
          onChange={(v) =>
            onChange({
              ...value,
              inputs: {
                ...value.inputs,
                [module.key.startsWith("protein_")
                  ? "preprocess_dir"
                  : "acetyl_dir"]: v,
              },
            })
          }
          disabled={disabled}
        />
      ) : module.kind === "volcano" ? (
        <VolcanoInput
          module={module}
          value={value}
          onChange={onChange}
          disabled={disabled}
          batch={batch}
        />
      ) : module.kind === "david" ? (
        <DavidInput
          value={value}
          onChange={onChange}
          disabled={disabled}
          species={species}
        />
      ) : module.kind === "external_pair" ? (
        <VennInput value={value} onChange={onChange} disabled={disabled} />
      ) : module.kind === "enrichment" ? (
        <EnrichmentInput
          module={module}
          value={value}
          onChange={onChange}
          disabled={disabled}
        />
      ) : (
        <>
          {module.inputs.map((f) => (
            <FileField
              key={f.key}
              label={f.label}
              value={value.inputs[f.key] || ""}
              kind={f.kind}
              onChange={(v) =>
                onChange({ ...value, inputs: { ...value.inputs, [f.key]: v } })
              }
              disabled={disabled}
            />
          ))}
          <p className="batch-note">
            该模块使用原有固定格式，不提供未实现的任意列映射。检查会预览表格，执行时运行原完整校验。
          </p>
        </>
      )}
      {module.kind !== "david" && (
        <details className="custom-parameters" open>
          <summary>绘图参数</summary>
          <ParameterFields
            params={module.parameters.filter((p) => !hidden.includes(p.key))}
            values={s}
            onChange={set}
            disabled={disabled}
          />
        </details>
      )}
    </div>
  );
}
export function CheckView({
  result,
  onTerms,
  selectedTerms = "",
}: {
  result: CustomCheck;
  onTerms?: (v: string) => void;
  selectedTerms?: string;
}) {
  const [search, setSearch] = useState("");
  const selected = new Set(selectedTerms.split(/[,;\s]+/).filter(Boolean));
  return (
    <section className="custom-check" aria-label="检查和预览">
      <p role="status" className={result.valid ? "batch-note" : "batch-error"}>
        {result.summary}
      </p>
      {result.columns && result.rows && (
        <PreviewTable columns={result.columns} rows={result.rows} />
      )}
      {result.details && (
        <dl className="custom-details">
          {Object.entries(result.details)
            .filter(([, v]) => typeof v !== "object")
            .map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{String(v ?? "")}</dd>
              </div>
            ))}
        </dl>
      )}
      {result.tables?.map((t, i) => (
        <div key={i}>
          {t.needs_sheet ? (
            <p className="batch-note">
              工作表：{t.sheets.join("、")}；使用原固定读取规则。
            </p>
          ) : (
            rawPreview(t, "专项输入预览 " + (i + 1))
          )}
        </div>
      ))}
      {result.david && (
        <>
          {(["foreground", "background"] as const).map((role) => {
            const p = result.david![role];
            return p ? (
              <fieldset key={role} className="custom-section">
                <legend>
                  {role === "foreground" ? "实际前景" : "实际背景"}
                </legend>
                <p>
                  导入 {p.raw_count}；选取 {p.selected_count}；去重后{" "}
                  {p.unique_count}；
                  {Object.entries(p.counts)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join("；")}
                </p>
                <textarea
                  aria-label={
                    role === "foreground"
                      ? "实际提交前景列表"
                      : "实际提交背景列表"
                  }
                  readOnly
                  rows={7}
                  value={p.identifiers.join("\n")}
                />
                <PreviewTable
                  label={role + "编号审计"}
                  columns={["原始行", "原编号", "提交编号", "处理结果"]}
                  rows={p.audit
                    .slice(0, 50)
                    .map((r) => [
                      r.source_row,
                      r.raw_id,
                      r.submitted_id,
                      r.decision,
                    ])}
                />
              </fieldset>
            ) : null;
          })}
          {result.david.background_missing.length > 0 && (
            <p role="alert">
              背景缺项：{result.david.background_missing.join("、")}
            </p>
          )}
        </>
      )}
      {result.terms && onTerms && (
        <>
          <TextField label="搜索通路" value={search} onChange={setSearch} />
          <div className="custom-table-scroll">
            <table className="batch-small-table" aria-label="通路选择">
              <thead>
                <tr>
                  <th>选择</th>
                  <th>分类</th>
                  <th>ID</th>
                  <th>通路名称</th>
                </tr>
              </thead>
              <tbody>
                {result.terms
                  .filter((r) =>
                    (r.term_id + " " + r.term_name)
                      .toLowerCase()
                      .includes(search.toLowerCase()),
                  )
                  .map((r, i) => (
                    <tr key={i}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={"选择通路 " + r.term_id}
                          checked={selected.has(r.term_id)}
                          onChange={(e) => {
                            if (e.target.checked) selected.add(r.term_id);
                            else selected.delete(r.term_id);
                            onTerms([...selected].join(","));
                          }}
                        />
                      </td>
                      <td>{r.category}</td>
                      <td>{r.term_id}</td>
                      <td>{r.term_name}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          <p className="batch-note">
            已选择：{selectedTerms || "无"}。仅在“指定通路
            ID”模式中使用，不自动改变选图模式。
          </p>
        </>
      )}
    </section>
  );
}

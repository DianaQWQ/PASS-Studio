import {
  FileField,
  ParameterFields,
  SelectField,
  TableFields,
  TextField,
  useTable,
} from "./CustomInputForm";
import type { CustomModule, ModuleValue } from "./CustomInputForm";
import { columnOptions, useColumnBinding } from "./TablePreviewContext";

type Sample = {
  column: string;
  sample: string;
  group: string;
  order: number | string;
};
const matrixKeys = new Set([
  "generic_pca",
  "generic_pearson",
  "generic_rsd",
  "generic_heatmap",
  "generic_mean_heatmap",
]);
const styleKeys = new Set([
  "title",
  "width_in",
  "height_in",
  "dpi",
  "font_size",
  "ellipse_level",
  "up_color",
  "down_color",
  "unchanged_color",
  "point_size",
  "point_alpha",
  "label_top_each",
  "font_family",
  "legend_position",
]);

function TableInput({
  value,
  onChange,
  disabled,
  role = "",
}: {
  value: ModuleValue;
  onChange: (v: ModuleValue) => void;
  disabled: boolean;
  role?: string;
}) {
  const s = value.settings,
    field = role === "b" ? "external_file_2" : "external_file";
  const sheetKey = role ? "sheet_" + role : "input_sheet",
    headerKey = role ? "header_row_" + role : "header_row";
  const set = (k: string, v: string) =>
    onChange({ ...value, settings: { ...s, [k]: v } });
  const { table } = useTable(
    value.inputs[field] || "",
    s[sheetKey] || "",
    s[headerKey] || "1",
  );
  const columns = table?.needs_sheet ? [] : columnOptions(table?.columns || []);
  const prefix = role ? "集合 " + role.toUpperCase() + " " : "";
  return (
    <section className="custom-section">
      <FileField
        label={prefix + "输入文件"}
        value={value.inputs[field] || ""}
        onChange={(v) =>
          onChange({ ...value, inputs: { ...value.inputs, [field]: v } })
        }
        disabled={disabled}
      />
      <TableFields
        path={value.inputs[field] || ""}
        sheet={s[sheetKey] || ""}
        header={s[headerKey] || "1"}
        onSheet={(v) => set(sheetKey, v)}
        onHeader={(v) => set(headerKey, v)}
        disabled={disabled}
        prefix={prefix}
      />
      {role && (
        <>
          <SelectField
            label={prefix + "编号列"}
            value={s["column_" + role] || ""}
            options={columns}
            onChange={(v) => set("column_" + role, v)}
            disabled={disabled}
          />
          <TextField
            label={prefix + "名称"}
            value={s["label_" + role] ?? "Set " + role.toUpperCase()}
            onChange={(v) => set("label_" + role, v)}
            disabled={disabled}
          />
        </>
      )}
    </section>
  );
}

export default function GenericPlotForm({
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
  const s = value.settings,
    set = (k: string, v: string) =>
      onChange({ ...value, settings: { ...s, [k]: v } });
  const isMatrix = matrixKeys.has(module.key),
    venn = module.key === "generic_venn",
    volcano = module.key === "generic_volcano";
  const { table } = useTable(
    value.inputs.external_file || "",
    s.input_sheet || "",
    s.header_row || "1",
  );
  const columns = table?.needs_sheet ? [] : columnOptions(table?.columns || []);
  let samples: Sample[] = [],
    invalid = "";
  try {
    const raw = JSON.parse(s.samples || "[]");
    if (
      !Array.isArray(raw) ||
      raw.some(
        (x) =>
          !x ||
          typeof x !== "object" ||
          Object.keys(x).some(
            (k) => !["column", "sample", "group", "order"].includes(k),
          ) ||
          ["column", "sample", "group"].some((k) => typeof x[k] !== "string") ||
          !["number", "string"].includes(typeof x.order),
      )
    )
      throw Error();
    samples = raw;
  } catch {
    invalid = "已有样本配置无法转换为表格，原值保留。请明确重建样本配置。";
  }
  const updateSamples = (next: Sample[]) =>
    set("samples", JSON.stringify(next));
  const toggleSample = (c: string) =>
    updateSamples(
      samples.some((x) => x.column === c)
        ? samples.filter((x) => x.column !== c)
        : [
            ...samples,
            { column: c, sample: c, group: "", order: samples.length + 1 },
          ],
    );
  const selectSamples = useColumnBinding(
    "generic-samples",
    {
      label: "样本列（多选）",
      options: columns,
      selected: samples.map((x) => x.column),
      change: toggleSample,
    },
    isMatrix,
  );
  const unknown = Object.keys(s).filter(
    (k) => !module.parameters.some((p) => p.key === k),
  );
  const columnField = (key: string, label: string) => (
    <SelectField
      key={key}
      label={label}
      value={s[key] || ""}
      options={columns}
      onChange={(v) => set(key, v)}
      disabled={disabled}
      empty={["id_column", "label_column"].includes(key) ? "不使用" : "请选择…"}
    />
  );
  return (
    <div className="custom-input-form">
      <p className="batch-note">{module.description}</p>
      {unknown.length > 0 && (
        <p role="alert" className="batch-error">
          无法呈现的原参数已保留：{unknown.join("、")}。
          {unknown.map((k) => (
            <button
              key={k}
              disabled={disabled}
              onClick={() => {
                const next = { ...s };
                delete next[k];
                onChange({ ...value, settings: next });
              }}
            >
              移除 {k}
            </button>
          ))}
        </p>
      )}
      {venn ? (
        <>
          <TableInput
            value={value}
            onChange={onChange}
            disabled={disabled}
            role="a"
          />
          <TableInput
            value={value}
            onChange={onChange}
            disabled={disabled}
            role="b"
          />
        </>
      ) : (
        <>
          <TableInput value={value} onChange={onChange} disabled={disabled} />
          <div className="batch-properties">
            {columnField("id_column", "编号列")}
            {columnField("label_column", "标签列")}
          </div>
          {isMatrix ? (
            <section className="custom-section">
              <h3>样本列与分组</h3>
              <button type="button" onClick={selectSamples} disabled={disabled}>
                在原表多选样本列
              </button>
              {invalid ? (
                <p role="alert" className="batch-error">
                  {invalid}
                  <button disabled={disabled} onClick={() => updateSamples([])}>
                    重建样本配置
                  </button>
                </p>
              ) : (
                <>
                  <div className="custom-sample-choices">
                    {columns
                      .filter((c) => c !== s.id_column && c !== s.label_column)
                      .map((c) => (
                        <label key={c}>
                          <input
                            type="checkbox"
                            aria-label={"使用样本列 " + c}
                            checked={samples.some((x) => x.column === c)}
                            disabled={disabled}
                            onChange={(e) =>
                              updateSamples(
                                e.target.checked
                                  ? [
                                      ...samples,
                                      {
                                        column: c,
                                        sample: c,
                                        group: "",
                                        order:
                                          Math.max(
                                            0,
                                            ...samples.map(
                                              (x) => Number(x.order) || 0,
                                            ),
                                          ) + 1,
                                      },
                                    ]
                                  : samples.filter((x) => x.column !== c),
                              )
                            }
                          />
                          {c}
                        </label>
                      ))}
                  </div>
                  <div className="custom-table-scroll">
                    <table className="batch-small-table" aria-label="样本配置">
                      <thead>
                        <tr>
                          {[
                            "数值列",
                            "样本名称",
                            "分组（可选）",
                            "顺序",
                            "",
                          ].map((x, i) => (
                            <th key={i}>{x}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {samples.map((sample, i) => (
                          <tr key={sample.column}>
                            <td>
                              {sample.column}
                              {!columns.includes(sample.column) && (
                                <span className="batch-error">
                                  （当前表缺少此列）
                                </span>
                              )}
                            </td>
                            {(["sample", "group", "order"] as const).map(
                              (k) => (
                                <td key={k}>
                                  <input
                                    aria-label={`${sample.column} ${k === "sample" ? "样本名称" : k === "group" ? "分组" : "顺序"}`}
                                    type={k === "order" ? "number" : "text"}
                                    value={sample[k]}
                                    disabled={disabled}
                                    onChange={(e) =>
                                      updateSamples(
                                        samples.map((x, j) =>
                                          i === j
                                            ? { ...x, [k]: e.target.value }
                                            : x,
                                        ),
                                      )
                                    }
                                  />
                                </td>
                              ),
                            )}
                            <td>
                              <button
                                disabled={disabled}
                                onClick={() =>
                                  updateSamples(
                                    samples.filter((_, j) => i !== j),
                                  )
                                }
                              >
                                移除
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              <div className="batch-properties">
                <SelectField
                  label="数值变换"
                  value={s.transform ?? "无"}
                  options={["无", "log2"]}
                  onChange={(v) => set("transform", v)}
                  disabled={disabled}
                />
                {module.key === "generic_pca" && (
                  <SelectField
                    label="PCA 特征标准化"
                    value={s.standardize ?? "是"}
                    options={["是", "否"]}
                    onChange={(v) => set("standardize", v)}
                    disabled={disabled}
                  />
                )}
                {["generic_heatmap", "generic_mean_heatmap"].includes(
                  module.key,
                ) && (
                  <SelectField
                    label="热图行标准化"
                    value={s.row_scale ?? "无"}
                    options={["无", "Z-score"]}
                    onChange={(v) => set("row_scale", v)}
                    disabled={disabled}
                  />
                )}
              </div>
              <p className="batch-note">
                {module.key === "generic_pca"
                  ? "PCA：至少两个有效值的条目保留，缺失值用行均值填补，去除恒定条目；按上方设置进行变换与标准化。"
                  : module.key === "generic_rsd"
                    ? "RSD：每组至少两个样本；仅使用该组完整正值行，按样本标准差 / 均值 × 100 计算，不进行检验。"
                    : module.key === "generic_pearson"
                      ? "Pearson：使用成对有效数值；相关无法定义时明确报错。"
                      : "热图：直接绘制数值，不进行筛选和聚类，按输入行及配置列顺序显示；分组均值图先计算各组算术均值。"}
              </p>
            </section>
          ) : volcano ? (
            <>
              <div className="batch-properties">
                {columnField("fc_column", "FC 列")}
                {columnField("p_column", "P 值列")}
                <SelectField
                  label="FC 尺度"
                  value={s.fc_scale ?? "FC"}
                  options={["FC", "log2FC"]}
                  onChange={(v) => set("fc_scale", v)}
                  disabled={disabled}
                />
                <SelectField
                  label="输入方向"
                  value={s.fc_comparison ?? "实验组/对照组"}
                  options={["实验组/对照组", "对照组/实验组"]}
                  optionLabels={{
                    "实验组/对照组": "正向比值 A/B",
                    "对照组/实验组": "反向比值 B/A",
                  }}
                  onChange={(v) => set("fc_comparison", v)}
                  disabled={disabled}
                />
              </div>
              <ParameterFields
                params={module.parameters.filter((p) =>
                  p.key.startsWith("custom_"),
                )}
                values={s}
                onChange={set}
                disabled={disabled}
              />
            </>
          ) : (
            <div className="batch-properties">
              {columnField(
                "x_column",
                module.key === "generic_bar" ? "分类列（X）" : "X 数值列",
              )}
              {columnField("y_column", "Y 数值列")}
            </div>
          )}
        </>
      )}
      <details className="custom-parameters" open>
        <summary>绘图参数</summary>
        <ParameterFields
          params={module.parameters.filter((p) => styleKeys.has(p.key))}
          values={s}
          onChange={set}
          disabled={disabled}
        />
      </details>
    </div>
  );
}

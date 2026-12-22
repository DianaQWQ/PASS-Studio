import { useEffect, useState, useRef } from "react";
import { api } from "./api";
import CustomInputForm, { CheckView, SelectField } from "./CustomInputForm";
import type {
  CustomCatalog,
  CustomCheck,
  CustomModule,
  ModuleValue,
} from "./CustomInputForm";
import type { BatchConfig, BatchPreset } from "./batchTypes";

const object = (value: string | undefined): Record<string, unknown> => {
  const r = JSON.parse(value || "{}");
  if (!r || typeof r !== "object" || Array.isArray(r))
    throw Error("旧字段不是有效对象，原值已保留，请明确重新配置。");
  return r;
};
function currentValue(
  module: CustomModule,
  preset: BatchPreset,
  row: Record<string, string>,
): ModuleValue {
  const own = object(row.graph_inputs)[module.key] as ModuleValue | undefined;
  const inputKeys =
    module.kind === "david"
      ? [
          "gene_set_name",
          "foreground_file",
          "background_file",
          "gene_set_inputs",
        ]
      : module.kind === "matrix"
        ? [
            module.key.split("_", 1)[0] + "_matrix_file",
            module.key.startsWith("protein_") ? "preprocess_dir" : "acetyl_dir",
          ]
        : module.inputs.map((f) => f.key);
  const inputs = Object.fromEntries(
    inputKeys.filter((k) => row[k]).map((k) => [k, row[k]]),
  );
  const settings =
    module.kind === "david"
      ? { ...preset.david_settings }
      : {
          ...Object.fromEntries(
            module.parameters.map((p) => [p.key, p.default]),
          ),
          ...(module.key === "volcano"
            ? preset.plot
            : module.key === "acetyl_volcano"
              ? preset.acetyl_plot
              : {}),
          ...preset.graph_settings[module.key],
        };
  if (module.kind === "matrix") {
    const file = object(row.matrix_files)[module.key];
    if (typeof file === "string")
      inputs[module.key.split("_", 1)[0] + "_matrix_file"] = file;
    const rules = object(row.matrix_inputs);
    const rule = rules[module.key] ?? rules[module.key.split("_", 1)[0]];
    if (rule != null) settings.matrix_import = JSON.stringify(rule);
  }
  return {
    inputs: { ...inputs, ...own?.inputs },
    settings: { ...settings, ...own?.settings },
  };
}
export default function BatchCustomInputs({
  config,
  rowIndex,
  disabled,
  inputsLocked,
  onChange,
}: {
  config: BatchConfig;
  rowIndex: number;
  disabled: boolean;
  inputsLocked: boolean;
  onChange: (config: BatchConfig) => void;
}) {
  const [catalog, setCatalog] = useState<CustomCatalog | null>(null);
  const [moduleKey, setModuleKey] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<CustomCheck | null>(null);
  const [copyTo, setCopyTo] = useState("");
  const [copyGraph, setCopyGraph] = useState("");
  const latest = useRef({ config, rowIndex });
  latest.current = { config, rowIndex };
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    let live = true;
    void api<CustomCatalog>("custom/catalog", { scope: "all" })
      .then((r) => {
        if (live) setCatalog(r);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, []);
  useEffect(() => {
    setCheck(null);
    setError("");
  }, [rowIndex, moduleKey]);
  if (!catalog) return <p>{error || "正在读取逐图输入表单…"}</p>;
  const modules = catalog.modules.filter(
    (m) =>
      config.preset.stages.includes(m.key) &&
      (m.kind !== "david" ||
        config.preset.david_settings.analysis_mode === "custom"),
  );
  const module = modules.find((m) => m.key === moduleKey) || modules[0];
  const row = config.items[rowIndex];
  if (!module || !row) return null;
  let value: ModuleValue;
  try {
    value = currentValue(module, config.preset, row);
  } catch (e) {
    return (
      <div role="alert" className="batch-error">
        无法转换旧输入配置：{(e as Error).message}
        <button
          disabled={inputsLocked}
          onClick={() =>
            onChange({
              ...config,
              items: config.items.map((r, i) =>
                i === rowIndex
                  ? {
                      ...r,
                      graph_inputs: "",
                      matrix_inputs: "",
                      matrix_files: "",
                    }
                  : r,
              ),
            })
          }
        >
          明确重建本行逐图导入配置
        </button>
      </div>
    );
  }
  const edit = (next: ModuleValue) => {
    try {
      if (
        inputsLocked &&
        JSON.stringify(next.inputs) !== JSON.stringify(value.inputs)
      )
        throw Error("补图保持原输入，请只修改绘图参数。");
      const all = object(row.graph_inputs);
      all[module.key] = next;
      onChange({
        ...config,
        items: config.items.map((r, i) =>
          i === rowIndex ? { ...r, graph_inputs: JSON.stringify(all) } : r,
        ),
      });
      setCheck(null);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <section className="batch-custom-inputs" aria-label="批次逐图输入表单">
      <h3>本组逐图输入与参数</h3>
      <SelectField
        label="批次自定义模块"
        value={module.key}
        options={modules.map((m) => m.key)}
        optionLabels={Object.fromEntries(modules.map((m) => [m.key, m.label]))}
        onChange={setModuleKey}
        disabled={disabled || busy}
      />
      <p className="batch-note">
        {module.label}
        。本表单只保存当前组、当前图；流程参数作为缺省值。复制设置须明确选择目标组。
      </p>
      {error && (
        <p role="alert" className="batch-error">
          {error}
        </p>
      )}
      <CustomInputForm
        key={rowIndex + "|" + module.key}
        module={module}
        value={value}
        onChange={edit}
        disabled={disabled || busy}
        species={catalog.species}
        batch
      />
      <div className="batch-toolbar">
        <button
          disabled={disabled || busy}
          onClick={() => {
            setBusy(true);
            setError("");
            void api<CustomCheck>("custom/check", { module: module.key, value })
              .then((result) => {
                if (
                  !alive.current ||
                  latest.current.config !== config ||
                  latest.current.rowIndex !== rowIndex
                )
                  return;
                setCheck(result);
                if (result.valid && result.david) {
                  const next = {
                    ...value,
                    inputs: {
                      ...value.inputs,
                      gene_set_inputs: JSON.stringify({
                        ...object(value.inputs.gene_set_inputs),
                        expected_selection_signature:
                          result.david.selection_signature,
                      }),
                    },
                  };
                  const own = object(row.graph_inputs);
                  own[module.key] = next;
                  onChange({
                    ...config,
                    items: config.items.map((r, i) =>
                      i === rowIndex
                        ? { ...r, graph_inputs: JSON.stringify(own) }
                        : r,
                    ),
                  });
                }
              })
              .catch((e) => setError(e.message))
              .finally(() => setBusy(false));
          }}
        >
          检查本组本图
        </button>
        <SelectField
          label="复制设置到组"
          value={copyTo}
          options={config.items
            .map((r, i) =>
              i === rowIndex ? "" : String(i + 1) + " · " + r.label,
            )
            .filter(Boolean)}
          onChange={setCopyTo}
          disabled={disabled || inputsLocked}
        />
        <button
          disabled={disabled || inputsLocked || !copyTo}
          onClick={() => {
            try {
              const index = Number(copyTo.split(" · ")[0]) - 1;
              const target = config.items[index];
              if (!target) throw Error("目标组已变化");
              const own = object(target.graph_inputs);
              own[module.key] = structuredClone(value);
              onChange({
                ...config,
                items: config.items.map((r, i) =>
                  i === index ? { ...r, graph_inputs: JSON.stringify(own) } : r,
                ),
              });
              setError("");
            } catch (e) {
              setError((e as Error).message);
            }
          }}
        >
          复制本图文件及参数
        </button>
      </div>
      {(module.kind === "matrix" ||
        (module.kind === "generic" &&
          module.parameters.some((p) => p.key === "samples"))) && (
        <div className="batch-toolbar">
          <SelectField
            label="复制导入到图形"
            value={copyGraph}
            options={modules
              .filter(
                (m) =>
                  m.kind === module.kind &&
                  m.parameters.some(
                    (p) =>
                      p.key ===
                      (module.kind === "generic" ? "samples" : "matrix_import"),
                  ) &&
                  m.key !== module.key,
              )
              .map((m) => m.key)}
            optionLabels={Object.fromEntries(
              modules.map((m) => [m.key, m.label]),
            )}
            onChange={setCopyGraph}
            disabled={disabled || inputsLocked}
          />
          <button
            disabled={disabled || inputsLocked || !copyGraph}
            onClick={() => {
              try {
                const target = modules.find((m) => m.key === copyGraph);
                if (!target) throw Error("请选择目标图形");
                const previous = currentValue(target, config.preset, row);
                if (module.kind === "generic") {
                  const settings = { ...previous.settings };
                  for (const key of [
                    "input_sheet",
                    "header_row",
                    "id_column",
                    "label_column",
                    "samples",
                    "transform",
                  ]) {
                    if (value.settings[key] !== undefined)
                      settings[key] = value.settings[key];
                    else delete settings[key];
                  }
                  const own = object(row.graph_inputs);
                  own[target.key] = {
                    inputs: {
                      ...previous.inputs,
                      external_file: value.inputs.external_file || "",
                    },
                    settings,
                  };
                  onChange({
                    ...config,
                    items: config.items.map((r, i) =>
                      i === rowIndex
                        ? { ...r, graph_inputs: JSON.stringify(own) }
                        : r,
                    ),
                  });
                  setError("");
                  return;
                }
                const from = module.key.split("_", 1)[0] + "_matrix_file";
                const to = target.key.split("_", 1)[0] + "_matrix_file";
                const own = object(row.graph_inputs);
                own[target.key] = {
                  inputs: {
                    ...previous.inputs,
                    [to]: value.inputs[from] || "",
                  },
                  settings: {
                    ...previous.settings,
                    matrix_source:
                      value.settings.matrix_source || "本软件分析结果",
                    matrix_import: value.settings.matrix_import || "{}",
                  },
                };
                onChange({
                  ...config,
                  items: config.items.map((r, i) =>
                    i === rowIndex
                      ? { ...r, graph_inputs: JSON.stringify(own) }
                      : r,
                  ),
                });
                setError("");
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            复制本图导入到目标图形
          </button>
        </div>
      )}
      {check && (
        <CheckView
          result={check}
          selectedTerms={value.settings.term_ids || ""}
          onTerms={(terms) => {
            const copy = {
              ...value,
              settings: { ...value.settings, term_ids: terms },
            };
            const all = object(row.graph_inputs);
            all[module.key] = copy;
            onChange({
              ...config,
              items: config.items.map((r, i) =>
                i === rowIndex
                  ? { ...r, graph_inputs: JSON.stringify(all) }
                  : r,
              ),
            });
          }}
        />
      )}
    </section>
  );
}

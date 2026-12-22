import { useState } from "react";
import { Button } from "@heroui/react";
import { api } from "./api";
import type { Preset, WorkflowConfig } from "./workspace";

export default function PresetToolbar({
  presets,
  config,
  running,
  onApply,
  onPresets,
  notify,
  draftStatus,
}: {
  presets: Preset[];
  config: WorkflowConfig;
  running: boolean;
  onApply: (config: WorkflowConfig) => void;
  onPresets: (presets: Preset[]) => void;
  notify: (s: string) => void;
  draftStatus: string;
}) {
  const [selected, setSelected] = useState("");
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const request = async (action: "save" | "load") => {
    setBusy(true);
    try {
      if (action === "load") {
        onApply(
          await api<WorkflowConfig>("presets", { action, name: selected }),
        );
        notify("已载入预设，请核对输入和样本设计。");
      } else {
        const result = await api<{ presets: Preset[] }>("presets", {
          action,
          name: name.trim(),
          config,
        });
        onPresets(result.presets);
        setSelected(name.trim());
        setSaving(false);
        notify("预设已保存，可在原工作台使用。");
      }
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="preset-toolbar">
      <label htmlFor="analysis-preset">分析预设</label>
      <select
        id="analysis-preset"
        value={selected}
        onChange={(e) => setSelected(e.target.value)}
        disabled={busy || running}
      >
        <option value="">选择预设…</option>
        {presets.map((p) => (
          <option
            key={p.name}
            value={p.name}
            disabled={!p.compatible}
            title={p.reason}
          >
            {p.name}
            {!p.compatible ? "（批处理）" : ""}
          </option>
        ))}
      </select>
      <Button
        variant="secondary"
        isDisabled={!selected || busy || running}
        onPress={() => void request("load")}
      >
        载入
      </Button>
      <Button
        variant="secondary"
        isDisabled={busy || running}
        onPress={() => setSaving((v) => !v)}
      >
        另存预设
      </Button>
      {saving && (
        <>
          <input
            aria-label="新预设名称"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="预设名称"
            maxLength={80}
          />
          <Button
            isDisabled={!name.trim() || busy || running}
            onPress={() => void request("save")}
          >
            保存预设
          </Button>
        </>
      )}
      <span className="draft-state" role="status">
        {draftStatus}
      </span>
    </div>
  );
}

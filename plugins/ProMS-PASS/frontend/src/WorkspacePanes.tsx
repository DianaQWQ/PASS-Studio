import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

export function PreviewTabs({
  input,
  check,
  result,
  resultIdentity,
  checkIdentity,
  inputIdentity,
}: {
  input: ReactNode;
  check: ReactNode;
  result: ReactNode;
  resultIdentity?: string;
  checkIdentity?: unknown;
  inputIdentity?: string;
}) {
  const [tab, setTab] = useState("input");
  const previousInput = useRef(inputIdentity);
  const previousCheck = useRef(checkIdentity);
  useEffect(() => {
    if (resultIdentity) setTab("result");
  }, [resultIdentity]);
  useEffect(() => {
    if (checkIdentity && previousCheck.current !== checkIdentity)
      setTab("check");
    previousCheck.current = checkIdentity;
  }, [checkIdentity]);
  useEffect(() => {
    if (previousInput.current !== inputIdentity) {
      previousInput.current = inputIdentity;
      setTab("input");
    }
  }, [inputIdentity]);
  return (
    <aside className="workspace-preview" aria-label="数据、检查与结果预览">
      <nav role="tablist" aria-label="预览内容">
        {[
          ["input", "输入数据"],
          ["check", "检查信息"],
          ["result", "结果"],
        ].map(([k, label]) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="preview-tab" hidden={tab !== "input"}>
        {input}
      </div>
      <div className="preview-tab" hidden={tab !== "check"}>
        {check || <p>尚未执行完整检查。</p>}
      </div>
      <div className="preview-tab" hidden={tab !== "result"}>
        {result}
      </div>
    </aside>
  );
}
export function WorkspacePanes({
  config,
  preview,
  storageKey,
}: {
  config: ReactNode;
  preview: ReactNode;
  storageKey: string;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [ratio, setRatio] = useState(() => {
    const saved = Number(localStorage.getItem("pane:" + storageKey));
    return saved >= 25 && saved <= 70 ? saved : 48;
  });
  return (
    <div
      ref={root}
      className="workspace-panes"
      style={{
        gridTemplateColumns: `minmax(0,${ratio}fr) 5px minmax(0,${100 - ratio}fr)`,
      }}
    >
      {config}
      <div
        role="separator"
        aria-label="调整配置与预览宽度"
        aria-orientation="vertical"
        aria-valuenow={ratio}
        tabIndex={0}
        onKeyDown={(e) => {
          if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
            const n = Math.min(
              70,
              Math.max(25, ratio + (e.key === "ArrowLeft" ? -2 : 2)),
            );
            setRatio(n);
            localStorage.setItem("pane:" + storageKey, String(n));
          }
        }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (!e.currentTarget.hasPointerCapture(e.pointerId) || !root.current)
            return;
          const rect = root.current.getBoundingClientRect();
          const n = Math.max(
            25,
            Math.min(70, ((e.clientX - rect.left) / rect.width) * 100),
          );
          setRatio(n);
          localStorage.setItem("pane:" + storageKey, String(n));
        }}
        onPointerUp={(e) => e.currentTarget.releasePointerCapture(e.pointerId)}
      />
      {preview}
    </div>
  );
}

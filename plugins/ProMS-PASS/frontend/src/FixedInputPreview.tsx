import { useEffect, useState } from "react";
import { api } from "./api";
import { SelectField, TableFields } from "./CustomInputForm";
export default function FixedInputPreview({ paths }: { paths: string[] }) {
  const [files, setFiles] = useState<string[]>([]),
    [path, setPath] = useState(""),
    [sheet, setSheet] = useState(""),
    [header, setHeader] = useState("1"),
    [error, setError] = useState("");
  const signature = JSON.stringify(paths.filter(Boolean));
  useEffect(() => {
    let live = true;
    setPath("");
    setFiles([]);
    setError("");
    void api<string[]>("custom/source-tables", { paths: JSON.parse(signature) })
      .then((f) => {
        if (live) {
          setFiles(f);
          setPath(f[0] || "");
          setSheet("");
        }
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [signature]);
  if (!files.length) return error ? <p role="alert">{error}</p> : null;
  return (
    <details className="fixed-preview-controls" open>
      <summary>原表预览（固定格式）</summary>
      <p className="batch-note">
        下列工作表／表头设置仅调整原表展示。此模块按已登记的原格式读取与校验，不改变运行器的字段契约。
      </p>
      <SelectField
        label="原表预览文件"
        value={path}
        options={files}
        onChange={(v) => {
          setPath(v);
          setSheet("");
          setHeader("1");
        }}
      />
      <TableFields
        path={path}
        sheet={sheet}
        header={header}
        onSheet={setSheet}
        onHeader={setHeader}
        disabled={false}
      />
    </details>
  );
}

"""Windows desktop entry point for Spectronaut PASS (Spectronaut 专用分析器)."""

from __future__ import annotations

import argparse
import copy
import csv
import ctypes
import io
import json
import multiprocessing
import os
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "dist" / "index.html"
RUNTIME_DIR = ROOT / "runtime"
if RUNTIME_DIR.is_dir():
    sys.path.insert(0, str(RUNTIME_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib
import numpy
import pyarrow
import webview
import xlsxwriter
from webview.dom import DOMEventHandler

from analysis_engine import AnalysisConfig
from cytoscape_ppi import cytoscape_status
from enrichment_ppi import load_saved_david_email
from pipeline import CancelledError, run_spectronaut_pipeline
from spectronaut_version import REPORT_TEMPLATE, VERSION
from spectronaut_io import (
    SPECIES_CATALOG,
    SpectronautDataset,
    dataset_summary_payload,
    load_spectronaut_source,
)


APP_TITLE = "Spectronaut PASS · Spectronaut 专用分析器"


def _read_pass_theme() -> str:
    app_file = (os.environ.get("PASS_APPEARANCE_FILE") or "").strip()
    if app_file and Path(app_file).is_file():
        try:
            data = json.loads(Path(app_file).read_text(encoding="utf-8-sig"))
            mode = str(data.get("mode") or "").lower()
            if mode in {"light", "dark"}:
                return mode
        except Exception:
            pass
    env_theme = (os.environ.get("PASS_THEME") or "").strip().lower()
    return "dark" if env_theme == "dark" else "light"


class DesktopApi:
    def __init__(self) -> None:
        self._window = None
        self._lock = threading.Lock()
        self._dataset: SpectronautDataset | None = None
        self._load_state: dict[str, Any] = {"status": "idle", "message": "", "data": None, "error": ""}
        self._job: dict[str, Any] | None = None
        self._cancel = threading.Event()

    def init_context(self) -> dict[str, Any]:
        return {
            "appTitle": APP_TITLE,
            "version": VERSION,
            "report_template": REPORT_TEMPLATE,
            "theme": _read_pass_theme(),
            "savedDavidEmail": load_saved_david_email(),
            "cytoscape": cytoscape_status(),
            "speciesOptions": [
                {"latin": k, "cn": v["cn"], "taxid": v["taxid"]}
                for k, v in SPECIES_CATALOG.items()
            ],
        }

    def pick_source_file(self) -> list[str]:
        return list(
            self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=False,
                file_types=(
                    "Spectronaut 导出 (*.zip;*.parquet;*.tsv;*.csv)",
                    "所有文件 (*.*)",
                ),
            )
            or []
        )

    def pick_folder(self) -> list[str]:
        return list(self._window.create_file_dialog(webview.FileDialog.FOLDER) or [])

    def pick_csv_file(self) -> list[str]:
        return list(
            self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=False,
                file_types=("表格文件 (*.csv;*.tsv;*.txt)", "所有文件 (*.*)"),
            )
            or []
        )

    def save_group_template(self, samples: list[dict[str, Any]]) -> str:
        res = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename="样本分组模板.csv",
            file_types=("CSV 文件 (*.csv)",),
        )
        if not res:
            return ""
        target = Path(res[0] if isinstance(res, (list, tuple)) else res)
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["column", "name", "group", "included"])
            for s in samples:
                writer.writerow([s.get("column", ""), s.get("name", ""), s.get("group", ""), "1" if s.get("included", True) else "0"])
        return str(target)

    def import_group_csv(self, path: str) -> list[dict[str, Any]]:
        p = Path(path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"分组文件不存在：{p}")
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        delim = "\t" if p.suffix.lower() in {".tsv", ".txt"} else ","
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
        out = []
        for r in rows:
            low = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            out.append({
                "column": low.get("column") or low.get("original column") or low.get("file name") or low.get("sample") or "",
                "name": low.get("name") or low.get("sample") or "",
                "group": low.get("group") or low.get("condition") or "",
                "included": low.get("included", "1").lower() not in {"0", "false", "no", "n"},
            })
        return out

    def load_source(self, path: str) -> dict[str, Any]:
        p = Path(path).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"路径不存在：{p}")
        with self._lock:
            if self._load_state["status"] == "loading":
                raise RuntimeError("正在读取数据源，请稍候。")
            self._load_state = {"status": "loading", "message": f"正在打开 {p.name}…", "data": None, "error": ""}

        def _worker() -> None:
            try:
                def on_prog(_stage: str, msg: str) -> None:
                    with self._lock:
                        self._load_state["message"] = msg

                ds = load_spectronaut_source(p, progress=on_prog)
                payload = dataset_summary_payload(ds, preview_rows=25)
                with self._lock:
                    self._dataset = ds
                    self._load_state = {"status": "ready", "message": "数据读取完成", "data": payload, "error": ""}
            except Exception as exc:
                with self._lock:
                    self._load_state = {"status": "error", "message": "", "data": None, "error": str(exc)}

        threading.Thread(target=_worker, name="spectronaut-load", daemon=True).start()
        return self.load_status()

    def load_status(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._load_state)

    def start_analysis(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ds = self._dataset
            if ds is None:
                raise RuntimeError("请先加载 Spectronaut 数据源。")
            if self._job and self._job["status"] in {"running", "cancelling"}:
                raise RuntimeError("已有分析任务正在运行。")

        output_dir = str(payload.get("outputDir") or "").strip()
        if not output_dir:
            raise ValueError("请选择输出文件夹。")
        out_path = Path(output_dir).expanduser().resolve()
        if not out_path.is_dir():
            raise ValueError(f"输出文件夹不存在：{out_path}")

        raw_comps = payload.get("comparisons") or []
        comparisons = [
            (str(c["case"]).strip(), str(c["control"]).strip())
            for c in raw_comps
            if c.get("case") and c.get("control") and str(c["case"]).strip() != str(c["control"]).strip()
        ]
        if not comparisons:
            raise ValueError("请至少添加一个有效的「实验组 vs 对照组」比较对。")

        species_latin = str(payload.get("speciesLatin") or ds.species.get("latin", "Mus musculus")).strip()
        sp_meta = SPECIES_CATALOG.get(species_latin) or {}
        species_taxid = int(payload.get("speciesTaxid") or sp_meta.get("taxid") or ds.species.get("taxid") or 10090)
        species_cn = str(payload.get("speciesCn") or sp_meta.get("cn") or ds.species.get("cn") or "").strip()

        cfg = AnalysisConfig(
            comparisons=comparisons,
            sample_assignments=list(payload.get("samples") or []),
            remove_contaminants=bool(payload.get("removeContaminants", True)),
            remove_irt=bool(payload.get("removeIrt", True)),
            remove_decoys=bool(payload.get("removeDecoys", True)),
            cross_run_norm=str(payload.get("crossRunNorm") or "none"),
            min_nonzero_per_group=max(2, int(payload.get("minNonzero", 2))),
            min_specific_replicates=max(2, int(payload.get("minSpecific", 2))),
            up_fc=float(payload.get("upFc", 1.5)),
            down_fc=float(payload.get("downFc", 0.667)),
            p_threshold=float(payload.get("pThreshold", 0.05)),
            ttest_method=str(payload.get("ttestMethod") or "student"),
            significance_metric=str(payload.get("significanceMetric") or "raw_p"),
            top_heatmap_n=max(5, int(payload.get("topHeatmapN", 25))),
            volcano_label_top=max(0, int(payload.get("volcanoLabelTop", 5))),
            species_latin=species_latin,
            species_cn=species_cn,
            species_taxid=species_taxid,
            project_title=str(payload.get("projectTitle") or "").strip(),
            enrichment_mode=str(payload.get("enrichmentMode") or "string"),
            david_email=str(payload.get("davidEmail") or "").strip(),
            local_enrichment_path=str(payload.get("localEnrichmentPath") or "").strip(),
            enrichment_fdr=float(payload.get("enrichmentFdr", 0.05)),
            enrichment_top_n=max(3, int(payload.get("enrichmentTopN", 10))),
            enable_ppi=bool(payload.get("enablePpi", True)),
            ppi_score_threshold=int(payload.get("ppiScoreThreshold", 700)),
            ppi_max_genes=max(10, int(payload.get("ppiMaxGenes", 2000))),
            use_cytoscape=bool(payload.get("useCytoscape", True)),
            connection_mode=str(payload.get("connectionMode") or "system"),
        )

        with self._lock:
            self._cancel = threading.Event()
            self._job = {
                "status": "running",
                "stage": "starting",
                "percent": 2,
                "message": "正在初始化分析管线…",
                "log": [],
                "result": None,
                "error": "",
            }
            self._append_log(f"开始分析项目：{ds.project_name}（{len(comparisons)} 个比较对）")

        def _run_worker() -> None:
            try:
                def on_progress(stage: str, pct: int, msg: str) -> None:
                    with self._lock:
                        self._job["stage"] = stage
                        self._job["percent"] = pct
                        self._job["message"] = msg
                        self._append_log(msg)

                result = run_spectronaut_pipeline(
                    ds.source_path,
                    out_path,
                    cfg,
                    dataset=ds,
                    progress=on_progress,
                    cancelled=self._cancel.is_set,
                )
                with self._lock:
                    self._job["status"] = "done"
                    self._job["stage"] = "done"
                    self._job["percent"] = 100
                    self._job["message"] = "分析完成，已生成 V12 客户报告与 Excel 数据表。"
                    self._job["result"] = result
            except CancelledError:
                with self._lock:
                    self._job["status"] = "cancelled"
                    self._job["message"] = "分析任务已取消。"
                    self._append_log("分析已取消。")
            except Exception as exc:
                with self._lock:
                    self._job["status"] = "failed"
                    self._job["error"] = str(exc)
                    self._job["message"] = f"分析失败：{exc}"
                    self._append_log(f"错误：{exc}")

        threading.Thread(target=_run_worker, name="spectronaut-run", daemon=True).start()
        return self.job_status()

    def job_status(self) -> dict[str, Any] | None:
        with self._lock:
            return copy.deepcopy(self._job)

    def cancel_job(self) -> None:
        with self._lock:
            if self._job and self._job["status"] == "running":
                self._job["status"] = "cancelling"
                self._append_log("已请求取消当前分析任务…")
                self._cancel.set()

    def open_path(self, target_path: str) -> None:
        p = Path(target_path).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"找不到文件或目录：{p}")
        os.startfile(str(p))

    def _append_log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._job["log"].append(f"{stamp}  {msg}")


def create_window(api: DesktopApi):
    theme = _read_pass_theme()
    bg = "#161B22" if theme == "dark" else "#F2F5F9"
    window = webview.create_window(
        APP_TITLE,
        html=FRONTEND.read_text(encoding="utf-8"),
        js_api=api,
        width=1380,
        height=880,
        min_size=(960, 640),
        background_color=bg,
        text_select=True,
    )
    api._window = window

    def on_drop(event):
        paths = [
            f["pywebviewFullPath"]
            for f in event.get("dataTransfer", {}).get("files", [])
            if f.get("pywebviewFullPath")
        ]
        if paths:
            payload = json.dumps(paths[0])
            window.evaluate_js(f"window.dispatchEvent(new CustomEvent('spectronaut-drop', {{detail: {payload}}}));")

    def bind_drag():
        doc = window.dom.document
        doc.events.dragenter += DOMEventHandler(lambda _: None, True, True)
        doc.events.dragover += DOMEventHandler(lambda _: None, True, True, debounce=200)
        doc.events.drop += DOMEventHandler(on_drop, True, True)

    def closing():
        job = api.job_status()
        if job and job["status"] in {"running", "cancelling"}:
            if job["status"] == "running" and window.create_confirmation_dialog(
                "分析正在进行", "是否取消当前 Spectronaut 分析任务？取消后可关闭窗口。"
            ):
                api.cancel_job()
            return False
        return True

    window.events.loaded += bind_drag
    window.events.closing += closing
    return window


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check dependencies and built frontend")
    args = parser.parse_args()
    if args.check:
        if not FRONTEND.is_file():
            raise FileNotFoundError(FRONTEND)
        print(json.dumps({
            "app": "Spectronaut PASS",
            "version": VERSION,
            "report_template": REPORT_TEMPLATE,
            "frontend": str(FRONTEND),
            "pyarrow": pyarrow.__version__,
            "xlsxwriter": xlsxwriter.__version__,
            "numpy": numpy.__version__,
            "matplotlib": matplotlib.__version__,
            "cytoscape": cytoscape_status(),
            "renderer": "edgechromium",
        }, ensure_ascii=False))
        return
    create_window(DesktopApi())
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        main()
    except Exception:
        details = traceback.format_exc()
        if sys.stderr:
            print(details, file=sys.stderr)
            raise SystemExit(1)
        log = ROOT / "startup-error.log"
        log.write_text(details, encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(None, f"启动失败。详细信息见 {log}", APP_TITLE, 0x10)

"""Independent Python PCA, RSD, Pearson and R heatmaps from verified runs."""

from __future__ import annotations

from app.output_paths import output_session

import csv
import hashlib
import math
import sys
import threading
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.acetylation import load_acetyl_preprocess_result
from app.matrix_input import (
    KINDS as GRAPH_KINDS, CustomMatrix, QC_GENE, QC_SITE, RSD_COMPANY, RSD_COMPLETE, SAMPLE_QC_KINDS,
)
from app.proteomics import (
    RUNS_DIR,
    PipelineError,
    RunResult,
    _run_cli,
    _write_settings,
    load_preprocess_result,
)

GRAPH_DATASETS = ("protein", "acetyl")
GRAPH_MATRIX_FILES = {
    "图像 PNG": "graph.png",
    "图像 PDF": "graph.pdf",
    "绘图数据 CSV": "plot_data.csv",
}


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _python_matrix_source_files(
    source: RunResult, dataset: str
) -> dict[str, tuple[Path, str]]:
    from app.matrix_input import CustomMatrix
    if isinstance(source, CustomMatrix):
        return {"source_workbook_md5": (source.file, source.md5)}
    if dataset == "protein":
        files = {
            "source_workbook_md5": (
                source.files["中心化结果表"], source.metrics.get("pro_centered_md5", "")
            ),
            "source_design_md5": (
                source.run_dir / "sample-design.csv", source.metrics.get("design_md5", "")
            ),
            "source_analysis_md5": (
                source.run_dir / "analysis.csv", source.metrics.get("analysis_copy_md5", "")
            ),
        }
    else:
        files = {
            "source_workbook_md5": (
                source.files["乙酰化结果 Excel"], source.metrics.get("workbook_md5", "")
            ),
        }
    files["source_manifest_md5"] = (source.run_dir / "run_info.tsv", "")
    return files


def _source_hashes(files: dict[str, tuple[Path, str]]) -> dict[str, str]:
    hashes = {}
    for key, (path, expected) in files.items():
        if not path.is_file():
            raise PipelineError(f"矩阵图输入文件不存在：{path}")
        actual = _md5(path)
        if expected and actual.lower() != expected.lower():
            raise PipelineError(f"矩阵图输入文件校验失败：{path}")
        hashes[key] = actual
    return hashes


def _pca_settings(settings: dict[str, str], dataset: str) -> dict[str, str]:
    selected = {
        "title": str(settings.get("title") or (
            "Proteome — PCA" if dataset == "protein" else "Acetylome — PCA"
        )),
        "dpi": str(settings.get("dpi", "300")),
        "width_in": str(settings.get("width_in", "5")),
        "height_in": str(settings.get("height_in", "4.3")),
        "ellipse_level": str(settings.get("ellipse_level", "0.85")),
        "font_size": str(settings.get("font_size", "8")),
    }

    def number(key: str, low: float, high: float, integer: bool = False) -> float:
        try:
            value = float(selected[key])
        except (TypeError, ValueError) as exc:
            raise PipelineError(f"PCA 参数 {key} 必须是数字。") from exc
        if not math.isfinite(value) or not low <= value <= high or (
            integer and value != int(value)
        ):
            raise PipelineError(f"PCA 参数 {key} 超出允许范围。")
        return value

    number("dpi", 72, 600, integer=True)
    number("width_in", 2, 30)
    number("height_in", 2, 30)
    number("ellipse_level", 0.5, 0.99)
    number("font_size", 4, 24)
    if "top_n" in settings:
        try:
            top_n = float(settings["top_n"])
        except (TypeError, ValueError) as exc:
            raise PipelineError("PCA 参数 top_n 必须是整数。") from exc
        if not math.isfinite(top_n) or top_n != int(top_n) or not 1 <= top_n <= 100:
            raise PipelineError("PCA 参数 top_n 必须是 1–100 的整数。")
    return selected


def _qc_settings(kind: str, dataset: str, settings: dict[str, str]) -> dict[str, str]:
    # The user's reference boxplots are title-free by default. An entered
    # title is still supported, including through saved graph presets.
    selected = {
        "title": str(settings.get("title", "")),
        "dpi": str(settings.get("dpi", "300")),
        "width_in": str(settings.get("width_in", "4.2" if kind == "rsd" else "7")),
        "height_in": str(settings.get("height_in", "3.8" if kind == "rsd" else "4.6")),
        "font_size": str(settings.get("font_size", "10")),
    }
    for key, low, high, integer in (
        ("dpi", 72, 600, True),
        ("width_in", 2, 30, False),
        ("height_in", 2, 30, False),
        ("font_size", 4, 24, False),
    ):
        try:
            value = float(selected[key])
        except (TypeError, ValueError) as exc:
            raise PipelineError(f"质控绘图参数 {key} 必须是数字。") from exc
        if not math.isfinite(value) or not low <= value <= high or (
            integer and value != int(value)
        ):
            raise PipelineError(f"质控绘图参数 {key} 超出允许范围。")
    if kind == "rsd":
        selected["rsd_rule"] = settings.get("rsd_rule", RSD_COMPLETE)
        if selected["rsd_rule"] not in (RSD_COMPLETE, RSD_COMPANY):
            raise PipelineError("未知的 RSD 计算口径。")
    elif dataset == "acetyl":
        selected["qc_level"] = settings.get("qc_level", QC_SITE)
        if selected["qc_level"] not in (QC_SITE, QC_GENE):
            raise PipelineError("未知的乙酰化质控层级。")
    return selected


def _pearson_settings(settings: dict[str, str]) -> dict[str, str]:
    # The compact 8 × 7 cm reference has no title and exports PNG at 600 DPI.
    selected = {
        "title": str(settings.get("title", "")),
        "dpi": str(settings.get("dpi", "600")),
        "width_in": str(settings.get("width_in", "3.1496")),
        "height_in": str(settings.get("height_in", "2.7559")),
        "font_size": str(settings.get("font_size", "8")),
    }
    for key, low, high, integer in (
        ("dpi", 72, 600, True),
        ("width_in", 2, 30, False),
        ("height_in", 2, 30, False),
        ("font_size", 4, 24, False),
    ):
        try:
            value = float(selected[key])
        except (TypeError, ValueError) as exc:
            raise PipelineError(f"Pearson 参数 {key} 必须是数字。") from exc
        if not math.isfinite(value) or not low <= value <= high or (
            integer and value != int(value)
        ):
            raise PipelineError(f"Pearson 参数 {key} 超出允许范围。")
    return selected


def _new_pca_run_dir(dataset):
    from app.output_paths import new_run_dir
    return new_run_dir('pca', dataset=dataset, root=RUNS_DIR)


def _new_pearson_run_dir(dataset):
    from app.output_paths import new_run_dir
    return new_run_dir('pearson', dataset=dataset, root=RUNS_DIR)


def _run_python_pca(
    source: RunResult,
    dataset: str,
    settings: dict[str, str],
    cancel_event: threading.Event | None,
) -> RunResult:
    from PIL import __version__ as pillow_version
    import numpy
    import openpyxl

    from app.pca_compute import compute_pca_scores
    from app.pca_style import pca_display_pc1_flipped, render_pca_style

    selected = _pca_settings(settings, dataset)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次分析已取消。")
    source_files = _python_matrix_source_files(source, dataset)
    before = _source_hashes(source_files)
    run_dir = _new_pca_run_dir(dataset)
    settings_file = run_dir / "settings.csv"
    with settings_file.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows(selected.items())

    try:
        scores, details = compute_pca_scores(source, dataset, run_dir)
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。")
        if scores != run_dir / "plot_data.csv":
            raise PipelineError("PCA 计算模块返回了无效的得分表路径。")
        if Path(details["source_workbook"]).resolve() != source_files[
            "source_workbook_md5"
        ][0].resolve():
            raise PipelineError("PCA 计算模块使用的工作簿与已校验输入不一致。")
        case_group, control_group = details["case_group"], details["control_group"]
        flip_pc1 = (
            pca_display_pc1_flipped(scores, case_group, control_group)
            if dataset == "protein" else
            pca_display_pc1_flipped(scores, control_group, case_group)
        )
        level = float(selected["ellipse_level"])
        ellipse_scale = 1.5 * math.sqrt(
            math.log1p(-level) / math.log1p(-0.85)
        )
        outputs = render_pca_style(
            scores,
            run_dir,
            title=selected["title"],
            case_group=case_group,
            control_group=control_group,
            dpi=int(float(selected["dpi"])),
            width_in=float(selected["width_in"]),
            height_in=float(selected["height_in"]),
            ellipse_scale=ellipse_scale,
            flip_pc1=flip_pc1,
            font_size=float(selected["font_size"]),
        )
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。")
        if _source_hashes(source_files) != before:
            raise PipelineError("PCA 输入文件在运行期间发生变化。")
        manifest = {
            "status": "complete",
            "module": "graph_matrix",
            "stage": "graph_matrix",
            "kind": "pca",
            "dataset": dataset,
            "calculation": "python",
            "renderer": "python",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_dir": str(source.run_dir),
            **before,
            **{key: str(value) for key, value in details.items()},
            "title": selected["title"],
            "dpi": selected["dpi"],
            "width_in": selected["width_in"],
            "height_in": selected["height_in"],
            "font_size": selected["font_size"],
            "ellipse_level": selected["ellipse_level"],
            "ellipse_scale_sd": str(ellipse_scale),
            "pc1_display_flipped": str(flip_pc1).lower(),
            "pc1_display_case_side": "right" if dataset == "protein" else "left",
            "python_version": sys.version.split()[0],
            "numpy_version": numpy.__version__,
            "openpyxl_version": openpyxl.__version__,
            "pillow_version": pillow_version,
            "settings_copy_md5": _md5(settings_file),
            "plot_data_md5": _md5(scores),
            "graph_png_md5": _md5(outputs["png"]),
            "graph_pdf_md5": _md5(outputs["pdf"]),
            "graph_svg_md5": _md5(outputs["svg"]),
        }
        info_file = run_dir / "run_info.tsv"
        with info_file.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(("key", "value"))
            writer.writerows(manifest.items())
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Python PCA 运行失败：{exc}") from exc

    return RunResult(
        run_dir=run_dir,
        metrics=manifest,
        files={
            "图像 PNG": outputs["png"],
            "图像 PDF": outputs["pdf"],
            "图像 SVG": outputs["svg"],
            "绘图数据 CSV": scores,
            "参数快照 CSV": settings_file,
            "运行记录 TSV": info_file,
        },
        log=(f"Python PCA 完成：{dataset}，{details['plotted_rows']} 个样本，"
             f"{details['features_used']} 个特征。"),
    )


def _run_python_pearson(
    source: RunResult,
    dataset: str,
    settings: dict[str, str],
    cancel_event: threading.Event | None,
) -> RunResult:
    import matplotlib
    import numpy
    import openpyxl

    from app.pearson_compute import compute_pearson_data
    from app.pearson_style import render_pearson_style

    selected = _pearson_settings(settings)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次分析已取消。")
    source_files = _python_matrix_source_files(source, dataset)
    before = _source_hashes(source_files)
    run_dir = _new_pearson_run_dir(dataset)
    settings_file = run_dir / "settings.csv"
    with settings_file.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows(selected.items())

    try:
        data_csv, details = compute_pearson_data(source, dataset, run_dir)
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。")
        if data_csv != run_dir / "plot_data.csv":
            raise PipelineError("Pearson 计算模块返回了无效的数据表路径。")
        if Path(details["source_workbook"]).resolve() != source_files[
            "source_workbook_md5"
        ][0].resolve():
            raise PipelineError("Pearson 计算模块使用的工作簿与已校验输入不一致。")
        outputs = render_pearson_style(
            data_csv,
            run_dir,
            title=selected["title"],
            case_group=details["case_group"],
            control_group=details["control_group"],
            dpi=int(float(selected["dpi"])),
            width_in=float(selected["width_in"]),
            height_in=float(selected["height_in"]),
            font_size=float(selected["font_size"]),
        )
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。")
        if _source_hashes(source_files) != before:
            raise PipelineError("Pearson 输入文件在运行期间发生变化。")
        manifest = {
            "status": "complete",
            "module": "graph_matrix",
            "stage": "graph_matrix",
            "kind": "pearson",
            "dataset": dataset,
            "calculation": "python",
            "renderer": "python",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_dir": str(source.run_dir),
            **before,
            **{key: str(value) for key, value in details.items()},
            "title": selected["title"],
            "dpi": selected["dpi"],
            "width_in": selected["width_in"],
            "height_in": selected["height_in"],
            "font_size": selected["font_size"],
            "python_version": sys.version.split()[0],
            "numpy_version": numpy.__version__,
            "openpyxl_version": openpyxl.__version__,
            "matplotlib_version": matplotlib.__version__,
            "settings_copy_md5": _md5(settings_file),
            "plot_data_md5": _md5(data_csv),
            "graph_png_md5": _md5(outputs["png"]),
            "graph_pdf_md5": _md5(outputs["pdf"]),
            "graph_svg_md5": _md5(outputs["svg"]),
        }
        info_file = run_dir / "run_info.tsv"
        with info_file.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(("key", "value"))
            writer.writerows(manifest.items())
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Python Pearson 运行失败：{exc}") from exc

    return RunResult(
        run_dir=run_dir,
        metrics=manifest,
        files={
            "图像 PNG": outputs["png"],
            "图像 PDF": outputs["pdf"],
            "图像 SVG": outputs["svg"],
            "绘图数据 CSV": data_csv,
            "参数快照 CSV": settings_file,
            "运行记录 TSV": info_file,
        },
        log=(f"Python Pearson 完成：{dataset}，{details['plotted_rows']} 个相关系数。"),
    )


def _run_python_qc(
    kind: str,
    source: RunResult,
    dataset: str,
    settings: dict[str, str],
    cancel_event: threading.Event | None,
) -> RunResult:
    import matplotlib
    import numpy
    import openpyxl

    from app.rsd_compute import compute_rsd_data, read_qc_input
    from app.rsd_style import render_rsd_style
    from app.sample_qc import draw_sample_qc
    from app.output_paths import new_run_dir

    selected = _qc_settings(kind, dataset, settings)
    custom = isinstance(source, CustomMatrix)
    if custom:
        selected.pop("qc_level", None)
    site_source = not custom and dataset == "acetyl" and (
        selected.get("rsd_rule") == RSD_COMPANY or selected.get("qc_level") == QC_SITE
    )
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次分析已取消。")
    source_files = _python_matrix_source_files(source, dataset)
    before = _source_hashes(source_files)
    run_dir = new_run_dir(kind, dataset=dataset, root=RUNS_DIR)
    settings_file = run_dir / "settings.csv"
    with settings_file.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows(selected.items())

    try:
        extra_files = {}
        if kind == "rsd":
            data_csv, details = compute_rsd_data(source, dataset, run_dir, selected["rsd_rule"])
            outputs = render_rsd_style(
                data_csv, run_dir,
                title=selected["title"] or (RSD_COMPANY if selected["rsd_rule"] == RSD_COMPANY else ""),
                case_group=details["case_group"], control_group=details["control_group"],
                dpi=int(float(selected["dpi"])),
                width_in=float(selected["width_in"]), height_in=float(selected["height_in"]),
                font_size=float(selected["font_size"]),
                detection_counts={
                    details[f"{role}_group"]: tuple(map(int, details[f"{role}_detection_counts"].split("|")))
                    for role in ("case", "control")
                },
                maximum_percent=60 if selected["rsd_rule"] == RSD_COMPANY else None,
            )
            extra_files["RSD 检出覆盖 CSV"] = run_dir / "rsd_coverage.csv"
        else:
            qc = read_qc_input(source, dataset, sites=site_source, sample_plot=True)
            data_csv, outputs, details = draw_sample_qc(qc, kind, run_dir, selected)
        if data_csv != run_dir / "plot_data.csv":
            raise PipelineError("质控模块返回了无效的数据表路径。")
        if not site_source and Path(details["source_workbook"]).resolve() != source_files[
            "source_workbook_md5"
        ][0].resolve():
            raise PipelineError("质控模块使用的工作簿与已校验输入不一致。")
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("本次分析已取消。")
        if _source_hashes(source_files) != before:
            raise PipelineError("质控输入文件在运行期间发生变化。")
        if _md5(Path(details["source_workbook"])) != details["source_workbook_md5"]:
            raise PipelineError("实际使用的强度表在绘图期间发生变化。")
        manifest = {
            "status": "complete",
            "module": "graph_matrix",
            "stage": "graph_matrix",
            "kind": kind,
            "dataset": dataset,
            "calculation": "python",
            "renderer": "python",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_dir": str(source.run_dir),
            **before,
            **{key: str(value) for key, value in details.items()},
            **selected,
            "python_version": sys.version.split()[0],
            "numpy_version": numpy.__version__,
            "openpyxl_version": openpyxl.__version__,
            "matplotlib_version": matplotlib.__version__,
            "settings_copy_md5": _md5(settings_file),
            "plot_data_md5": _md5(data_csv),
            "graph_png_md5": _md5(outputs["png"]),
            "graph_pdf_md5": _md5(outputs["pdf"]),
            "graph_svg_md5": _md5(outputs["svg"]),
        }
        if kind == "rsd":
            manifest["rsd_coverage_md5"] = _md5(extra_files["RSD 检出覆盖 CSV"])
        info_file = run_dir / "run_info.tsv"
        with info_file.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(("key", "value"))
            writer.writerows(manifest.items())
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Python 质控图运行失败：{exc}") from exc

    return RunResult(
        run_dir=run_dir,
        metrics=manifest,
        files={
            "图像 PNG": outputs["png"],
            "图像 PDF": outputs["pdf"],
            "图像 SVG": outputs["svg"],
            "绘图数据 CSV": data_csv,
            "参数快照 CSV": settings_file,
            "运行记录 TSV": info_file,
            **extra_files,
        },
        log=f"质控图完成：{kind}，{details['intensity_label']}，{details['plotted_rows']} 条绘图记录。",
    )


def _run_custom_heatmap(kind, source, dataset, settings, cancel_event):
    from app.matrix_input import finish
    with TemporaryDirectory(prefix='proms-custom-matrix-') as temp_name:
        temp = Path(temp_name)
        matrix_file = temp/'matrix.csv'
        with matrix_file.open('x',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow(('feature_id','gene','source_row',*[f'S{i}' for i in range(6)],'FC','P_value'))
            for i, values in enumerate(source.matrix):
                writer.writerow((source.ids[i],source.genes[i],source.row_numbers[i],
                                 *['NA' if math.isnan(x) else repr(float(x)) for x in values],
                                 'NA' if math.isnan(source.fc[i]) else repr(source.fc[i]),
                                 'NA' if math.isnan(source.p[i]) else repr(source.p[i])))
        with (temp/'samples.csv').open('x',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow(('column','sample','group'))
            writer.writerows((f'S{i}',sample,group) for i,(sample,group) in enumerate(zip(source.samples,source.groups)))
        _write_settings(temp/'source.csv',{'case':source.case,'control':source.control,
            'file':str(source.file),'sheet':source.sheet,**{k:str(v) for k,v in source.thresholds.items()}})
        _write_settings(temp/'settings.csv',{key:str(value) for key,value in settings.items()})
        result = _run_cli('run_graph_matrix.R', ['--kind',kind,'--dataset',dataset,
            '--source-dir',str(temp),'--settings',str(temp/'settings.csv'),'--input-mode','custom'],
            GRAPH_MATRIX_FILES,rscript=None,cancel_event=cancel_event,expected_stage='graph_matrix')
        source.verify()
        return finish(result,source)


@output_session
def run_matrix_graph(
    kind: str,
    source_dir: str | Path,
    dataset: str,
    settings: dict[str, str] | None = None,
    cancel_event: threading.Event | None = None,
    input_options: dict | None = None,
) -> RunResult:
    """Create one figure in a fresh run directory without modifying source files.

    PCA and the quality control figures use Python. The two heatmaps use R.
    """
    if kind not in GRAPH_KINDS:
        raise PipelineError(f"不支持的矩阵图类型：{kind}")
    if dataset not in GRAPH_DATASETS:
        raise PipelineError(f"不支持的数据类型：{dataset}")
    if not source_dir:
        raise PipelineError("请选择已完成的数据预处理结果目录。")
    settings = settings or {}
    if not isinstance(settings, dict):
        raise PipelineError("绘图设置必须是键值表。")
    if input_options is not None:
        from app.matrix_input import load_matrix
        source = load_matrix(
            source_dir, input_options, kind, cancel_event,
            rsd_rule=settings.get("rsd_rule", RSD_COMPLETE),
        )
    else:
        source = (
            load_preprocess_result(source_dir)
            if dataset == "protein"
            else load_acetyl_preprocess_result(source_dir)
        )
    allowed = {"title", "top_n", "dpi", "width_in", "height_in",
               "font_size", "ellipse_level"}
    if kind == "rsd":
        allowed.add("rsd_rule")
    if kind in SAMPLE_QC_KINDS and dataset == "acetyl":
        allowed.add("qc_level")
    unknown = set(settings) - allowed
    if unknown:
        raise PipelineError("未知矩阵图设置：" + "、".join(sorted(unknown)))
    if input_options is not None and kind.startswith('heatmap_'):
        return _run_custom_heatmap(kind, source, dataset, settings, cancel_event)
    if kind in ("rsd", *SAMPLE_QC_KINDS):
        result = _run_python_qc(kind, source, dataset, settings, cancel_event)
        if input_options is not None:
            from app.matrix_input import finish
            return finish(result, source)
        return result
    if input_options is not None:
        from app.matrix_input import finish
        runner = {'pca': _run_python_pca, 'pearson': _run_python_pearson}[kind]
        return finish(runner(source, dataset, settings, cancel_event), source)
    if kind == "pca":
        return _run_python_pca(source, dataset, settings, cancel_event)
    if kind == "pearson":
        return _run_python_pearson(source, dataset, settings, cancel_event)
    with TemporaryDirectory(prefix="proms-pass-matrix-") as temp_name:
        settings_file = Path(temp_name) / "settings.csv"
        _write_settings(settings_file, {key: str(value) for key, value in settings.items()})
        return _run_cli(
            "run_graph_matrix.R",
            ["--kind", kind, "--dataset", dataset,
             "--source-dir", str(source.run_dir),
             "--settings", str(settings_file)],
            GRAPH_MATRIX_FILES,
            rscript=None,
            cancel_event=cancel_event,
            expected_stage="graph_matrix",
        )

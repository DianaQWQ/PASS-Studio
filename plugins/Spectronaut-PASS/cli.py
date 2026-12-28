"""Command-line entry point for Report PASS (inspect & analyze)."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME_DIR = ROOT / "runtime"
if RUNTIME_DIR.is_dir():
    sys.path.insert(0, str(RUNTIME_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis_engine import AnalysisConfig
from pipeline import run_report_pipeline
from spectronaut_io import SPECIES_CATALOG, dataset_summary_payload
from report_io import load_report_source


def _load_groups_csv(path: Path, ds) -> list[dict]:
    delim = "\t" if path.suffix.lower() in {".tsv", ".txt"} else ","
    mapping: dict[str, dict] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle, delimiter=delim):
            low = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            col = low.get("column") or low.get("original column") or ""
            name = low.get("name") or low.get("sample") or ""
            grp = low.get("group") or low.get("condition") or ""
            inc = low.get("included", "1").lower() not in {"0", "false", "no", "n"}
            entry = {"name": name, "group": grp, "included": inc}
            if col:
                mapping[col] = entry
            if name:
                mapping[name] = entry

    assignments = []
    for col, sname, sug in zip(ds.raw_sample_columns, ds.sample_names, ds.suggested_groups):
        hit = mapping.get(col) or mapping.get(sname)
        if hit:
            assignments.append({
                "column": col,
                "name": hit["name"] or sname,
                "group": hit["group"],
                "included": hit["included"],
            })
        else:
            assignments.append({"column": col, "name": sname, "group": sug, "included": bool(sug)})
    return assignments


def main() -> int:
    parser = argparse.ArgumentParser(description="Report PASS CLI (DIA-NN / Spectronaut)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect DIA-NN or Spectronaut export (.zip / dir / .parquet) & upstream audit")
    p_ins.add_argument("source", type=Path)

    p_run = sub.add_parser("analyze", help="Run full ProMS PASS analysis and output V12 report + Excel tables")
    p_run.add_argument("source", type=Path)
    p_run.add_argument("--output", type=Path, required=True)
    p_run.add_argument("--groups", type=Path, help="Sample grouping CSV (columns: column/name, group, included)")
    p_run.add_argument("--compare", action="append", required=True, help="Comparison pair Case:Control (repeatable)")
    p_run.add_argument("--project-name", "--title", dest="title", default="", help="交付项目名称，用于命名 Results.html")
    p_run.add_argument("--species", default="", help="Latin species name, e.g. 'Mus musculus'")
    p_run.add_argument("--ttest", choices=["student", "welch"], default="student")
    p_run.add_argument("--sig", choices=["raw_p", "bh_fdr"], default="raw_p")
    p_run.add_argument("--up-fc", type=float, default=1.5)
    p_run.add_argument("--down-fc", type=float, default=0.667)
    p_run.add_argument("--p-threshold", type=float, default=0.05)
    p_run.add_argument("--min-nonzero", type=int, default=2)
    p_run.add_argument("--cross-norm", choices=["none", "median"], default="none")
    p_run.add_argument("--enrichment", choices=["string", "gprofiler", "david", "local", "none"], default="david")
    p_run.add_argument("--david-email", default="")
    p_run.add_argument("--local-enrichment", default="")
    p_run.add_argument("--no-ppi", action="store_true")
    p_run.add_argument("--ppi-score", type=int, choices=[400, 700], default=700, help="STRING PPI required_score (400=0.40, 700=0.70)")
    p_run.add_argument("--ppi-renderer", choices=["cytoscape", "matplotlib"], default="cytoscape")

    args = parser.parse_args()

    if args.command == "inspect":
        ds = load_report_source(args.source)
        print(json.dumps(dataset_summary_payload(ds, preview_rows=10), ensure_ascii=False, indent=2))
        return 0

    ds = load_report_source(args.source)
    if args.groups:
        assignments = _load_groups_csv(args.groups, ds)
    else:
        assignments = [
            {"column": col, "name": sname, "group": grp, "included": True}
            for col, sname, grp in zip(ds.raw_sample_columns, ds.sample_names, ds.suggested_groups)
        ]

    comparisons = []
    for spec in args.compare:
        if ":" in spec:
            c, t = spec.split(":", 1)
        elif " vs " in spec:
            c, t = spec.split(" vs ", 1)
        else:
            raise ValueError(f"无效的比较对格式：{spec}（请使用 Case:Control）")
        comparisons.append((c.strip(), t.strip()))

    sp_latin = args.species or ds.species.get("latin", "Mus musculus")
    sp_meta = SPECIES_CATALOG.get(sp_latin) or {}
    cfg = AnalysisConfig(
        comparisons=comparisons,
        sample_assignments=assignments,
        cross_run_norm=args.cross_norm,
        min_nonzero_per_group=args.min_nonzero,
        up_fc=args.up_fc,
        down_fc=args.down_fc,
        p_threshold=args.p_threshold,
        ttest_method=args.ttest,
        significance_metric=args.sig,
        species_latin=sp_latin,
        species_cn=sp_meta.get("cn", ds.species.get("cn", "")),
        species_taxid=int(sp_meta.get("taxid") or ds.species.get("taxid") or 10090),
        project_title=args.title,
        enrichment_mode=args.enrichment,
        david_email=args.david_email,
        local_enrichment_path=args.local_enrichment,
        enable_ppi=not args.no_ppi,
        ppi_score_threshold=args.ppi_score,
        use_cytoscape=(args.ppi_renderer == "cytoscape"),
    )

    def on_prog(stage: str, pct: int, msg: str) -> None:
        print(f"[{pct:3d}%] ({stage}) {msg}", file=sys.stderr, flush=True)

    result = run_report_pipeline(args.source, args.output, cfg, dataset=ds, progress=on_prog)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

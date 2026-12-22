"""Read the OXT measurements behind a saved ratio plot."""
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

from integration_updates import OXT_PROJECTS, read_report, revision_folder
import oxt
from ratio_plot import ordered_samples
from templates import read_json


def _number(value):
    return oxt.number(value) if value not in (None, "") else None


def _ion_key(row):
    return row["fragment"], int(row.get("product_charge") or 1)


def _peak_key(row):
    return row["replicate"], *_ion_key(row), row["label"]


def _read_backgrounds(document, rows, saved_at):
    """Recover legacy backgrounds only for traces that match the saved report."""
    if not rows:
        return {}
    try:
        stamp = document.stat().st_mtime_ns
        if stamp > saved_at:
            return {}
        root = ET.parse(document)
        if document.stat().st_mtime_ns != stamp:
            return {}
    except (OSError, ET.ParseError):
        return {}
    requested = {_peak_key(row): row for row in rows}
    fields = (("area", "area"), ("observed_rt", "retention_time"),
              ("start_rt", "start_time"), ("end_rt", "end_time"))
    backgrounds = {}
    for precursor in root.findall(".//peptide/precursor[@charge='1']"):
        label = precursor.get("isotope_label", "light")
        for transition in precursor.findall("transition"):
            ion = oxt.transition_name(transition)
            charge = int(transition.get("product_charge", "1"))
            for peak in transition.findall("transition_results/transition_peak"):
                key = peak.get("replicate"), ion, charge, label
                row = requested.get(key)
                if row and all(_number(row.get(column)) == _number(peak.get(attr)) for column, attr in fields):
                    value = _number(peak.get("background"))
                    if value is not None:
                        backgrounds[key] = value
    return backgrounds


def _legacy_backgrounds(folder, report, rows):
    missing = [row for row in rows if row.get("background") in (None, "")]
    if not missing:
        return {}
    backgrounds = {}
    changed = set()
    if report != folder:
        meta = read_json(report / "revision.json")
        sources = dict(meta.get("sources", {}))
        if meta.get("source"):
            sources["ms1" if meta["level"] == "MS1" else "ms2_auto"] = meta["source"]
        saved_at = (report / "fragments.csv").stat().st_mtime_ns
        for route, source in sources.items():
            recovered = _read_backgrounds(Path(source), [r for r in missing if r["route"] == route], saved_at)
            backgrounds.update({(route, *key): value for key, value in recovered.items()})
        changed = {(r["replicate"], "ms1" if r["level"] == "MS1" else "ms2_auto")
                   for r in read_report(report, "comparison.csv")}
    saved_at = (folder / "fragments.csv").stat().st_mtime_ns
    for route, project in OXT_PROJECTS.items():
        original = [r for r in missing if r["route"] == route and (r["replicate"], route) not in changed
                    and (route, *_peak_key(r)) not in backgrounds]
        recovered = _read_backgrounds(folder / project, original, saved_at)
        backgrounds.update({(route, *key): value for key, value in recovered.items()})
    return backgrounds


def _read_label_free_review(run, folder, revision):
    report = revision_folder(folder, revision) if revision else folder
    quant_rows = read_report(report, "quantification.csv")
    frag_rows = read_report(report, "fragments.csv")
    ions_by_key = defaultdict(list)
    for row in frag_rows:
        if row.get("quantitative", "是") != "是":
            continue
        ion, charge = _ion_key(row)
        ions_by_key[(row["replicate"], row["target_id"], row["route"])].append(dict(
            ion=ion,
            charge=charge,
            rank=int(row["selection_rank"]) if row.get("selection_rank") not in (None, "") else None,
            peak=dict(
                area=_number(row.get("area")),
                background=_number(row.get("background")),
                start=_number(row.get("start_rt")),
                end=_number(row.get("end_rt")),
                mz=_number(row.get("product_mz")),
                ppm=_number(row.get("mass_error_ppm")),
                points=int(float(row["points_across"])) if row.get("points_across") not in (None, "") else None,
            ),
        ))

    targets_meta = []
    seen_targets = set()
    samples_map = {}
    sample_order = []
    for row in quant_rows:
        tid = row["target_id"]
        if tid not in seen_targets:
            seen_targets.add(tid)
            targets_meta.append(dict(
                target_id=tid,
                protein_name=row.get("protein_name", tid),
                sequence=row["sequence"],
                charge=int(row["charge"]),
                precursor_mz=_number(row.get("precursor_mz")),
                expected_rt=_number(row.get("expected_rt")),
                mod_note=row.get("mod_note", ""),
            ))
        rep = row["replicate"]
        if rep not in samples_map:
            sample_order.append(rep)
            samples_map[rep] = dict(sample=row["sample"], replicate=rep, targets=[])
        routes = []
        for route, prefix in (("ms1", "ms1"), ("ms2_auto", "ms2")):
            ions = ions_by_key[(rep, tid, route)]
            routes.append(dict(
                route=route,
                area=_number(row.get(f"{prefix}_area")),
                background=_number(row.get(f"{prefix}_background")),
                rt=_number(row.get(f"{prefix}_rt")),
                start=_number(row.get(f"{prefix}_start")),
                end=_number(row.get(f"{prefix}_end")),
                ppm=_number(row.get(f"{prefix}_ppm")),
                status=row.get(f"{prefix}_integration_status", ""),
                ions=ions,
            ))
        samples_map[rep]["targets"].append(dict(
            target_id=tid,
            sequence=row["sequence"],
            charge=int(row["charge"]),
            mod_note=row.get("mod_note", ""),
            qc=row.get("qc", ""),
            routes=routes,
        ))
    samples = [samples_map[rep] for rep in sample_order]
    return dict(workflow="label_free", run_id=run["id"], revision=revision,
                targets=targets_meta, samples=samples)


def read_review(folder, revision=None):
    run = read_json(folder / "run.json")
    workflow = run.get("workflow")
    if workflow == "label_free" and run.get("status") == "complete":
        return _read_label_free_review(run, folder, revision)
    if workflow != "oxt" or run.get("status") != "complete":
        raise ValueError("请选择已完成定量的双路定量任务")
    report = revision_folder(folder, revision) if revision else folder
    quantification = ordered_samples(read_report(report, "quantification.csv"))
    quant_rows = {row["replicate"]: row for row in quantification}
    options = oxt.run_quantitation(run)
    selected = []
    for row in read_report(report, "fragments.csv"):
        route = row["route"]
        quant = quant_rows.get(row["replicate"])
        if not quant or row.get("charge") != "1" or row.get("label") not in oxt.LABELS:
            continue
        if "quantitative" in row:
            included = row["quantitative"] == "是"
        else:
            level = "ms1" if route == "ms1" else "ms2"
            default = options.get("ms1_ions", oxt.DEFAULT_MS1_IONS) if level == "ms1" else oxt.MS2_IONS
            saved = quant.get(f"{level}_selected_ions")
            ions = tuple(ion.rstrip("+⁺") for ion in saved.split("、")) if saved is not None else default
            included = row["fragment"] in ions
        if included:
            selected.append(row)
    backgrounds = _legacy_backgrounds(folder, report, selected)
    pairs = defaultdict(dict)
    for row in selected:
        route = row["route"]
        ion, charge = _ion_key(row)
        pair = pairs[row["replicate"], route].setdefault((ion, charge), dict(ion=ion, charge=charge))
        background = _number(row.get("background"))
        if background is None:
            background = backgrounds.get((route, *_peak_key(row)))
        pair[row["label"]] = {
            "area": _number(row.get("area")), "background": background,
            "start": _number(row.get("start_rt")), "end": _number(row.get("end_rt")),
            "mz": _number(row.get("product_mz")),
        }

    samples = []
    for row in quantification:
        routes = []
        for route in OXT_PROJECTS:
            ions = list(pairs[row["replicate"], route].values())
            for pair in ions:
                pair["ratio"] = oxt.ratio(pair.get("light", {}).get("area"), pair.get("heavy", {}).get("area"))
            summary = {name: _number(row.get(f"{route}_{name}")) for name in (
                "ratio", "light_area", "heavy_area", "light_rt", "heavy_rt",
                "light_start", "light_end", "heavy_start", "heavy_end",
            )}
            routes.append(dict(route=route, ions=ions, **summary))
        samples.append(dict(sample=row["sample"], replicate=row["replicate"], routes=routes))
    return dict(workflow="oxt", run_id=run["id"], revision=revision, samples=samples)

"""Reconstruct the shaded areas for a saved Skyline transition peak."""
from bisect import bisect_left, bisect_right
import csv
import math
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
from tempfile import TemporaryDirectory

from engine import HIDE
from inputs import canonical
from integration_updates import OXT_PROJECTS, revision_folder
from ms1_boundaries import savitzky_golay
import oxt
from ratio_review import read_review
from templates import read_json


def _matching_xics(path, replicate, route, pair):
    csv.field_size_limit(max(csv.field_size_limit(), 2_000_000))
    matches = {}
    ambiguous = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            label = row["IsotopeLabelType"]
            peak = pair.get(label)
            if (not peak or peak["mz"] is None or row["PrecursorCharge"] != "1"
                    or row["ProductCharge"] != str(pair["charge"])
                    or PureWindowsPath(row["FileName"]).stem != replicate
                    or row["FragmentIon"] != ("precursor" if route == "ms1" else pair["ion"])
                    or abs(float(row["ProductMz"]) - peak["mz"]) > 0.002):
                continue
            if label in matches:
                ambiguous.add(label)
            else:
                matches[label] = ([float(x) for x in row["Times"].split(",")],
                                  [float(x) for x in row["Intensities"].split(",")])
    return {label: xic for label, xic in matches.items() if label not in ambiguous}


def _matches_area(calculated, saved):
    # TSV times and intensities are rounded by Skyline when exported.
    return math.isclose(calculated, saved, rel_tol=0.002, abs_tol=0.01)


def _shaded_trace(peak, xic, low, high):
    if not xic or any(peak[field] is None for field in ("start", "end", "area", "background")):
        return None
    t, y = xic
    if (len(t) != len(y) or len(t) < 2 or not all(math.isfinite(v) for v in (*t, *y))
            or any(a >= b for a, b in zip(t, t[1:]))):
        return None
    start, end = peak["start"], peak["end"]
    left = min(range(len(t)), key=lambda i: abs(t[i] - start))
    right = min(range(len(t)), key=lambda i: abs(t[i] - end))
    if left >= right or max(abs(t[left] - start), abs(t[right] - end)) > 0.00005:
        return None
    times = t[left:right + 1]
    signal = y[left:right + 1]
    baseline = min(signal[0], signal[-1])
    clipped = [min(value, baseline) for value in signal]
    seconds_per_point = (times[-1] - times[0]) * 60 / (len(times) - 1)
    raw = (sum(signal) - (signal[0] + signal[-1]) / 2) * seconds_per_point
    background = (sum(clipped) - (clipped[0] + clipped[-1]) / 2) * seconds_per_point
    if not (_matches_area(background, peak["background"]) and _matches_area(raw - background, peak["area"])):
        # Some Skyline acquisition modes integrate without subtracting a baseline.
        raw_uneven = sum((end - start) * 30 * (a + b)
                         for start, end, a, b in zip(times, times[1:], signal, signal[1:]))
        if peak["background"] != 0 or not _matches_area(raw_uneven, peak["area"]):
            return None
        clipped = [0] * len(signal)
    if peak["background"] == 0:
        clipped = [0] * len(signal)

    first = max(0, bisect_left(t, low) - 1)
    stop = min(len(t), bisect_right(t, high) + 1)
    visible_times = t[first:stop]
    # Line the shaded polygon up with the exact two saved RTs, within export rounding.
    visible_times[left - first] = start
    visible_times[right - first] = end
    return dict(times=visible_times, intensities=y[first:stop],
                smoothed_intensities=savitzky_golay(y)[first:stop], background_curve=clipped,
                left=left - first, right=right - first)


def _export_xics(document, route, executable, scratch, replicate, pair):
    cache = document.with_suffix(".skyd")
    if not executable or not executable.is_file() or not cache.is_file() or not document.is_file():
        return {}
    with TemporaryDirectory(prefix="review-xic-", dir=scratch) as temp:
        work = Path(temp)
        copy = work / document.name
        shutil.copyfile(document, copy)
        shutil.copyfile(cache, copy.with_suffix(".skyd"))
        path = work / "chromatograms.tsv"
        option = "--chromatogram-precursors" if route == "ms1" else "--chromatogram-products"
        result = subprocess.run([str(executable), f"--in={copy}", f"--chromatogram-file={path}", option],
                                cwd=work, capture_output=True, timeout=45, creationflags=HIDE)
        if result.returncode or not path.is_file():
            return {}
        return _matching_xics(path, replicate, route, pair)


def _source_documents(folder, revision, route):
    if revision:
        meta = read_json(revision_folder(folder, revision) / "revision.json")
        level = "MS1" if route == "ms1" else "MS2"
        source = meta.get("source") if meta.get("level") == level else meta.get("sources", {}).get(route)
        if source:
            yield Path(source)
    yield folder / OXT_PROJECTS[route]


def _matching_label_free_xic(path, replicate, route, target_entry, ion_entry):
    csv.field_size_limit(max(csv.field_size_limit(), 10_000_000))
    peak = ion_entry["peak"]
    if peak["mz"] is None:
        return None
    want_cseq = canonical(target_entry["sequence"])
    want_prec_z = str(target_entry["charge"])
    want_prod_z = str(ion_entry["charge"])
    want_frag = "precursor" if route == "ms1" else ion_entry["ion"]
    matched = None
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if (PureWindowsPath(row["FileName"]).stem != replicate
                    or row["PrecursorCharge"] != want_prec_z
                    or row.get("ProductCharge", want_prod_z) != want_prod_z
                    or row["FragmentIon"] != want_frag
                    or canonical(row["PeptideModifiedSequence"]) != want_cseq
                    or abs(float(row["ProductMz"]) - peak["mz"]) > 0.003):
                continue
            if matched is not None:
                return None
            matched = ([float(x) for x in row["Times"].split(",") if x],
                       [float(x) for x in row["Intensities"].split(",") if x])
    return matched


def _export_label_free_xic(document, route, executable, scratch, replicate, target_entry, ion_entry):
    cache = document.with_suffix(".skyd")
    if not executable or not executable.is_file() or not cache.is_file() or not document.is_file():
        return None
    with TemporaryDirectory(prefix="review-xic-", dir=scratch) as temp:
        work = Path(temp)
        copy = work / document.name
        shutil.copyfile(document, copy)
        shutil.copyfile(cache, copy.with_suffix(".skyd"))
        path = work / "chromatograms.tsv"
        option = "--chromatogram-precursors" if route == "ms1" else "--chromatogram-products"
        result = subprocess.run([str(executable), f"--in={copy}", f"--chromatogram-file={path}", option],
                                cwd=work, capture_output=True, timeout=60, creationflags=HIDE)
        if result.returncode or not path.is_file():
            return None
        return _matching_label_free_xic(path, replicate, route, target_entry, ion_entry)


def _read_label_free_preview(folder, data, revision, replicate, route, ion, charge, target_id, executable, scratch):
    sample = next((s for s in data["samples"] if s["replicate"] == replicate), None)
    if sample is None:
        raise ValueError("此积分版本中没有该样品")
    target_entry = next(
        (t for t in sample["targets"] if (target_id is None or t["target_id"] == target_id)),
        None,
    )
    if target_entry is None:
        raise ValueError("此积分版本中没有该目标前体")
    route_entry = next((r for r in target_entry["routes"] if r["route"] == route), None)
    ion_entry = next(
        (item for item in (route_entry["ions"] if route_entry else ())
         if item["ion"] == ion and item["charge"] == charge),
        None,
    )
    if ion_entry is None:
        raise ValueError("此积分版本中没有该入选离子")

    peak = ion_entry["peak"]
    drawable = (all(peak[field] is not None for field in ("start", "end", "area", "background"))
                and peak["start"] < peak["end"])
    curve = None
    low, high = None, None
    if drawable:
        start, end = peak["start"], peak["end"]
        margin = max((end - start) * 0.25, 0.02)
        low, high = start - margin, end + margin
        document = folder / OXT_PROJECTS[route]
        try:
            xic = _matching_label_free_xic(document.with_name("chromatograms.tsv"), replicate, route, target_entry, ion_entry)
            if xic is not None:
                curve = _shaded_trace(peak, xic, low, high)
        except (OSError, ValueError, KeyError, csv.Error):
            pass
        if curve is None:
            for source in _source_documents(folder, revision, route):
                try:
                    xic = _export_label_free_xic(source, route, executable, scratch, replicate, target_entry, ion_entry)
                    if xic is not None:
                        curve = _shaded_trace(peak, xic, low, high)
                        if curve is not None:
                            break
                except (OSError, ValueError, KeyError, csv.Error, subprocess.TimeoutExpired):
                    continue
    return dict(workflow="label_free", low=low, high=high,
                traces=[dict(label="target", peak=peak, curve=curve)])


def read_preview(folder, revision, replicate, route, ion, charge, executable, scratch, target_id=None):
    data = read_review(folder, revision)
    if data.get("workflow") == "label_free":
        return _read_label_free_preview(folder, data, revision, replicate, route, ion, charge,
                                        target_id, executable, scratch)
    pair = next((p for sample in data["samples"] if sample["replicate"] == replicate
                 for item in sample["routes"] if item["route"] == route
                 for p in item["ions"] if p["ion"] == ion and p["charge"] == charge), None)
    if pair is None:
        raise ValueError("此积分版本中没有该入选离子")

    peaks = {label: pair[label] for label in oxt.LABELS if label in pair}
    drawable = {label: peak for label, peak in peaks.items()
                if all(peak[field] is not None for field in ("start", "end", "area", "background"))
                and peak["start"] < peak["end"]}
    curves = {}
    low, high = None, None
    if drawable:
        start = min(peak["start"] for peak in drawable.values())
        end = max(peak["end"] for peak in drawable.values())
        margin = max((end - start) * 0.18, 0.01)
        low, high = start - margin, end + margin

        def add_curves(xics):
            for label, peak in drawable.items():
                if label not in curves:
                    trace = _shaded_trace(peak, xics.get(label), low, high)
                    if trace is not None:
                        curves[label] = trace

        document = folder / OXT_PROJECTS[route]
        try:
            add_curves(_matching_xics(document.with_name("chromatograms.tsv"), replicate, route, pair))
        except (OSError, ValueError, KeyError, csv.Error):
            pass
        for source in _source_documents(folder, revision, route):
            if len(curves) == len(drawable):
                break
            try:
                add_curves(_export_xics(source, route, executable, scratch, replicate, pair))
            except (OSError, ValueError, KeyError, csv.Error, subprocess.TimeoutExpired):
                continue

    return dict(workflow="oxt", low=low, high=high, traces=[
        dict(label=label, peak=peaks.get(label), curve=curves.get(label)) for label in oxt.LABELS
    ])

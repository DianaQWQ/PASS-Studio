"""Reconstruct the shaded areas for a saved Skyline transition peak."""
from bisect import bisect_left, bisect_right
import csv
import math
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
from tempfile import TemporaryDirectory

from engine import HIDE
from integration_updates import OXT_PROJECTS, revision_folder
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
    return dict(times=visible_times, intensities=y[first:stop], background_curve=clipped,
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


def read_preview(folder, revision, replicate, route, ion, charge, executable, scratch):
    data = read_review(folder, revision)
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

    return dict(low=low, high=high, traces=[
        dict(label=label, peak=peaks.get(label), curve=curves.get(label)) for label in oxt.LABELS
    ])

"""Cross-check the supplied targets and the saved Skyline project against app reports."""
import argparse
import csv
import math
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import closing
from pathlib import Path

from engine import csv_out, verify_replicates
from inputs import canonical, read_reference, read_targets
from templates import read_json


def verify_targets(csv_file, reference, samples, evidence):
    targets = read_targets(csv_file)
    refs = read_reference(reference)
    assert len(targets) == len(refs) == 57
    assert len({t["plain"] for t in targets}) == 52
    acquisition = {}
    for folder in samples:
        with closing(sqlite3.connect((folder / "analysis.tdf").as_uri() + "?mode=ro&immutable=1",
                                     uri=True)) as db:
            acquisition[folder.stem] = db.execute(
                "SELECT Charge, MonoisotopicMz, Time/60, OneOverK0 FROM PrmTargets").fetchall()
    audit = []
    for target in targets:
        key = canonical(target["sequence"]), target["charge"]
        skyline_mz, = refs[key]
        delta = abs(target["mz"] - skyline_mz)
        assert delta <= 0.00004, (key, delta)
        row = {k: target[k] for k in ("plain", "sequence", "charge", "mz", "calculated_mz", "rt", "im")}
        row.update(skyline_mz=skyline_mz, abs_delta_mz=delta)
        for sample, precursors in acquisition.items():
            matches = [p for p in precursors if p[0] == target["charge"]
                       and abs(p[1] - target["mz"]) < 0.0001]
            assert len(matches) == 1, (sample, key)
            z, mz, rt, im = matches[0]
            assert abs(rt - target["rt"]) < 1e-4 and abs(im - target["im"]) < 1e-6, (sample, key)
            row.update({f"{sample}_mz": mz, f"{sample}_rt": rt, f"{sample}_1_K0": im})
        audit.append(row)
    csv_out(evidence / "precursor-audit.csv", audit)
    print(f"52 peptides / 57 precursors, max reference delta {max(r['abs_delta_mz'] for r in audit):.8f} m/z")


def verify_run(folder, evidence):
    run = read_json(folder / "run.json")
    assert run["status"] == "complete" and run["completed"] == run["total"] == 2
    assert len(run["commands"]) == 5 and all(c["exit_code"] == 0 for c in run["commands"])
    project, = run["projects"]
    replicates = project["replicates"]
    sky = folder / project["path"]
    verify_replicates(sky, list(zip(replicates, run["samples"])))
    with (folder / "fragments.csv").open(encoding="utf-8-sig", newline="") as f:
        fragments = list(csv.DictReader(f))
    with (folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as f:
        summary = list(csv.DictReader(f))
    assert len(summary) == 114
    assert len(fragments) == run["fragment_rows"]
    sky_areas = {}
    root = ET.parse(sky).getroot()
    for pep in root.findall(".//peptide"):
        for precursor in pep.findall("precursor"):
            for peak in precursor.findall("precursor_results/precursor_peak"):
                key = (peak.get("replicate"), canonical(pep.get("modified_sequence")),
                       int(precursor.attrib["charge"]))
                assert key not in sky_areas
                sky_areas[key] = float(peak.get("area", "0"))
    rows = []
    for item in summary:
        assert "离子对待复核" in item["qc"]
        key = item["replicate"], canonical(item["sequence"]), int(item["charge"])
        if item["ms2_area"]:
            area = float(item["ms2_area"])
            sky_area = sky_areas[key]
            assert math.isclose(area, sky_area, rel_tol=1e-6), (key, area, sky_area)
            rows.append(dict(replicate=key[0], sequence=key[1], charge=key[2], ms2_area=area,
                             skyline_peak_area=sky_area, delta=area - sky_area))
    assert len(rows) >= 2
    csv_out(evidence / "integration-audit.csv", rows)
    print(f"{len(replicates)} replicates / {len(fragments)} fragments / {len(summary)} precursor rows")
    print(f"{len(rows)} precursor sums match saved Skyline peak XML within 1 ppm relative")
    print("QC", dict(Counter(item["qc"] for item in summary)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("samples", nargs=2, type=Path)
    args = parser.parse_args()
    evidence = args.run / "verification"
    evidence.mkdir(exist_ok=True)
    verify_targets(args.csv, args.reference, args.samples, evidence)
    verify_run(args.run, evidence)

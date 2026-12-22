"""Open Skyline projects containing the ions selected for quantification."""
import hashlib
import shutil
import subprocess
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from engine import HIDE, decode, verify_replicates
from integration_updates import OXT_PROJECTS, project_source
import label_free
import oxt
from skyline_view import ensure_tiled_view
from templates import read_json, write_json, write_xml


VIEW_FORMAT = 2


def selections(folder, project_path):
    run = read_json(folder / "run.json")
    workflow = run.get("workflow")
    route = next((key for key, path in OXT_PROJECTS.items() if path == Path(project_path).as_posix()), None)
    project = next((p for p in run["projects"] if Path(p["path"]).as_posix() == OXT_PROJECTS.get(route)), None)
    if project is None or workflow not in ("oxt", "label_free") or run["status"] != "complete":
        raise ValueError("请先选择已完成的双路 Skyline 工程")
    source = project_source(folder, route)
    samples = {Path(sample["path"]).stem: sample for sample in run["samples"]}
    replicates = [(name, samples[name]) for name in project["replicates"]]
    verify_replicates(source, replicates)
    document = source.read_bytes()
    if workflow == "label_free":
        ms2_top = (run.get("quantitation") or {}).get("ms2_top", 6)
        ions = ("M",) if route == "ms1" else (f"Top-{ms2_top} 碎片",)
        group = {
            "workflow": "label_free",
            "replicate": replicates[0][0],
            "ions": ions,
            "samples": [label_free.sample_name(sample) for _, sample in replicates],
            "members": replicates,
            "selected": {},
        }
        return route, source, document, [group]
    results, _ = oxt.read_run_integrations(BytesIO(document), replicates, route, oxt.run_quantitation(run))
    groups = {}
    for name, sample in replicates:
        selected = tuple(results[name]["heavy"]["areas"])
        ions = tuple(sorted(selected))
        if not ions:
            continue
        group = groups.setdefault(ions, {"workflow": "oxt", "replicate": name, "ions": ions, "samples": [],
                                         "members": [], "selected": {}})
        group["samples"].append(oxt.sample_name(sample))
        group["members"].append((name, sample))
        group["selected"][name] = selected
    return route, source, document, list(groups.values())


def select_group(folder, project_path, replicate=None):
    route, source, document, groups = selections(folder, project_path)
    if not groups:
        raise ValueError("此工程暂无入选离子")
    if groups[0].get("workflow") == "label_free":
        return route, source, document, groups[0]
    group = groups[0] if replicate is None else next((g for g in groups if replicate in g["selected"]), None)
    if group is None:
        raise ValueError("所选样品暂无入选离子")
    return route, source, document, group


def _filter_document(root, names, ions):
    peptide, = root.findall(".//peptide")
    for precursor in peptide.findall("precursor"):
        if precursor.get("charge") != "1":
            peptide.remove(precursor)
            continue
        precursor.set("auto_manage_children", "false")
        for transition in precursor.findall("transition"):
            if oxt.transition_name(transition) not in ions or transition.get("product_charge", "1") != "1":
                precursor.remove(transition)
            else:
                transition.set("quantitative", "true")
    measured = root.find("./settings_summary/measured_results")
    for replicate in measured.findall("replicate"):
        if replicate.get("name") not in names:
            measured.remove(replicate)
    for tag in ("peptide_results", "precursor_results", "transition_results"):
        for results in root.iter(tag):
            for peak in list(results):
                if peak.get("replicate") not in names:
                    results.remove(peak)


def _verify_view(path, members, ions, *, allow_extra=False):
    verify_replicates(path, members)
    kept = {}
    for precursor in ET.parse(path).findall(".//peptide/precursor"):
        label = precursor.get("isotope_label", "light")
        kept[precursor.get("charge"), label] = {
            oxt.transition_name(t) for t in precursor.findall("transition") if t.get("product_charge", "1") == "1"
        }
    expected = {("1", label): set(ions) for label in oxt.LABELS}
    if allow_extra:
        if any(not choices <= kept.get(key, set()) for key, choices in expected.items()):
            raise ValueError("请在 Skyline 勾回原先入选的轻、重标离子")
    elif kept != expected:
        raise ValueError("入选离子工程的目标与所选离子不一致")


def _existing_view(parent, key, filename, members, ions, *, is_label_free=False):
    candidates = [d / filename for d in (parent / key, *parent.glob(f"{key}-*"))]
    candidates = sorted((p for p in candidates if p.is_file()), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in candidates:
        try:
            if is_label_free:
                verify_replicates(path, members, require_cache=False)
            else:
                _verify_view(path, members, ions, allow_extra=True)
        except (OSError, ET.ParseError, ValueError):
            continue
        return path
    return None


def bind_view(destination_root, route, group, path):
    index = destination_root / route / "opened-views.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    bindings = read_json(index) if index.is_file() else {}
    bindings[group["replicate"]] = str(path.resolve())
    write_json(index, bindings)


def group_view(destination_root, executable, selection, *, create=False):
    route, source, document, group = selection
    is_label_free = group.get("workflow") == "label_free"
    ions, members = group["ions"], group["members"]
    names = {name for name, _ in members}
    cache = source.with_suffix(".skyd")
    stamp = cache.stat()
    inputs = VIEW_FORMAT, ions, sorted(names), stamp.st_size, stamp.st_mtime_ns
    key = hashlib.sha256(document + repr(inputs).encode()).hexdigest()[:20]
    level = "MS1" if route == "ms1" else "MS2"
    parent = (destination_root / route).resolve()
    filename = f"{level}-selected.sky"
    index = parent / "opened-views.json"
    bound = read_json(index).get(group["replicate"]) if index.is_file() else None
    if bound:
        path = Path(bound)
        if path.is_file():
            if create:
                if is_label_free:
                    verify_replicates(path, members, require_cache=False)
                else:
                    _verify_view(path, members, ions, allow_extra=True)
                ensure_tiled_view(path)
            return path
    existing = _existing_view(parent, key, filename, members, ions, is_label_free=is_label_free)
    if existing is not None:
        if create:
            ensure_tiled_view(existing)
        return existing
    if not create:
        raise ValueError("请先点「查看入选离子」打开这组样品的工程，保存后再更新")
    destination = parent / key
    if destination.exists():
        destination = parent / f"{key}-{uuid4().hex[:8]}"
    final = destination / filename
    if is_label_free:
        parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="skyline-view-", dir=parent) as temporary:
            output = Path(temporary).resolve() / "view"
            output.mkdir()
            copied = output / filename
            copied.write_bytes(document)
            shutil.copyfile(cache, copied.with_suffix(".skyd"))
            current = cache.stat()
            if (current.st_size, current.st_mtime_ns) != (stamp.st_size, stamp.st_mtime_ns) or source.read_bytes() != document:
                raise ValueError("Skyline 工程正在保存，请保存完成后再查看入选离子")
            verify_replicates(copied, members)
            ensure_tiled_view(copied)
            if output.resolve().parent.parent != parent or destination.resolve().parent != parent:
                raise ValueError("入选离子工程路径超出结果目录")
            try:
                output.rename(destination)
            except FileExistsError:
                verify_replicates(final, members)
        return final
    if not executable or not executable.is_file():
        raise ValueError("找不到 SkylineCmd，请在参数模板中设置路径")
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="skyline-view-", dir=parent) as temporary:
        staging = Path(temporary).resolve()
        staged = staging / "filtered.sky"
        output = staging / "view"
        output.mkdir()
        root = ET.fromstring(document)
        _filter_document(root, names, set(ions))
        write_xml(root, staged)
        shutil.copyfile(cache, staged.with_suffix(".skyd"))
        current = cache.stat()
        if (current.st_size, current.st_mtime_ns) != (stamp.st_size, stamp.st_mtime_ns) or source.read_bytes() != document:
            raise ValueError("Skyline 工程正在保存，请保存完成后再查看入选离子")
        # Retain the extracted chromatograms for ions that can be added back in Skyline.
        launch = [str(executable), f"--in={staged}", f"--out={output / filename}"]
        try:
            result = subprocess.run(launch, cwd=staging, creationflags=HIDE, capture_output=True, timeout=45)
        except subprocess.TimeoutExpired as error:
            raise ValueError("生成入选离子工程超时") from error
        if result.returncode or not (output / filename).is_file():
            detail = decode(result.stdout + result.stderr).strip().splitlines()
            raise ValueError(f"Skyline 无法生成入选离子工程。{detail[-1] if detail else ''}")
        _verify_view(output / filename, members, ions)
        ensure_tiled_view(output / filename)
        if output.resolve().parent.parent != parent or destination.resolve().parent != parent:
            raise ValueError("入选离子工程路径超出结果目录")
        try:
            output.rename(destination)
        except FileExistsError:
            _verify_view(final, members, ions)
    return final

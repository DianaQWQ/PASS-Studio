"""Human-readable result folders, preserving the immutable technical runs.

Constructing or importing this module never writes to disk. Each published
task.json is authoritative; index.json is a replaceable convenience index.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import stat
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from app.recycle_bin import recycle

if TYPE_CHECKING:
    from app.proteomics import RunResult

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_IMAGES = {".png": "PNG", ".pdf": "PDF", ".svg": "SVG"}
_DATA = {".csv", ".tsv", ".xlsx", ".xls", ".json", ".txt", ".log", ".html"}
_RECORDS = {
    "run_info.tsv", "settings.csv", "analysis.csv", "plot.csv",
    "analysis_settings.csv", "plot_settings.csv", "plot-settings.csv",
    "plot_parameters.json", "batch_summary.json", "batch_summary.csv",
    "batch_index.csv", "batch.log", "module.json", "preflight.json", "quality.json", "input-provenance.json", "sample-display.csv",
}
_SOURCE_NAMES = {"source", "sources", "input", "inputs", "raw", "original", "source_snapshot"}
_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)
_DATASET_LABELS = {"general":"通用绘图","custom":"自定义基因集","protein": "蛋白组", "acetyl": "乙酰化组", "joint": "联合分析",
                   "other": "其他", "batch": "批处理", "site": "乙酰化位点"}
_DATASET_ALIASES = {label: key for key, label in _DATASET_LABELS.items()}
_DATASET_ALIASES.update({"蛋白质组": "protein", "proteomics": "protein", "acetylomics": "acetyl",
                         "乙酰化蛋白组": "acetyl", "联合": "joint", "批量处理": "batch", "批量": "batch"})


def _dataset_key(value: str) -> str:
    original = str(value)
    folded = original.strip().casefold()
    return _DATASET_ALIASES.get(folded, folded if folded in _DATASET_LABELS else original)


class _NativePath(type(Path())):
    """Use extended Windows paths for I/O while displaying ordinary paths.

    A deeply nested user-selected library must work even when Windows has not
    enabled long paths for the current Python process. Path operations retain
    this subclass, so descendants and atomic temporary files are covered too.
    """
    def __fspath__(self) -> str:
        value = str(self)
        if os.name == "nt" and os.path.isabs(value) and not value.startswith("\\\\?\\"):
            return "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value
        return value

    # Python 3.13's Path scanning methods stringify their root before calling
    # scandir. Keep the extended prefix at that I/O boundary as well.
    def iterdir(self):
        with os.scandir(os.fspath(self)) as entries:
            for entry in entries:
                yield self / entry.name

    def glob(self, pattern, **kwargs):
        for path in Path(os.fspath(self)).glob(pattern, **kwargs):
            yield _path(path)

    def rglob(self, pattern, **kwargs):
        for path in Path(os.fspath(self)).rglob(pattern, **kwargs):
            yield _path(path)


def _path(value: str | Path) -> Path:
    value = str(value)
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return _NativePath(str(Path(value).expanduser().resolve()))


def native_path(path: str | Path) -> Path:
    """Return a readable Path with Windows long-path I/O support for previews.

    Keep this Path object when opening or checking archived files; converting
    it back to a plain Path discards the extra Windows filesystem support.
    str(path) remains a normal absolute path suitable for display.
    """
    return _path(path)


def _identity(value: str | Path) -> str:
    return os.path.normcase(str(_path(value))).casefold()


def _component(value: object, default: str = "未命名", limit: int = 64) -> str:
    """Keep Chinese names; retain a digest when sanitization loses information."""
    original = str(value).strip() or default
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", original).strip(" .") or default
    if _RESERVED.match(clean):
        clean = "_" + clean
    changed = clean != original or len(clean) > limit
    clean = clean[:limit].rstrip(" .")
    if changed:
        clean += "~" + hashlib.sha256(original.encode("utf-8")).hexdigest()[:8]
    return clean


def _jsonable(value):
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_name(".write-" + uuid.uuid4().hex[:12])
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _manifest(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames != ["key", "value"]:
            raise ValueError("运行记录应包含 key、value 两列")
        result = {}
        for row in reader:
            if not row.get("key") or row.get("value") is None:
                raise ValueError("运行记录包含不完整的行")
            result[row["key"]] = row["value"]
        return result


def _graph_label(label: str, fallback: str) -> str:
    return re.sub(r"\s*[-_·]?\s*(PNG|PDF|SVG)\s*$", "", label, flags=re.I).strip() or fallback


def _is_source(path: Path, run_dir: Path, metrics: dict) -> bool:
    """Never copy raw snapshots or original inputs, including declared inputs."""
    try:
        relative = path.relative_to(run_dir)
    except ValueError:
        return True
    if any(part.casefold() in _SOURCE_NAMES for part in relative.parts[:-1]):
        return True
    if path.stem.casefold() in _SOURCE_NAMES or re.match(r"^(source|original|raw)[_-]", path.name, re.I):
        return True
    for key, value in metrics.items():
        if not isinstance(value, (str, Path)) or not value:
            continue
        key = str(key).casefold()
        if key.endswith("_input") or key in {"input_file", "input_path", "source_file", "source_snapshot", "workbook", "ace_file", "pro_file"}:
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = run_dir / candidate
            if _identity(candidate) == _identity(path):
                return True
    return False


def _fresh_name(folder: Path, stem: str, suffix: str) -> Path:
    used = {entry.name.casefold() for entry in folder.iterdir()}
    name = _component(stem, "结果图")
    candidate = folder / (name + suffix)
    index = 2
    while candidate.name.casefold() in used:
        candidate = folder / f"{name}_{index}{suffix}"
        index += 1
    return candidate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _image_folder(images: list[str], fallback: Path) -> str:
    for extension in (".png", ".pdf", ".svg"):
        for image in images:
            if Path(image).suffix.lower() == extension:
                return str(Path(image).parent)
    return str(fallback)


from app.david_timing import timed_step

@timed_step('结果网页导出')
def _report(task: dict, destination: Path) -> None:
    from app.result_figures import write_figure_report
    write_figure_report(task, destination)


class ResultsLibrary:
    def __init__(self, root: Path):
        self.root = _path(root)
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(_identity(self.root), threading.RLock())

    def project_folder(self, project: str) -> Path:
        """Return the safe project path without creating it."""
        return self.root / _component(project, "默认项目")

    def _load_tasks(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        tasks = []
        for path in self.root.glob("*/*/*/task.json"):
            if any(part.startswith(".pending-") for part in path.relative_to(self.root).parts):
                continue
            try:
                task = json.loads(path.read_text(encoding="utf-8"))
                required = {"id", "project", "dataset", "title", "created_at", "status", "folder", "images", "source_dirs", "legacy", "warnings"}
                if not isinstance(task, dict) or not required.issubset(task):
                    continue
                if not all(isinstance(task[key], str) for key in ("id", "project", "dataset", "title", "created_at", "status", "folder")):
                    continue
                if not all(isinstance(task[key], list) for key in ("images", "source_dirs", "warnings")):
                    continue
                if not all(isinstance(value, str) for key in ("images", "source_dirs", "warnings") for value in task[key]):
                    continue
                task["dataset"] = _dataset_key(task["dataset"])
                if not task["legacy"]:
                    # A library can be moved or copied as a whole. Resolve its
                    # archived outputs against this actual task.json location;
                    # technical runs and input references retain their origins.
                    old_folder = Path(task["folder"])
                    def relocate(value):
                        from app.path_relocation import resolve_reference
                        mapped=resolve_reference(str(value))
                        if mapped!=str(value):return mapped
                        try:
                            return str(path.parent / Path(value).relative_to(old_folder))
                        except (TypeError, ValueError):
                            try:
                                candidate=self.root/Path(value).relative_to(old_folder.parents[2])
                                if candidate.exists():return str(candidate)
                            except (TypeError,ValueError,IndexError):pass
                            return value
                    task["images"] = [relocate(value) for value in task["images"]]
                    if task.get("storage_mode") == "direct":
                        task["source_dirs"] = [relocate(value) for value in task["source_dirs"]]
                        for record in task.get("records", []):
                            if isinstance(record, dict) and "source_dir" in record:record["source_dir"] = relocate(record["source_dir"])
                    if "image_folder" in task:
                        task["image_folder"] = relocate(task["image_folder"])
                    for figure in task.get("figures", []):
                        if not isinstance(figure, dict):
                            continue
                        if "source_dir" in figure:
                            figure["source_dir"] = relocate(figure["source_dir"])
                        for field in ('gene_list','gene_list_source'):
                            if figure.get(field):figure[field]=relocate(figure[field])
                        for field in ("files", "sources"):
                            if isinstance(figure.get(field), dict):
                                figure[field] = {key: relocate(value) for key, value in figure[field].items()}
                    for record in task.get("records", []):
                        if not isinstance(record, dict):
                            continue
                        for file in record.get("files", []):
                            if isinstance(file, dict) and (file.get("copied") or file.get("in_place") or file.get('reused')) and "path" in file:
                                file["path"] = relocate(file["path"])
                                if (file.get("in_place") or file.get('reused')) and "source" in file:file["source"] = relocate(file["source"])
                    task["folder"] = str(path.parent)
                task["metadata_folder"] = str(path.parent)
                task.setdefault("image_folder", _image_folder(task["images"], Path(task["folder"])))
                tasks.append(task)
            except (OSError, ValueError, TypeError):
                continue
        return tasks

    def _index(self) -> None:
        _write_json(self.root / "index.json", {"schema_version": 1, "tasks": self._load_tasks()})

    def recycle_task(self, project: str, task_id: str, displayed_folder: str) -> None:
        """Recycle a published, owned task folder after checking the confirmed location."""
        with self._lock:
            tasks = self._load_tasks()
            matches = [task for task in tasks if task['id'] == task_id and task['project'] == project]
            if len(matches) != 1:
                raise ValueError('找不到唯一的结果任务，请刷新结果库后重试。')
            task = matches[0]
            if task['legacy'] or task['status'] not in {'complete', 'partial', 'failed', 'cancelled', 'missing'}:
                raise ValueError('只能删除结果库中本软件生成且已结束的任务。')
            folder = _NativePath(task['metadata_folder'])
            parent = self.project_folder(project) / _component(_DATASET_LABELS.get(task['dataset'], task['dataset']), '未分类数据')
            if (not Path(displayed_folder).is_absolute() or Path(displayed_folder) != folder
                    or folder.parent != parent or folder != Path(task['folder'])):
                raise ValueError('结果目录已变化，请刷新并重新确认。')
            for path in (parent.parent, parent, folder):
                self._check_result_path(path)

            pending = [folder]
            while pending:
                for entry in pending.pop().iterdir():
                    if stat.S_ISDIR(self._check_result_path(entry).st_mode):
                        pending.append(entry)

            for other in tasks:
                own_task = other['metadata_folder'] == task['metadata_folder']
                if own_task:
                    owner = folder
                elif other['legacy']:
                    continue
                else:
                    owner = _NativePath(other['metadata_folder'])
                if self._configured_input_in(folder, owner):
                    if own_task:
                        raise ValueError('结果目录包含本次任务的原始输入，无法删除。')
                    raise ValueError(f'结果仍被任务「{other["title"]}」引用。请先处理引用此结果的任务。')
                if not own_task and any(Path(source).is_relative_to(folder) for source in other['source_dirs']):
                    raise ValueError(f'结果仍被任务「{other["title"]}」引用。请先处理引用此结果的任务。')

            recycle(folder)
            try:
                self._index()
            except OSError:
                pass  # The task.json files, rather than the convenience index, drive history.

    @staticmethod
    def _check_result_path(path):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('结果目录包含链接或联接点，无法确认结果归属。')
        return info

    @staticmethod
    def _configured_input_in(folder, owner):
        def contains(value):
            if isinstance(value, dict):
                return any(contains(item) for item in value.values())
            if isinstance(value, list):
                return any(contains(item) for item in value)
            if not isinstance(value, str):
                return False
            if value.startswith('{'):
                try:
                    return contains(json.loads(value))
                except ValueError:
                    return False
            return Path(value).is_absolute() and Path(os.path.normpath(value)).is_relative_to(folder)

        for name in ('analysis-config.json', 'batch-config.json', 'custom-config.json'):
            try:
                config = json.loads((owner / name).read_text(encoding='utf-8-sig'))
            except (FileNotFoundError, ValueError):
                continue
            if contains(config):
                return True
        return False

    def _existing(self, task_key: str | None) -> dict | None:
        if task_key is not None:
            for task in self._load_tasks():
                if task.get("task_key") == task_key:
                    return task
        return None

    def archive_result(self, result: RunResult, *, project: str, dataset: str,
                       title: str, label: str = "", status: str = "complete",
                       task_key: str | None = None) -> dict:
        return self.archive_results([(label, result)], project=project, dataset=dataset,
                                    title=title, status=status, task_key=task_key)

    def archive_results(self, results: Sequence[tuple[str, RunResult]], *, project: str,
                        dataset: str, title: str, status: str = "complete",
                        task_key: str | None = None) -> dict:
        results = list(results)
        if not results:
            raise ValueError("没有可保存的运行结果。")
        with self._lock:
            direct = self._direct_task_folder(results, task_key)
            if direct is not None:
                return self._register_direct(direct, results=results, requested_status=status)
            existing = self._existing(task_key)
            if existing is not None:
                return self._refresh(existing)
            task, temporary, final = self._prepare(project, dataset, title, status, task_key)
            try:
                for label, result in results:
                    self._copy_result(task, temporary, final, str(label), result)
                self._finish_status(task)
                self._publish(task, temporary, final)
                return self._refresh(task)
            except BaseException:
                shutil.rmtree(temporary, ignore_errors=True)
                raise

    def _prepare(self, project: str, dataset: str, title: str, status: str,
                 task_key: str | None, *, legacy: bool = False,
                 created_at: str | None = None, folder_name: str = "") -> tuple[dict, Path, Path]:
        now = datetime.now(timezone.utc).astimezone()
        task_id = uuid.uuid4().hex
        dataset_key = _dataset_key(dataset)
        parent = self.project_folder(project) / _component(_DATASET_LABELS.get(dataset_key, dataset_key), "未分类数据")
        parent.mkdir(parents=True, exist_ok=True)
        if folder_name:
            # Named direct tasks reserve the final directory atomically.
            name = _component(folder_name, "分析结果", 48)
            suffix = 1
            while True:
                final = parent / (name if suffix == 1 else f"{name}_{suffix}")
                try:
                    final.mkdir()
                    break
                except FileExistsError:
                    suffix += 1
            temporary = final
        else:
            final = parent / f'{now:%Y%m%d_%H%M%S}_{_component(title, "分析结果", 48)}_{task_id[:8]}'
            temporary = parent / (".pending-" + task_id)
            temporary.mkdir()
        task = {
            "schema_version": 1, "id": task_id, "task_key": task_key,
            "project": str(project), "dataset": dataset_key, "title": str(title),
            "created_at": created_at or now.isoformat(timespec="microseconds"),
            "status": str(status), "folder": str(final),
            "metadata_folder": str(final), "image_folder": str(final / "图片" / "PNG"),
            "images": [], "source_dirs": [], "legacy": legacy, "warnings": [],
            "records": [], "name_mapping": {"project": str(project), "dataset": str(dataset), "title": str(title)},
        }
        if folder_name:
            task["name_mapping"]["requested_folder_name"] = folder_name
        if not legacy:
            for name in ("图片/PNG", "图片/PDF", "图片/SVG", "数据与参数"):
                (temporary / name).mkdir(parents=True)
        return task, temporary, final

    def _copy_result(self, task: dict, temporary: Path, final: Path, label: str,
                     result: RunResult) -> None:
        run_dir = _path(result.run_dir)
        if str(run_dir) not in task["source_dirs"]:
            task["source_dirs"].append(str(run_dir))
        metrics = _jsonable(result.metrics)
        record = {"label": label, "source_dir": str(run_dir), "metrics": metrics,
                  "files": [], "warnings": []}
        task["records"].append(record)
        if not run_dir.is_dir():
            task["warnings"].append(f"技术运行目录缺失：{run_dir}")
        declared = []
        for key, value in result.files.items():
            candidate = Path(value)
            declared.append((str(key), _path(candidate if candidate.is_absolute() else run_dir / candidate)))
        existing_paths = {_identity(path) for _, path in declared}
        for name in sorted(_RECORDS):
            path = run_dir / name
            if path.is_file() and _identity(path) not in existing_paths:
                declared.append((name, path))
        seen = set()
        for file_label, source in declared:
            identity = _identity(source)
            if identity in seen:
                continue
            seen.add(identity)
            extension = source.suffix.lower()
            if extension not in _IMAGES and extension not in _DATA:
                continue
            if _is_source(source, run_dir, metrics):
                record["files"].append({"label": file_label, "source": str(source), "copied": False,
                                        "reason": "原始输入或来源快照，保留在原位置"})
                continue
            if not source.is_file():
                warning = f"结果文件缺失：{file_label}（{source}）"
                task["warnings"].append(warning)
                record["warnings"].append(warning)
                continue
            image = extension in _IMAGES
            folder = temporary / "图片" / _IMAGES[extension] if image else temporary / "数据与参数"
            name = _graph_label(label or file_label, source.stem) if image else (f"{label} · {file_label}" if label else file_label)
            destination = _fresh_name(folder, name, extension)
            # Copy first, then check the bytes in both locations before publishing.
            shutil.copyfile(source, destination)
            digest = _sha256(source)
            if _sha256(destination) != digest:
                raise OSError(f"结果复制校验失败：{source}")
            archived = final / destination.relative_to(temporary)
            record["files"].append({"label": file_label, "source": str(source),
                                    "path": str(archived), "sha256": digest, "copied": True})
            if image:
                task["images"].append(str(archived))
        task["image_folder"] = _image_folder(task["images"], final / "图片" / "PNG")

    @staticmethod
    def _finish_status(task: dict) -> None:
        if task["warnings"] and task["status"] == "complete":
            task["status"] = "partial" if any(file.get("path") for record in task["records"] for file in record["files"]) else "missing"

    def _publish(self, task: dict, temporary: Path, final: Path, *, update_index: bool = True) -> None:
        _write_json(temporary / "task.json", task)
        _report(task, temporary / "结果说明.html")
        # A fresh UUID path and rename publish the whole task at once.
        temporary.rename(final)
        if not update_index:
            return
        try:
            self._index()
        except OSError as exc:
            # The durable task still exists and will be found by a subsequent scan.
            task["warnings"].append(f"汇总索引暂未更新，可从任务记录恢复：{exc}")
            _write_json(final / "task.json", task)

    @staticmethod
    def _refresh(task: dict) -> dict:
        task = json.loads(json.dumps(task, ensure_ascii=False))
        missing = [image for image in task["images"] if not _path(image).is_file()]
        for image in missing:
            warning = f"图片文件缺失：{image}"
            if warning not in task["warnings"]:
                task["warnings"].append(warning)
        for source in task["source_dirs"]:
            if not _path(source).is_dir():
                warning = f"技术运行目录缺失：{source}"
                if warning not in task["warnings"]:
                    task["warnings"].append(warning)
        if missing and task["status"] == "complete":
            task["status"] = "partial" if len(missing) < len(task["images"]) else "missing"
        if task["legacy"] and task["source_dirs"] and not any(_path(value).is_dir() for value in task["source_dirs"]):
            task["status"] = "missing"
        return task

    def list_tasks(self, project: str | None = None, dataset: str | None = None,
                   query: str = "") -> list[dict]:
        with self._lock:
            tasks = self._load_tasks()
        needle = query.casefold().strip()
        selected_dataset = _dataset_key(dataset) if dataset is not None else None
        selected = []
        for task in tasks:
            if project is not None and task["project"] != project:
                continue
            if selected_dataset is not None and task["dataset"] != selected_dataset:
                continue
            if needle and needle not in " ".join(str(task.get(key, "")) for key in ("project", "dataset", "title", "source_dirs", "records")).casefold():
                continue
            selected.append(self._refresh(task))
        return sorted(selected, key=lambda task: (task["created_at"], task["id"]), reverse=True)

    def find_source(self, run_dir: str | Path) -> dict | None:
        source = _identity(run_dir)
        for task in self.list_tasks():
            if any(_identity(value) == source for value in task["source_dirs"]):
                return task
        return None

    def import_legacy(self, root: Path) -> int:
        """Index immediate marked runs and marked batch references; never move data."""
        root = _path(root)
        if not root.is_dir():
            return 0
        with self._lock:
            base = root / "runs" if (root / "runs").is_dir() and not self._marked(root) else root
            candidates = [base] if self._marked(base) else [path for path in base.iterdir() if path.is_dir() and not path.is_symlink() and self._marked(path)]
            existing = self._load_tasks()
            known_sources = {_identity(value) for task in existing for value in task["source_dirs"]}
            known_keys = {task.get("task_key") for task in existing}
            # A multi-chart archive records its renderer folders as sources
            # and its batch folder as task_key. Both are already organized.
            known_sources.update(_identity(key) for key in known_keys
                                 if isinstance(key, str) and Path(key).is_absolute())
            imported = 0
            for run_dir in sorted(candidates):
                if _identity(run_dir) in known_sources:
                    continue
                task_key = "legacy:" + hashlib.sha256(_identity(run_dir).encode("utf-8")).hexdigest()
                if task_key in known_keys:
                    continue
                metrics, warnings = {}, []
                manifest = run_dir / "run_info.tsv"
                if manifest.is_file():
                    try:
                        metrics = _manifest(manifest)
                    except (OSError, ValueError, UnicodeError) as exc:
                        warnings.append(f"运行记录无法读取：{manifest}（{exc}）")
                batch = None
                summary = run_dir / "batch_summary.json"
                if summary.is_file():
                    try:
                        batch = json.loads(summary.read_text(encoding="utf-8-sig"))
                        if not isinstance(batch, dict) or not isinstance(batch.get("items", []), list):
                            raise ValueError("批次记录结构不正确")
                    except (OSError, ValueError, UnicodeError) as exc:
                        warnings.append(f"批次记录无法读取：{summary}（{exc}）")
                        batch = None
                dataset = self._legacy_dataset({**metrics, **(batch or {})}, run_dir.name)
                title = metrics.get("title") or metrics.get("preset_name") or self._legacy_title(metrics, run_dir.name)
                created = self._legacy_time(metrics.get("created_at") or (batch or {}).get("created_at"), run_dir)
                status = str((batch or {}).get("status") or metrics.get("status") or "missing")
                task, temporary, final = self._prepare("历史结果", dataset, title, status, task_key, legacy=True, created_at=created)
                try:
                    task["folder"] = str(run_dir)
                    task["warnings"].extend(warnings)
                    self._legacy_record(task, run_dir, title, metrics)
                    for item in (batch or {}).get("items", []):
                        if not isinstance(item, dict):
                            task["warnings"].append("跳过结构不正确的批次条目。")
                            continue
                        result = item.get("result")
                        if not isinstance(result, dict) or not result.get("run_dir"):
                            task["warnings"].append(f'批次条目 {item.get("chart_key", "未知图形")} 缺少结果目录：{item.get("status", "missing")} {item.get("error", "")}')
                            continue
                        if not isinstance(result["run_dir"], str):
                            task["warnings"].append("跳过结果目录格式不正确的批次条目。")
                            continue
                        linked = Path(result["run_dir"])
                        if not linked.is_absolute():
                            linked = run_dir / linked
                        linked = _path(linked)
                        if not linked.is_relative_to(base):
                            task["warnings"].append(f"跳过指定导入目录之外的运行引用：{linked}")
                            continue
                        self._legacy_record(task, linked, str(item.get("chart_key", "图形")), result.get("metrics") or {}, result.get("files"))
                    if warnings:
                        task["status"] = "missing"
                    elif task["warnings"] and status == "complete":
                        task["status"] = "partial" if task["images"] else "missing"
                    task["image_folder"] = _image_folder(task["images"], run_dir)
                    self._publish(task, temporary, final, update_index=False)
                    known_sources.update(_identity(value) for value in task["source_dirs"])
                    known_keys.add(task_key)
                    imported += 1
                except BaseException:
                    shutil.rmtree(temporary, ignore_errors=True)
                    raise
            if imported:
                try:
                    self._index()
                except OSError as exc:
                    task["warnings"].append(f"汇总索引暂未更新，可从任务记录恢复：{exc}")
                    _write_json(final / "task.json", task)
            return imported

    @staticmethod
    def _marked(path: Path) -> bool:
        return (path / "run_info.tsv").is_file() or (path / "batch_summary.json").is_file()

    @staticmethod
    def _legacy_time(value: object, run_dir: Path) -> str:
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone().isoformat()
        except ValueError:
            return datetime.fromtimestamp(run_dir.stat().st_mtime, timezone.utc).astimezone().isoformat()

    @staticmethod
    def _legacy_dataset(metrics: dict, name: str) -> str:
        value = str(metrics.get("dataset_key") or metrics.get("dataset") or "").casefold()
        if value:
            return _dataset_key(value)
        text = " ".join(str(metrics.get(key, "")) for key in ("module", "stage", "graph")) + " " + name
        text = text.casefold()
        if any(key in text for key in ("joint", "quadrant", "composition", "de-venn", "gene-venn")):
            return "joint"
        if "site" in text:
            return "site"
        if "acetyl" in text:
            return "acetyl"
        if any(key in text for key in ("protein", "proteomics", "preprocess", "volcano")):
            return "protein"
        return "unknown"

    @staticmethod
    def _legacy_title(metrics: dict, fallback: str) -> str:
        stage = str(metrics.get("graph") or metrics.get("stage") or metrics.get("module") or "")
        labels = {"data_preparation": "原始结果整理", "maxquant_import": "MaxQuant 原始结果整理", "preprocess": "蛋白组预处理", "acetyl": "乙酰化组预处理", "plot_batch": "批量绘图", "batch": "批量分析",
                  "pca": "PCA 主成分图", "pearson": "Pearson 相关热图", "rsd": "RSD 箱线图", "volcano": "火山图",
                  "gene_annotation": "基因注释", "david": "DAVID 富集分析"}
        return labels.get(stage, stage or fallback)

    @staticmethod
    def _legacy_record(task: dict, run_dir: Path, label: str, metrics: dict,
                       declared: dict | None = None) -> None:
        if str(run_dir) in task["source_dirs"]:
            return
        task["source_dirs"].append(str(run_dir))
        record = {"label": label, "source_dir": str(run_dir), "metrics": _jsonable(metrics), "files": []}
        task["records"].append(record)
        if not run_dir.is_dir():
            task["warnings"].append(f"批次运行目录缺失：{run_dir}")
            return
        if not ResultsLibrary._marked(run_dir):
            task["warnings"].append(f"批次引用的运行记录缺失：{run_dir}")
        if isinstance(declared, dict):
            for file_label, value in declared.items():
                if not isinstance(value, str):
                    task["warnings"].append(f"批次结果路径格式不正确：{file_label}")
                    continue
                candidate = Path(value)
                if not candidate.is_absolute():
                    candidate = run_dir / candidate
                candidate = _path(candidate)
                if not candidate.is_relative_to(run_dir):
                    task["warnings"].append(f"跳过运行目录之外的结果引用：{file_label}")
                elif not candidate.is_file():
                    task["warnings"].append(f"批次结果文件缺失：{file_label}（{candidate}）")
        for path in sorted(run_dir.iterdir()):
            if path.is_file() and not path.is_symlink() and (path.suffix.lower() in _IMAGES or path.name in _RECORDS):
                record["files"].append({"label": path.name, "source": str(path), "path": str(path), "copied": False})
                if path.suffix.lower() in _IMAGES:
                    task["images"].append(str(path))


    def execution_scope(self, *, project: str, dataset: str, title: str, folder_name: str = ""):
        return _DirectExecution(self, project, dataset, title, folder_name)

    def _direct_task_folder(self, results, task_key=None):
        if task_key and Path(task_key).is_absolute():
            location=_path(task_key)
            folder=next((parent.parent for parent in (location,*location.parents) if parent.name=='完整结果'),None)
            if folder is not None and folder.is_relative_to(self.root) and (folder/'执行信息.json').is_file():
                try:
                    if json.loads((folder/'执行信息.json').read_text(encoding='utf-8')).get('storage_mode')=='direct':return folder
                except (OSError,ValueError):pass
        candidates=[]
        for _, result in results:
            run=_path(result.run_dir)
            folder=next((parent.parent for parent in (run,*run.parents) if parent.name=="完整结果"),None)
            if folder is None or not folder.is_relative_to(self.root):return None
            marker=folder/"执行信息.json"
            try:
                metadata=json.loads(marker.read_text(encoding="utf-8"))
                if metadata.get("storage_mode")!="direct":return None
            except (OSError,ValueError):return None
            candidates.append(folder)
        return candidates[0] if candidates and all(p==candidates[0] for p in candidates) else None

    def _register_direct(self, folder, *, results=(), requested_status=None):
        folder=_path(folder)
        if not folder.is_relative_to(self.root):raise ValueError("任务不在当前保存位置内")
        with self._lock:
            task=json.loads((folder/"执行信息.json").read_text(encoding="utf-8"))
            previous_figures = []
            if (folder / "task.json").is_file():
                try:
                    previous_figures = json.loads((folder / "task.json").read_text(encoding="utf-8")).get("figures", [])
                except (OSError, ValueError):
                    pass
            task.update(folder=str(folder),metadata_folder=str(folder),legacy=False,images=[],source_dirs=[],records=[],warnings=[])
            run_root=folder/"完整结果"
            known={_identity(result.run_dir):(label,result) for label,result in results}
            for _, result in results:
                run=_path(result.run_dir)
                if result.log and run.is_relative_to(run_root) and run.is_dir():
                    log_file=run/"运行日志.log"
                    if not log_file.exists():log_file.write_text(_redact_contact(result.log),encoding="utf-8")
            groups=sorted({p.parent for name in ('run_info.tsv','mapping.json') for p in run_root.rglob(name)
                           if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(run_root.resolve())})
            allocated=set(groups)
            for registry in run_root.rglob('运行目录.json'):
                try:
                    for item in json.loads(registry.read_text(encoding='utf-8')):
                        candidate=registry.parent/item['directory']
                        if candidate.is_dir() and candidate.parent==registry.parent and candidate.resolve().is_relative_to(run_root.resolve()):allocated.add(candidate)
                except (OSError,ValueError,KeyError,TypeError):pass
            controls=run_root/'运行记录'
            if controls.is_dir():allocated.update(p for p in controls.iterdir() if p.is_dir())
            groups=sorted(allocated)
            if any(p.is_file() for p in run_root.iterdir()):groups.append(run_root)
            module_roots=set(groups)
            statuses=[]
            for run in groups:
                files=[p for p in sorted(run.rglob("*")) if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(run_root.resolve())]
                if run==run_root:files=[p for p in files if p.parent==run_root]
                else:files=[p for p in files if not any(parent in module_roots for parent in p.parents if parent!=run and parent.is_relative_to(run))]
                if not files:continue
                metrics={}
                manifest=run/"run_info.tsv"
                if manifest.is_file():
                    try:metrics=_manifest(manifest)
                    except (OSError,ValueError):metrics={"status":"incomplete"}
                elif (run/"mapping.json").is_file():metrics={"status":"complete","stage":"input-import"}
                else:metrics={"status":"incomplete"}
                directory_record=run.parent/'运行目录.json'
                if directory_record.is_file():
                    try:
                        info=next((item for item in json.loads(directory_record.read_text(encoding='utf-8')) if item['directory']==run.name),{})
                        metrics.update({key:info[key] for key in ('run_id','comparison','execution_order') if key in info})
                    except (OSError,ValueError,KeyError,TypeError):pass
                statuses.append(metrics.get("status","incomplete"))
                label,result=known.get(_identity(run),(self._legacy_title(metrics,run.name),None))
                if result is not None:metrics={**metrics,**_jsonable(result.metrics)}
                labels={_identity(path):str(key) for key,path in result.files.items()} if result is not None else {}
                record={"label":label,"source_dir":str(run),"metrics":metrics,"files":[],"warnings":[]}
                task["source_dirs"].append(str(run))
                for path in files:
                    record["files"].append({"label":labels.get(_identity(path),str(path.relative_to(run))),"source":str(path),"path":str(path),"sha256":_sha256(path),"copied":False,"in_place":True})
                    if path.suffix.lower() in _IMAGES and not _is_source(path,run,metrics):task["images"].append(str(path))
                task["records"].append(record)
            # A resumed task references successful outputs in the old task.
            # Keep those paths; never copy them into a second 完整结果 tree.
            for label,result in results:
                run=_path(result.run_dir)
                if run.is_relative_to(run_root):continue
                metrics=_jsonable(result.metrics)
                record={'label':label,'source_dir':str(run),'metrics':metrics,'files':[],'warnings':[],'reused':True}
                seen=set()
                for key,value in result.files.items():
                    path=_path(value)
                    if _identity(path) in seen or not path.is_file():continue
                    seen.add(_identity(path))
                    record['files'].append({'label':str(key),'source':str(path),'path':str(path),'sha256':_sha256(path),'copied':False,'reused':True})
                    if path.suffix.lower() in _IMAGES and not _is_source(path,run,metrics):task['images'].append(str(path))
                task['records'].append(record);task['source_dirs'].append(str(run));statuses.append(metrics.get('status','complete'))
            state=task.get("execution_state","complete")
            if state=="cancelled" or "cancelled" in statuses:task["status"]="cancelled"
            elif state=="failed":task["status"]="partial" if any(value in ("complete","partial") for value in statuses) else "failed"
            elif "partial" in statuses:task["status"]="partial"
            elif any(value not in ("complete",) for value in statuses):task["status"]="partial" if "complete" in statuses else "failed"
            else:task["status"]="complete" if statuses else "running"
            if requested_status in ("partial","failed","cancelled"):task["status"]=requested_status
            from app.result_figures import figure_catalog, materialize_figures
            task['figures'] = materialize_figures(figure_catalog(task, prefer_saved=False),
                                                 folder / '图表', previous=previous_figures)
            task['images'] = [path for figure in task['figures'] for path in figure['files'].values()]
            task["image_folder"] = str(folder / '图表') if (folder / '图表').is_dir() else _image_folder(task['images'], run_root)
            _write_json(folder/"task.json",task)
            _report(task,folder/"结果说明.html")
            try:self._index()
            except OSError:pass  # The complete task.json is the durable index.
            return self._refresh(task)


def _redact_contact(text):
    return re.sub(r"[\w.+-]+@[\w.-]+", "[邮箱]", str(text))


class _DirectExecution:
    def __init__(self,library,project,dataset,title,folder_name):
        self.library=library;self.project=project;self.dataset=dataset;self.title=title;self.errors=[]
        self.folder_name=folder_name
    def __enter__(self):
        from app.output_paths import bind_task
        with self.library._lock:
            task,temporary,folder=self.library._prepare(self.project,self.dataset,self.title,"running",None,
                                                        legacy=True,folder_name=self.folder_name)
            task.update(storage_mode="direct",legacy=False,execution_state="running",task_key="direct:"+task["id"])
            if temporary != folder:temporary.rename(folder)
            self.folder=folder;self.run_root=folder/"完整结果";self.run_root.mkdir()
            self.task=task
            _write_json(folder/"执行信息.json",task)
        self.binding=bind_task(self.run_root,self);self.binding.__enter__()
        return self
    def __exit__(self,kind,error,traceback):
        if error is not None:self.errors.append(error)
        self.binding.__exit__(kind,error,traceback)
        has_files=any(p.is_file() for p in self.run_root.rglob("*"))
        if not has_files and not self.errors:
            # No backend ran (for example an injected UI test adapter); remove only our empty shell.
            try:
                self.run_root.rmdir();(self.folder/"执行信息.json").unlink();self.folder.rmdir()
            except OSError:pass
            return False
        from app.david_timing import timing_target
        timing_target(self.folder)
        self.task["execution_state"]="cancelled" if any("取消" in str(e) for e in self.errors) else "failed" if self.errors else "complete"
        if self.errors:
            self.task["error"]=_redact_contact("\n".join(str(e) for e in self.errors))
            log="\n\n".join(_redact_contact(str(e)+"\n"+str(getattr(e,"log",""))) for e in self.errors)
            (self.run_root/"错误日志.txt").write_text(log,encoding="utf-8")
        _write_json(self.folder/"执行信息.json",self.task)
        try:self.library._register_direct(self.folder)
        except Exception as save_error:
            # Calculation paths remain valid even if refreshing the browsing index fails.
            self.task["save_error"]=_redact_contact(str(save_error))
            try:_write_json(self.folder/"执行信息.json",self.task)
            except OSError:pass
        return False

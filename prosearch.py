from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


APP_NAME = 'ProSearch PASS'
DATABASE_PROPERTY = re.compile(r'^\s*database\.db-path\s*(?:[=:]\s*|\s+)(.*)$')
RESULT_NAMES = {'psm.tsv', 'peptide.tsv', 'protein.tsv', 'ion.tsv',
                'combined_protein.tsv', 'combined_peptide.tsv', 'combined_ion.tsv',
                'combined_modified_peptide.tsv', 'report.parquet', 'report.tsv'}
DATA_TYPES = ('DDA', 'DDA+', 'DIA', 'DIA-Quant', 'GPF-DIA', 'DIA-Lib')
DEFAULT_PRESET = 'peptidomics'
WORKFLOW_PRESETS = {
    'peptidomics': {
        'title': '多肽组学（DDA）',
        'detail': '非特异性搜库 · IM-MS · IonQuant',
        'file': 'peptidomics.workflow',
        'source_sha256': '687a12fa7a586dd6a456f6a167dc5a8a2dc8f31da4eef88d9e350fa4b710295e',
    },
}


class JobError(ValueError):
    pass


def state_folder() -> Path:
    studio_root = (os.environ.get('PASS_SUITE_ROOT') or '').strip()
    studio_home = (os.environ.get('PASS_STUDIO_HOME') or '').strip()
    if studio_root and studio_home:
        config = Path(studio_home).expanduser().resolve()
        if config == Path(studio_root).expanduser().resolve() / 'config':
            return config / 'prosearch-pass'
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / APP_NAME


def checked_output_parent(value: str) -> Path:
    if not value.strip():
        raise JobError('请选择结果保存位置。')
    chosen = Path(value).expanduser()
    parent = chosen.resolve()
    if any(char == '〇' or unicodedata.name(char, '').startswith(
            ('CJK UNIFIED IDEOGRAPH-', 'CJK COMPATIBILITY IDEOGRAPH-')) for char in str(chosen) + str(parent)):
        raise JobError('FragPipe 的结果目录及其上级路径不能含中文，请选择英文路径。')
    return parent


def existing_path(value, label, *, directory=False) -> Path:
    path = Path(value).expanduser().resolve() if value else None
    if not path or not (path.is_dir() if directory else path.is_file()):
        raise JobError(f'找不到{label}：{value or "未填写"}')
    return path


def read_text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('latin-1')


def properties_unescape(value: str) -> str:
    def replace(match):
        escape = match[1]
        if len(escape) == 5 and escape.startswith('u'):
            return chr(int(escape[1:], 16))
        return {'t': '\t', 'n': '\n', 'r': '\r', 'f': '\f'}.get(escape, escape)

    decoded = re.sub(r'\\(u[0-9a-fA-F]{4}|.)', replace, value)
    return decoded.encode('utf-16-le', 'surrogatepass').decode('utf-16-le')


def workflow_database(workflow: Path, lines: list[str]) -> tuple[Path | None, list[int]]:
    matches = [(index, match[1]) for index, line in enumerate(lines)
               if (match := DATABASE_PROPERTY.match(line))]
    value = properties_unescape(matches[-1][1].strip()) if matches else ''
    candidate = Path(value) if value else None
    if candidate and not candidate.is_absolute():
        candidate = workflow.parent / candidate
    return candidate, [index for index, _ in matches]


def workflow_snapshot(workflow: Path, explicit_fasta: str, *, content: str | None = None) -> tuple[Path, str]:
    lines = (read_text(workflow) if content is None else content).splitlines()
    if not any(line.strip() and not line.lstrip().startswith(('#', '!')) for line in lines):
        raise JobError('FragPipe 工作流为空。')
    candidate, matches = workflow_database(workflow, lines)
    fasta = existing_path(explicit_fasta or candidate, '蛋白 FASTA（可在工作流中指定）')
    with fasta.open('rb') as file:
        while line := file.readline(65536):
            if line.strip():
                break
    if not line.lstrip(b' \t\xef\xbb\xbf').startswith(b'>'):
        raise JobError('数据库文件缺少 FASTA 序列标题（>）。')

    # Java Properties uses UTF-16 escapes. Forward slashes avoid Windows backslash escaping.
    entry = 'database.db-path=' + escape_non_ascii(fasta.as_posix().replace(':', r'\:'))
    if matches:
        lines[matches[-1]] = entry
    else:
        lines.append(entry)
    return fasta, '\n'.join(lines) + '\n'


def escape_non_ascii(value: str) -> str:
    encoded = value.encode('utf-16-le')
    units = [int.from_bytes(encoded[offset:offset + 2], 'little')
             for offset in range(0, len(encoded), 2)]
    return ''.join(chr(unit) if unit < 128 else f'\\u{unit:04x}' for unit in units)


@dataclass(frozen=True)
class Sample:
    path: str
    experiment: str = ''
    replicate: str = ''
    kind: str = 'DDA'

    def checked(self, base: Path) -> Sample:
        path = Path(self.path).expanduser()
        if not path.is_absolute():
            path = base / path
        path = path.resolve()
        if path.suffix.casefold() == '.d':
            if not all((path / name).is_file() for name in ('analysis.tdf', 'analysis.tdf_bin')):
                raise JobError(f'Bruker .d 缺少 analysis.tdf 或 analysis.tdf_bin：{path}')
        elif not path.is_file():
            raise JobError(f'找不到质谱文件：{path}')
        fields = (str(path), self.experiment, self.replicate, self.kind)
        if not self.kind or any(re.search(r'[\t\r\n\x00]', field) for field in fields):
            raise JobError(f'样本类型不能为空，样本字段不能包含制表符或换行：{path}')
        kind = next((name for name in DATA_TYPES if name.casefold() == self.kind.casefold()), None)
        if not kind:
            raise JobError(f'FragPipe 24.0 不支持采集类型 {self.kind}：{path}')
        return Sample(str(path), self.experiment, self.replicate, kind)

    def as_line(self) -> str:
        return '\t'.join((self.path, self.experiment, self.replicate, self.kind))


def read_manifest(path: Path) -> list[Sample]:
    samples = []
    for index, line in enumerate(read_text(path).splitlines(), 1):
        if not line.strip():
            continue
        columns = line.split('\t')
        if len(columns) != 4 or not columns[0].strip():
            raise JobError(f'清单第 {index} 行应有四列：文件、实验、重复、采集类型。')
        samples.append(Sample(*columns).checked(path.parent))
    return samples


def find_installation(selection: str) -> Path:
    if not selection:
        raise JobError('请选择 FragPipe 安装目录。')
    path = Path(selection).expanduser().resolve()
    root = path.parent if path.is_file() else path
    if root.name.lower() == 'bin':
        root = root.parent
    if not list((root / 'lib').glob('fragpipe-*.jar')):
        raise JobError(f'此目录未找到 FragPipe 的 lib/fragpipe-*.jar：{root}')
    return root


def detect_installation() -> str:
    env_dir = (os.environ.get('PASS_FRAGPIPE_DIR') or '').strip()
    if env_dir:
        try:
            return str(find_installation(env_dir))
        except JobError:
            pass
    local = Path(os.environ['LOCALAPPDATA'])
    bases = (state_folder() / 'engines', Path(os.environ['ProgramFiles']), local / 'Programs', local)
    for base in bases:
        for candidate in sorted(base.glob('FragPipe*'), reverse=True):
            try:
                return str(find_installation(str(candidate)))
            except JobError:
                continue
    return ''


def java_launcher(root: Path) -> str:
    locations = [root / 'bin' / 'java.exe']
    locations.extend(root / directory / 'bin' / 'java.exe' for directory in ('jre', 'java', 'runtime'))
    locations.extend(root.glob('jre*/bin/java.exe'))
    locations.extend(root.glob('jdk*/bin/java.exe'))
    if os.environ.get('JAVA_HOME'):
        locations.append(Path(os.environ['JAVA_HOME']) / 'bin' / 'java.exe')
    bundled = next((str(path) for path in locations if path.is_file()), None)
    java = bundled or shutil.which('java.exe')
    if not java:
        raise JobError('没有找到 Java。请选择带 Java 的 FragPipe Windows 安装目录。')
    return java


@dataclass
class Job:
    installation: str
    workflow: str
    output_parent: str
    samples: list[Sample]
    fasta: str = ''
    tools: str = ''
    python: str = ''
    diann: str = ''
    threads: int = 0
    ram: int = 0
    dry_run: bool = False
    preset: str = ''


@dataclass(frozen=True)
class PreparedJob:
    folder: Path
    output: Path
    command: list[str]
    dry_run: bool
    engine: Path


def write_json(path: Path, content: dict) -> None:
    payload = json.dumps(content, ensure_ascii=False, indent=2) + '\n'
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
            file.write(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_job(job: Job, *, preset: dict | None = None) -> PreparedJob:
    parent = checked_output_parent(job.output_parent)
    root = find_installation(job.installation)
    java = java_launcher(root)
    if preset is None:
        preset = WORKFLOW_PRESETS.get(job.preset)
    if job.preset and not preset:
        raise JobError(f'找不到预设：{job.preset}')
    if preset:
        if not job.fasta:
            raise JobError(f'请为「{preset["title"]}」选择本次使用的蛋白 FASTA。')
        workflow = (Path(preset['source_path']) if 'workflow_text' in preset else
                    existing_path(Path(__file__).resolve().parent / 'workflows' / preset['file'], '内置 FragPipe 流程'))
    else:
        workflow = existing_path(job.workflow, 'FragPipe 工作流')
    fasta, effective_workflow = workflow_snapshot(workflow, job.fasta, content=preset.get('workflow_text') if preset else None)
    samples = [sample.checked(workflow.parent) for sample in job.samples]
    if not samples:
        raise JobError('请添加至少一个质谱文件，或导入 FragPipe 样本清单。')
    if len({os.path.normcase(sample.path) for sample in samples}) != len(samples):
        raise JobError('样本清单包含重复的质谱文件。')
    if job.threads < 0 or job.ram < 0:
        raise JobError('线程数和内存应为非负整数。')
    tools = existing_path(job.tools, 'FragPipe 工具目录', directory=True) if job.tools else None
    diann = existing_path(job.diann, 'DIA-NN 可执行文件') if job.diann else None
    python = existing_path(job.python, 'FragPipe Python 可执行文件') if job.python else None
    if tools and not any(tools.glob('MSFragger*.jar')):
        raise JobError(f'工具目录未找到 MSFragger*.jar：{tools}')

    for sample in samples:
        raw = Path(sample.path)
        if raw.is_dir() and (parent == raw or raw in parent.parents):
            raise JobError('结果目录不能位于原始 .d 目录内部。')
    parent.mkdir(parents=True, exist_ok=True)
    suffix = datetime.now().strftime('%Y%m%d-%H%M%S-')
    folder = Path(tempfile.mkdtemp(prefix=f'fragpipe-{suffix}', dir=parent))
    inputs, output = folder / 'inputs', folder / 'output'
    inputs.mkdir()
    output.mkdir()
    workflow_copy = inputs / 'run.workflow'
    manifest_copy = inputs / 'run.fp-manifest'
    workflow_copy.write_text(effective_workflow, encoding='utf-8', newline='\n')
    manifest_copy.write_text('\n'.join(sample.as_line() for sample in samples) + '\n',
                             encoding='utf-8', newline='\n')
    command = [java, '-Dfile.encoding=UTF-8', '-cp', str(root / 'lib' / '*'),
               'org.nesvilab.fragpipe.FragPipeMain', '--headless',
               '--workflow', str(workflow_copy), '--manifest', str(manifest_copy),
               '--workdir', str(output)]
    for flag, value in (('--config-tools-folder', tools), ('--config-diann', diann),
                        ('--config-python', python), ('--threads', job.threads), ('--ram', job.ram)):
        if value:
            command.extend((flag, str(value)))
    if job.dry_run:
        command.append('--dry-run')
    write_json(folder / 'job.json', {
        'engine': 'FragPipe', 'installation': str(root),
        'engine_jars': sorted(path.name for path in (root / 'lib').glob('fragpipe-*.jar')),
        'workflow_original': str(workflow) if not preset else preset['file'],
        'workflow_preset': job.preset or None,
        'workflow_preset_title': preset['title'] if preset else None,
        'workflow_source_sha256': preset['source_sha256'] if preset else None,
        'workflow_effective_sha256': hashlib.sha256(workflow_copy.read_bytes()).hexdigest(),
        'fasta': str(fasta),
        'status': 'prepared', 'command': command, 'dry_run': job.dry_run,
        'created_at': datetime.now().astimezone().isoformat(),
    })
    return PreparedJob(folder, output, command, job.dry_run, root)


class FragPipeProcess:
    def __init__(self):
        self._lock = threading.Lock()
        self._process = None
        self._cancelled = False

    def cancel(self) -> None:
        with self._lock:
            process = self._process
            if process is None:
                self._cancelled = True
                return
            if process.poll() is not None:
                return
            stopped = subprocess.run(
                ['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if stopped.returncode and process.poll() is None:
                raise JobError('Windows 未能结束 FragPipe 进程。请查看运行日志。')
            self._cancelled = not stopped.returncode

    def run(self, job: PreparedJob, on_line=print) -> dict:
        metadata_path = job.folder / 'job.json'
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        metadata['status'] = 'running'
        write_json(metadata_path, metadata)
        error = ''
        exit_code = None
        fatal_lines = []
        try:
            with (job.folder / 'fragpipe.log').open('w', encoding='utf-8', buffering=1) as log:
                with self._lock:
                    if not self._cancelled:
                        self._process = subprocess.Popen(
                            job.command, cwd=job.engine, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        )
                if self._process:
                    with self._process.stdout as stream:
                        for line in stream:
                            log.write(line)
                            clean_line = line.rstrip()
                            if (re.search(r'\bERROR\s+-', clean_line)
                                    or clean_line.startswith(('Exception in thread', 'Error:'))):
                                fatal_lines.append(clean_line)
                            on_line(clean_line)
                    exit_code = self._process.wait()
        except KeyboardInterrupt:
            self.cancel()
            exit_code = self._process.wait() if self._process else None
        except OSError as exc:
            error = str(exc)

        reports = sorted(path.relative_to(job.output).as_posix() for path in job.output.rglob('*')
                         if path.name.lower() in RESULT_NAMES and path.is_file() and path.stat().st_size)
        with self._lock:
            cancelled = self._cancelled
        if cancelled:
            status = 'cancelled'
        elif error or exit_code != 0 or fatal_lines:
            status = 'failed'
            error = error or (fatal_lines[-1] if fatal_lines else f'FragPipe 退出代码 {exit_code}。')
        elif job.dry_run:
            status = 'dry_run_finished'
        elif reports:
            status = 'complete'
        else:
            status = 'review_outputs'
            error = 'FragPipe 已退出，但没有找到可核验的鉴定或定量报告。'
        metadata.update(status=status, exit_code=exit_code, error=error, reports=reports,
                        finished_at=datetime.now().astimezone().isoformat())
        write_json(metadata_path, metadata)
        return metadata


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='ProSearch PASS FragPipe runner')
    parser.add_argument('--installation', required=True)
    workflows = parser.add_mutually_exclusive_group(required=True)
    workflows.add_argument('--workflow', default='')
    workflows.add_argument('--preset', default='', choices=WORKFLOW_PRESETS)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--output-parent', required=True)
    parser.add_argument('--fasta', default='')
    parser.add_argument('--tools', default='')
    parser.add_argument('--python', default='')
    parser.add_argument('--diann', default='')
    parser.add_argument('--threads', type=int, default=0)
    parser.add_argument('--ram', type=int, default=0)
    parser.add_argument('--dry-run', action='store_true')
    args = vars(parser.parse_args(argv))
    try:
        args['samples'] = read_manifest(existing_path(args.pop('manifest'), 'FragPipe 样本清单'))
        prepared = prepare_job(Job(**args))
        print('任务目录', prepared.folder, flush=True)
        status = FragPipeProcess().run(prepared)['status']
    except (JobError, OSError, UnicodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print('任务状态', status)
    if status == 'cancelled':
        return 130
    return 0 if status in ('complete', 'dry_run_finished') else 1

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from prosearch import DATA_TYPES, DEFAULT_PRESET, WORKFLOW_PRESETS, JobError, existing_path, workflow_database, workflow_snapshot


WORKFLOW_FOLDER = Path(__file__).resolve().parent / 'workflows'
LOCAL_WORKFLOW_KEYS = {
    'workdir', 'workflow.ram', 'workflow.threads', 'fragpipe-config.tools-folder',
    'fragpipe-config.bin-python', 'fragpipe-config.bin-diann',
}
PROPERTY = re.compile(r'^\s*([\w.-]+)(?:\s*[:=]|\s+)')


def builtin_presets():
    return {key: {**preset, 'fasta': '', 'sample_type': 'DDA'}
            for key, preset in WORKFLOW_PRESETS.items()}


def preset_summaries(presets):
    fields = ('title', 'detail', 'file', 'fasta', 'sample_type')
    return {key: {field: item[field] for field in fields} for key, item in presets.items()}


def import_workflow(path):
    source = existing_path(path, 'FragPipe 工作流')
    if source.suffix.lower() != '.workflow':
        raise JobError('请选择 FragPipe 的 .workflow 文件。')
    data = source.read_bytes()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('latin-1')
    lines = []
    for line in text.splitlines():
        match = PROPERTY.match(line)
        if match and match[1].lower() in LOCAL_WORKFLOW_KEYS:
            continue
        lines.append(line)
    content = '\n'.join(lines) + '\n'
    if not any(PROPERTY.match(line) for line in lines):
        raise JobError('工作流中没有可保存的 FragPipe 参数。')
    database, _ = workflow_database(source, lines)
    return {
        'file': source.name,
        'source_path': str(source),
        'source_sha256': hashlib.sha256(data).hexdigest(),
        'workflow_text': content,
    }, str(database.resolve()) if database and database.is_file() else ''


class PresetLibrary:
    def __init__(self, home: Path):
        self.path = home / 'presets.sqlite3'

    def _entries(self, db):
        presets = builtin_presets()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'presets'").fetchone() is None:
            return presets
        for key, content in db.execute('SELECT id, content FROM presets ORDER BY rowid'):
            if content is None:
                presets.pop(key, None)
            else:
                presets[key] = json.loads(content)
        return presets

    def entries(self):
        if not self.path.exists():
            return builtin_presets()
        with closing(sqlite3.connect(self.path)) as db:
            return self._entries(db)

    @contextmanager
    def _edit(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS presets (id TEXT PRIMARY KEY, content TEXT)')
            with db:
                db.execute('BEGIN IMMEDIATE')
                yield db

    @staticmethod
    def _check_title(presets, key, title):
        if any(other != key and entry['title'].casefold() == title.casefold()
               for other, entry in presets.items()):
            raise JobError('已有同名预设。')

    def save(self, key, data):
        title = data.get('title', '').strip()
        if not title or len(title) > 80:
            raise JobError('请输入 1–80 字的预设名称。')
        sample_type = data.get('sample_type', 'DDA')
        if sample_type not in DATA_TYPES:
            raise JobError('请选择有效的默认采集类型。')
        fasta = data.get('fasta', '').strip()
        workflow = data.get('workflow', '').strip()
        source, embedded_fasta = import_workflow(workflow) if workflow else ({}, '')
        with self._edit() as db:
            presets = self._entries(db)
            if key and key not in presets:
                raise JobError('该预设已不存在，请重新选择。')
            key = key or uuid4().hex
            self._check_title(presets, key, title)
            entry = {**presets.get(key, {}), **source}
            if 'file' not in entry:
                raise JobError('请选择 FragPipe 工作流。')
            fasta = fasta or embedded_fasta
            if fasta:
                path = Path(entry['source_path']) if 'workflow_text' in entry else WORKFLOW_FOLDER / entry['file']
                fasta, _ = workflow_snapshot(path, fasta, content=entry.get('workflow_text'))
            entry.pop('output_parent', None)
            entry.update(title=title, detail=data.get('detail', '').strip(), fasta=str(fasta),
                         sample_type=sample_type)
            db.execute('INSERT INTO presets (id, content) VALUES (?, ?) '
                       'ON CONFLICT(id) DO UPDATE SET content = excluded.content',
                       (key, json.dumps(entry, ensure_ascii=False)))
            return key, self._entries(db)

    def delete(self, key):
        with self._edit() as db:
            if key not in self._entries(db):
                raise JobError('该预设已不存在，请重新选择。')
            if key in WORKFLOW_PRESETS:
                db.execute('INSERT OR REPLACE INTO presets (id, content) VALUES (?, NULL)', (key,))
            else:
                db.execute('DELETE FROM presets WHERE id = ?', (key,))
            return self._entries(db)

    def restore_builtin(self):
        with self._edit() as db:
            self._check_title(self._entries(db), DEFAULT_PRESET, WORKFLOW_PRESETS[DEFAULT_PRESET]['title'])
            db.execute('DELETE FROM presets WHERE id = ?', (DEFAULT_PRESET,))
            return self._entries(db)

"""Local-only DAVID contact preference, shared by desktop analysis panels."""
from pathlib import Path
import json
import os
import re
import tempfile


def settings_path():
    override = os.environ.get('PROMS_PASS_USER_SETTINGS')
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return base / 'ProMS PASS' / 'user-preferences.json'


def _read():
    try:
        data = json.loads(settings_path().read_text(encoding='utf-8-sig'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_email():
    value = _read().get('david_email', '')
    return value.strip() if isinstance(value, str) else ''


def save_email(value):
    value = value.strip()
    if value and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        return False
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {**_read(), 'schema_version': 1, 'david_email': value}
    descriptor, temporary = tempfile.mkstemp(prefix='.user-preferences-', suffix='.tmp', dir=path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary.exists(): temporary.unlink()
    return True


def email_variable(app):
    import tkinter as tk  # Historical workstation only; React uses load/save_email.
    existing = getattr(app, 'david_contact_var', None)
    if existing is not None:
        return existing
    variable = tk.StringVar(master=app, value=load_email())
    app.david_contact_var = variable
    def changed(*_args):
        try:
            save_email(variable.get())
            app.david_contact_save_error = ''
        except OSError as exc:
            app.david_contact_save_error = str(exc)
    variable.trace_add('write', changed)
    return variable

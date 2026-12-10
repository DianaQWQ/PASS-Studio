from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path


CUSTOM_ICONS_SUBDIR = 'custom-icons'
PNG_SIG = b'\x89PNG\r\n\x1a\n'

_PS_EXTRACT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$src = $env:PASS_ICON_SRC
$dst = $env:PASS_ICON_DST
if (-not (Test-Path -LiteralPath $src)) { exit 2 }
$target = $src
if ($src.ToLower().EndsWith('.lnk')) {
    try {
        $shell = New-Object -ComObject WScript.Shell
        $sc = $shell.CreateShortcut($src)
        if ($sc.IconLocation -and $sc.IconLocation -notmatch '^,') {
            $icPath = ($sc.IconLocation -split ',')[0].Trim('"')
            if ($icPath -and (Test-Path -LiteralPath $icPath)) { $target = $icPath }
        }
        if ($target -eq $src -and $sc.TargetPath -and (Test-Path -LiteralPath $sc.TargetPath)) {
            $target = $sc.TargetPath
        }
    } catch {}
}
$ext = [System.IO.Path]::GetExtension($target).ToLower()
$icon = $null
if ($ext -eq '.ico') {
    $icon = New-Object System.Drawing.Icon($target, 64, 64)
} else {
    $icon = [System.Drawing.Icon]::ExtractAssociatedIcon($target)
}
if (-not $icon) { exit 3 }
$bmp = $icon.ToBitmap()
try {
    $dir = [System.IO.Path]::GetDirectoryName($dst)
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $bmp.Save($dst, [System.Drawing.Imaging.ImageFormat]::Png)
} finally {
    $bmp.Dispose()
    $icon.Dispose()
}
"""


def _icon_path(home: Path, tool_id: str) -> Path:
    safe_id = ''.join(ch if (ch.isalnum() or ch in '-_') else '_' for ch in tool_id)
    return home / CUSTOM_ICONS_SUBDIR / f'{safe_id}.png'


def load_custom_icon_data_uri(home: Path, tool_id: str) -> str:
    p = _icon_path(home, tool_id)
    if not p.is_file():
        return ''
    try:
        raw = p.read_bytes()
        if len(raw) < 16 or len(raw) > 4 * 1024 * 1024:
            return ''
        return 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
    except OSError:
        return ''


def remove_custom_icon(home: Path, tool_id: str) -> None:
    p = _icon_path(home, tool_id)
    try:
        if p.exists():
            p.unlink()
    except OSError:
        pass


def extract_tool_icon(home: Path, tool_id: str, source_path_str: str) -> str:
    """Extract a PNG icon from .exe/.lnk/.ico or import a .png image. Returns data URI or ''."""
    if not source_path_str:
        return ''
    src = Path(source_path_str).expanduser()
    if not src.is_file():
        return ''
    ext = src.suffix.lower()
    dst = _icon_path(home, tool_id)
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Direct PNG import
    if ext == '.png':
        raw = src.read_bytes()
        if not raw.startswith(PNG_SIG) or len(raw) > 4 * 1024 * 1024:
            raise ValueError('所选 PNG 文件无效或超过 4 MB。')
        shutil.copy2(src, dst)
        return load_custom_icon_data_uri(home, tool_id)

    # Scripts don't have meaningful native app icons — keep crisp SVG unless user supplies PNG/ICO
    if ext in ('.bat', '.cmd', '.ps1', '.py', '.sh'):
        return ''

    if sys.platform != 'win32':
        return ''

    ps = shutil.which('powershell.exe') or shutil.which('powershell')
    if not ps:
        return ''

    env = os.environ.copy()
    env['PASS_ICON_SRC'] = str(src.resolve())
    env['PASS_ICON_DST'] = str(dst.resolve())
    try:
        res = subprocess.run(
            [ps, '-NoProfile', '-NonInteractive', '-Command', _PS_EXTRACT_SCRIPT],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if res.returncode == 0 and dst.is_file():
            return load_custom_icon_data_uri(home, tool_id)
    except (OSError, subprocess.SubprocessError):
        pass
    return ''

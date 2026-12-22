"""Build the native Windows PRM-PASS-v<version>.exe launcher with embedded version metadata and icon."""
from io import BytesIO
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
APP_NAME = "PRM-PASS"
ICON_PATH = ROOT / "assets" / "prm-pass.ico"
LAUNCHER_SRC = ROOT / "launcher" / "Program.cs"
CSC_CANDIDATES = (
    Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
)


def read_version():
    pkg = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    version = str(pkg["version"]).strip()
    parts = version.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"frontend/package.json 版本号格式无效：{version}")
    return version


def _render_icon_png(size):
    sys.path.insert(0, str(ROOT / "runtime"))
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch

    dpi = 100
    fig = Figure(figsize=(size / dpi, size / dpi), dpi=dpi, facecolor="none")
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    # Rounded dark navy-teal badge
    badge = FancyBboxPatch(
        (6, 6), 88, 88,
        boxstyle="round,pad=0,rounding_size=18",
        facecolor="#1E4F7A", edgecolor="#143757", linewidth=max(1.0, size / 48),
    )
    ax.add_patch(badge)

    # Subtle baseline
    ax.plot([16, 84], [24, 24], color="#7FA8CA", linewidth=max(1.0, size / 64), alpha=0.85, zorder=2)

    # Smooth chromatogram peaks (MS1 primary blue-white + MS2 warm coral)
    xs = [16 + 68 * i / 120 for i in range(121)]
    y1 = [24 + 54 * math.exp(-0.5 * ((x - 43) / 10.5) ** 2) for x in xs]
    y2 = [24 + 38 * math.exp(-0.5 * ((x - 63) / 9.0) ** 2) for x in xs]

    ax.fill_between(xs, 24, y1, color="#92CADF", alpha=0.45, zorder=3)
    ax.fill_between(xs, 24, y2, color="#E4845C", alpha=0.50, zorder=4)
    lw = max(1.6, size / 32)
    ax.plot(xs, y1, color="#FFFFFF", linewidth=lw, solid_capstyle="round", zorder=5)
    ax.plot(xs, y2, color="#F7B385", linewidth=lw * 0.9, solid_capstyle="round", zorder=6)

    # Integration boundary ticks for larger sizes
    if size >= 32:
        ax.plot([25, 25], [20, 74], color="#D6EAF8", linewidth=max(0.9, size / 96), linestyle="--", alpha=0.75, zorder=4)
        ax.plot([61, 61], [20, 74], color="#D6EAF8", linewidth=max(0.9, size / 96), linestyle="--", alpha=0.75, zorder=4)

    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, transparent=True)
    return buf.getvalue()


def build_icon(path=ICON_PATH):
    sizes = (16, 32, 48, 64, 256)
    images = [_render_icon_png(size) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    entries = []
    offset = 6 + 16 * len(images)
    for size, data in zip(sizes, images):
        dim = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b"".join(entries) + b"".join(images))
    return path


def find_csc():
    for candidate in CSC_CANDIDATES:
        if candidate.is_file():
            return candidate
    raise RuntimeError("未找到 Windows .NET Framework csc.exe，无法编译 EXE 启动程序")


def build_exe():
    version = read_version()
    csc = find_csc()
    icon = build_icon(ICON_PATH)
    output = ROOT / f"{APP_NAME}-v{version}.exe"

    assembly_info = f'''using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("{APP_NAME} v{version}")]
[assembly: AssemblyDescription("{APP_NAME} prm-PASEF 定量工作台 v{version}")]
[assembly: AssemblyConfiguration("Release")]
[assembly: AssemblyCompany("{APP_NAME}")]
[assembly: AssemblyProduct("{APP_NAME}")]
[assembly: AssemblyCopyright("{APP_NAME}")]
[assembly: AssemblyVersion("{version}.0")]
[assembly: AssemblyFileVersion("{version}.0")]
[assembly: AssemblyInformationalVersion("{version}")]
[assembly: ComVisible(false)]
'''

    with TemporaryDirectory(prefix=".prmpass-build-", dir=ROOT) as temp:
        asm_path = Path(temp) / "AssemblyInfo.cs"
        asm_path.write_text(assembly_info, encoding="utf-8")
        temp_out = Path(temp) / output.name
        cmd = [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/utf8output",
            f"/win32icon:{icon}",
            f"/out:{temp_out}",
            "/r:System.Windows.Forms.dll",
            str(LAUNCHER_SRC),
            str(asm_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not temp_out.is_file():
            raise RuntimeError(f"编译启动程序失败：\n{res.stdout}\n{res.stderr}")
        temp_out.replace(output)

    for old in ROOT.glob(f"{APP_NAME}-v*.exe"):
        if old.resolve() != output.resolve():
            old.unlink(missing_ok=True)

    print(f"Built {output} (v{version}, {output.stat().st_size:,} bytes)")
    return output


if __name__ == "__main__":
    build_exe()

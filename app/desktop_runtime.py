"""Read-only desktop runtime diagnostics; never install or update packages."""
from __future__ import annotations

import importlib
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime

from app.proteomics import PROJECT_DIR, PipelineError, find_rscript

R_PACKAGES = ("readxl", "writexl", "ggplot2", "ggrepel", "pheatmap", "gtable")
_PROBE = '''args <- commandArgs(TRUE)
if (length(args) && dir.exists(args[1])) .libPaths(c(args[1], .libPaths()))
cat("VERSION\\t", as.character(getRversion()), "\\n", sep="")
for (p in c("readxl","writexl","ggplot2","ggrepel","pheatmap","gtable")) {
  v <- if (requireNamespace(p, quietly=TRUE)) as.character(packageVersion(p)) else "MISSING"
  if (p == "writexl" && v != "MISSING" && !all(c("xl_sheet","xl_col_spec") %in% getNamespaceExports(p))) v <- paste0("INCOMPATIBLE:", v)
  cat("PACKAGE\\t", p, "\\t", v, "\\n", sep="")
}
for (p in .libPaths()) cat("LIBRARY\\t", p, "\\n", sep="")
'''


def rscript_path(value: str = "") -> Path:
    if not value:
        return find_rscript()
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_file() or path.name.casefold() not in {"rscript.exe", "rscript"}:
        raise PipelineError("请选择存在的 Rscript.exe（或 Rscript）绝对路径。")
    return path.resolve()


def probe_runtime(value: str = "") -> dict:
    report = {"ready": False, "available": False, "path": "", "configured_path": value,
              "version": "", "packages": [{'name': name, 'version': '', 'ready': False, 'error': '未检查：R 不可用'} for name in R_PACKAGES],
              "libraries": [], "python": [], "error": "",
              "checked_at": datetime.now().astimezone().isoformat()}
    for name in ("numpy", "openpyxl", "matplotlib"):
        try:
            module = importlib.import_module(name)
            report["python"].append({"name": name, "ready": True, "version": module.__version__})
        except Exception as exc:
            report["python"].append({"name": name, "ready": False, "version": "", "error": type(exc).__name__})
    report["python_version"] = sys.version.split()[0]
    try:
        executable = rscript_path(value)
        report["path"] = str(executable)
        process = subprocess.run([str(executable), "--vanilla", "-e", _PROBE, str(PROJECT_DIR / ".Rlib")],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                                 cwd=PROJECT_DIR, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if process.returncode:
            raise PipelineError("R 启动检查失败：" + (process.stderr.strip()[-1500:] or f"退出码 {process.returncode}"))
        packages = {}
        for line in process.stdout.splitlines():
            fields = line.split("\t")
            if len(fields) == 2 and fields[0] == "VERSION": report["version"] = fields[1]
            elif len(fields) == 3 and fields[0] == "PACKAGE" and fields[1] in R_PACKAGES:
                packages[fields[1]] = fields[2]
            elif len(fields) == 2 and fields[0] == "LIBRARY": report["libraries"].append(fields[1])
        if not report["version"] or set(packages) != set(R_PACKAGES):
            raise PipelineError("R 未返回完整的依赖检查结果，请核对所选运行程序。")
        report["available"] = True
        report["packages"] = [{"name": name, "version": "" if packages[name] == "MISSING" else packages[name].removeprefix('INCOMPATIBLE:'),
                               "ready": packages[name] != "MISSING" and not packages[name].startswith('INCOMPATIBLE:'),
                               "error": '缺少 xl_sheet / xl_col_spec 接口' if packages[name].startswith('INCOMPATIBLE:') else ''} for name in R_PACKAGES]
        report["ready"] = all(p["ready"] for p in report["packages"])
    except subprocess.TimeoutExpired:
        report["error"] = "R 环境检查超过 30 秒，已终止检查进程。"
    except (PipelineError, OSError) as exc:
        report["error"] = str(exc)
    return report

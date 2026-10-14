"""Archive the completed portable folder without bundling local run data."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    package = project / "dist" / "ProMS PASS"
    archive_path = project / "dist" / "ProMS-PASS-portable.zip"
    if not (package / "ProMS PASS.exe").is_file():
        raise SystemExit(f"Package executable missing: {package}")
    if not (package / "_internal").is_dir():
        raise SystemExit(f"Package runtime missing: {package}")
    with ZipFile(archive_path, mode="x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(package.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(package)
            if relative.parts[0] in {"runs", "logs"}:
                continue
            archive.write(path, Path(package.name) / relative)
    print(f"Portable archive ready: {archive_path}")


if __name__ == "__main__":
    main()

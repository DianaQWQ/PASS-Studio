"""Command-line entry point for the same converter used by the desktop."""

import argparse
import json
import multiprocessing
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "runtime"))

from conversion import export_workbook, inspect_source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("files", type=Path, nargs="+")
    export = commands.add_parser("export")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    failed = False
    for path in args.files:
        try:
            if args.command == "inspect":
                result = inspect_source(path)
            else:
                last = ("", -1)

                def progress(stage, count, total):
                    nonlocal last
                    mark = stage, count // 250_000
                    if mark != last:
                        print(json.dumps({"source": path.name, "stage": stage, "rows": count, "total": total}),
                              file=sys.stderr, flush=True)
                        last = mark

                result = export_workbook(path, args.output, progress)
            print(json.dumps(result), flush=True)
        except Exception as error:
            print(json.dumps({"source": str(path), "error": str(error)}), file=sys.stderr, flush=True)
            failed = True
    return int(failed)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())

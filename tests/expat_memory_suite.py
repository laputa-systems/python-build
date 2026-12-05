"""Run the Expat canary using the locked CPython and Expat include/library paths."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    required = {"EXPAT_INCLUDE_DIR", "EXPAT_LIBRARY", "PYTHON_INCLUDE_DIR", "PYTHON_LIBRARY"}
    missing = sorted(required - os.environ.keys())
    if missing:
        print(f"missing environment variable(s): {', '.join(missing)}", file=sys.stderr)
        return 2
    include_dir = Path(os.environ["EXPAT_INCLUDE_DIR"]).resolve()
    library = Path(os.environ["EXPAT_LIBRARY"]).resolve()
    python_include = Path(os.environ["PYTHON_INCLUDE_DIR"]).resolve()
    python_library = Path(os.environ["PYTHON_LIBRARY"]).resolve()
    for name, path, is_directory in (
        ("EXPAT_INCLUDE_DIR", include_dir, True),
        ("EXPAT_LIBRARY", library, False),
        ("PYTHON_INCLUDE_DIR", python_include, True),
        ("PYTHON_LIBRARY", python_library, False),
    ):
        if (is_directory and not path.is_dir()) or (not is_directory and not path.is_file()):
            kind = "directory" if is_directory else "file"
            print(f"{name} does not name an existing {kind}: {path}", file=sys.stderr)
            return 2
    link_args = shlex.split(os.environ.get("EXPAT_LINK_ARGS", ""))

    root = Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "expat-memory-suite.c"
    scratch = root / ".work" / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="expat-memory-suite-", dir=scratch) as tmp:
        executable = Path(tmp) / "expat-memory-suite"
        command = [
            *shlex.split(os.environ.get("CC", "cc")),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(include_dir),
            "-I",
            str(python_include),
            str(fixture),
            str(library),
            f"-Wl,-rpath,{library.parent}",
            str(python_library),
            f"-Wl,-rpath,{python_library.parent}",
            *link_args,
            "-o",
            str(executable),
        ]
        compiled = subprocess.run(command, check=False)
        if compiled.returncode != 0:
            return compiled.returncode
        environment = os.environ.copy()
        environment["LD_LIBRARY_PATH"] = os.pathsep.join(
            filter(
                None,
                (
                    str(library.parent),
                    str(python_library.parent),
                    environment.get("LD_LIBRARY_PATH", ""),
                ),
            )
        )
        if python_home := os.environ.get("EXPAT_PYTHONHOME"):
            environment["PYTHONHOME"] = python_home
        return subprocess.run([str(executable)], env=environment, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())

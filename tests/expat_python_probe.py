"""Compare the locked CPython extension against reference and candidate Expat."""

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    names = (
        "CPYTHON_SOURCE", "PYTHON_HOME", "EXPAT_INCLUDE_DIR", "EXPAT_CONFIG_DIR",
        "EXPAT_LIBRARY", "EXPAT_REFERENCE_LIBRARY",
    )
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        print("missing environment variables: " + ", ".join(missing), file=sys.stderr)
        return 2
    paths = {name: Path(os.environ[name]).resolve(strict=True) for name in names}
    fixtures = Path(__file__).resolve().parent / "fixtures"
    compiler = shlex.split(os.environ.get("CC", "cc"))
    link_args = shlex.split(os.environ.get("EXPAT_LINK_ARGS", ""))
    python = paths["PYTHON_HOME"] / "bin/python3.15"
    environment = os.environ.copy()
    environment["PYTHONHOME"] = str(paths["PYTHON_HOME"])
    environment.pop("PYTHONPATH", None)

    def run(command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=60)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def build(command: list[str]) -> None:
        result = run(command)
        if result.returncode:
            raise RuntimeError(f"command failed: {shlex.join(command)}\n{result.stderr}")

    with tempfile.TemporaryDirectory(prefix="expat-python-probe-") as tmp:
        root = Path(tmp)
        module = root / "pyexpat.so"
        source = paths["CPYTHON_SOURCE"] / "Modules/pyexpat.c"
        includes = [
            "-I", str(paths["PYTHON_HOME"] / "include/python3.15"),
            "-I", str(paths["PYTHON_HOME"] / "include/python3.15/internal"),
            "-I", str(paths["EXPAT_CONFIG_DIR"]),
            "-I", str(paths["EXPAT_INCLUDE_DIR"]),
        ]
        obj = root / "pyexpat.o"
        build([*compiler, "-O0", "-fPIC", *includes, "-c", str(source), "-o", str(obj)])
        build([*compiler, "-shared", str(obj), str(paths["EXPAT_LIBRARY"]), *link_args, "-o", str(module)])
        candidate_env = dict(environment, PYTHONPATH=str(root))
        initial = run([str(python), "-c", "import pyexpat"], env=candidate_env)
        identity = run([str(python), "-c", "import pyexpat, sys; print(sys.version_info[:3]); print(pyexpat.EXPAT_VERSION)"], env=environment)
        if identity.returncode or identity.stdout.splitlines() != ["(3, 15, 1)", "expat_2.8.1"]:
            raise RuntimeError(f"reference runtime is not CPython 3.15.1 with Expat 2.8.1: {identity.stdout}{identity.stderr}")
        baseline = run([str(python), str(fixtures / "expat-python-probe.py")], env=environment)
        if baseline.returncode:
            raise RuntimeError(f"reference probe failed: {baseline.stderr}")
        used_shim = initial.returncode != 0
        if used_shim:
            if "XML_SetHashSalt16Bytes" not in initial.stderr:
                raise RuntimeError(f"candidate import failed for another reason: {initial.stderr}")
            shim = root / "hash-salt.o"
            build([*compiler, "-fPIC", "-I", str(paths["EXPAT_INCLUDE_DIR"]), "-c",
                   str(fixtures / "expat-hash-salt-probe.c"), "-o", str(shim)])
            build([*compiler, "-shared", str(obj), str(shim), str(paths["EXPAT_LIBRARY"]),
                   *link_args, "-o", str(module)])
        candidate = run([str(python), str(fixtures / "expat-python-probe.py")], env=candidate_env)
        if candidate.returncode:
            raise RuntimeError(f"diagnostic candidate probe failed: {candidate.stderr}")
        suspension = {}
        for name, library in (("reference", paths["EXPAT_REFERENCE_LIBRARY"]),
                              ("candidate", paths["EXPAT_LIBRARY"])):
            executable = root / name
            build([*compiler, "-Wall", "-Wextra", "-Werror", "-I", str(paths["EXPAT_INCLUDE_DIR"]),
                   str(fixtures / "expat-suspension-probe.c"), str(library), *link_args, "-o", str(executable)])
            result = run([str(executable)])
            if result.returncode:
                raise RuntimeError(f"{name} suspension probe failed: {result.stderr}")
            suspension[name] = result.stdout.strip()
        salt = {}
        for name, library in (("reference", paths["EXPAT_REFERENCE_LIBRARY"]),
                              ("candidate", paths["EXPAT_LIBRARY"])):
            if name == "candidate" and used_shim:
                salt[name] = None
                continue
            executable = root / f"{name}-salt"
            build([*compiler, "-Wall", "-Wextra", "-Werror", "-I", str(paths["EXPAT_INCLUDE_DIR"]),
                   str(fixtures / "expat-salt-probe.c"), str(library), *link_args, "-o", str(executable)])
            result = run([str(executable)])
            if result.returncode:
                raise RuntimeError(f"{name} salt probe failed: {result.stderr}")
            salt[name] = result.stdout.strip()
        report = {
            "reference_runtime": identity.stdout.strip(),
            "unmodified_candidate_import": {"exit": initial.returncode, "stderr": initial.stderr.strip()},
            "reference": json.loads(baseline.stdout),
            "diagnostic_shim_used": used_shim,
            "candidate": json.loads(candidate.stdout),
            "suspension": suspension,
            "salt": salt,
        }
        print(json.dumps(report, indent=2, sort_keys=True))
        return int(initial.returncode != 0 or report["reference"] != report["candidate"]
                   or suspension["reference"] != suspension["candidate"] or salt["reference"] != salt["candidate"])


class Interrupted(BaseException):
    def __init__(self, signum: int) -> None:
        self.signum = signum


def terminate(signum, _frame):
    raise Interrupted(signum)


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(sig, terminate)
    try:
        result = main()
    except Interrupted as error:
        print("Interrupted; temporary probe files are removed. Re-run to try again.", file=sys.stderr)
        signal.signal(error.signum, signal.SIG_DFL)
        os.kill(os.getpid(), error.signum)
        raise
    raise SystemExit(result)

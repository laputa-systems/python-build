#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import differential_tls

REFERENCE_BACKEND_PREFIX = "OpenSSL 3.5.7"
PRODUCT_BACKEND_PREFIX = "Rustls "
CONTAINER_WORKSPACE = "/work"


def minimum_case_count() -> int:
    return (
        len(differential_tls.LEAVES) * len(differential_tls.HOSTS)
        + len(differential_tls.CHAIN_CASES)
        + len(differential_tls.CRL_CASES)
    )


def verify(reference: dict, product: dict) -> None:
    if not str(reference.get("backend", "")).startswith(REFERENCE_BACKEND_PREFIX):
        raise ValueError(f"reference backend is not {REFERENCE_BACKEND_PREFIX}: {reference.get('backend')!r}")
    if not str(product.get("backend", "")).startswith(PRODUCT_BACKEND_PREFIX):
        raise ValueError(f"product backend is not {PRODUCT_BACKEND_PREFIX.strip()}: {product.get('backend')!r}")
    reference_cases = set(reference["results"])
    product_cases = set(product["results"])
    if reference_cases != product_cases:
        raise ValueError(
            "interpreters ran different cases: "
            f"{sorted(reference_cases ^ product_cases)[:5]}"
        )
    if len(reference_cases) < minimum_case_count():
        raise ValueError(f"only {len(reference_cases)} cases ran; expected at least {minimum_case_count()}")


def container_path(path: Path, workspace: Path) -> str:
    return f"{CONTAINER_WORKSPACE}/{path.resolve().relative_to(workspace)}"


def run_command(
    python: Path,
    script: Path,
    corpus: Path,
    output: Path,
    workspace: Path,
    image: str | None,
    platform: str | None,
    user: str,
) -> list[str]:
    if image is None:
        return [str(python), "-I", str(script), "run", str(corpus), str(output)]
    return [
        "docker", "run", "--rm", "--platform", str(platform), "--network", "none",
        "--user", user,
        "--volume", f"{workspace}:{CONTAINER_WORKSPACE}",
        "--workdir", CONTAINER_WORKSPACE,
        image,
        container_path(python, workspace), "-I", container_path(script, workspace), "run",
        container_path(corpus, workspace), container_path(output, workspace),
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Run the differential TLS corpus under the OpenSSL reference and the product"
    )
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--container-image")
    parser.add_argument("--container-platform")
    arguments = parser.parse_args(argv)
    if (arguments.container_image is None) != (arguments.container_platform is None):
        parser.error("--container-image and --container-platform go together")

    workspace = Path.cwd().resolve()
    output = arguments.output.resolve()
    corpus = output / "corpus"
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-I", str(ROOT / "backend" / "differential_tls.py"), "corpus", str(corpus)],
        check=True,
    )
    user = f"{os.getuid()}:{os.getgid()}"
    script = ROOT / "backend" / "differential_tls.py"
    for label, python in (("reference", arguments.reference), ("product", arguments.product)):
        subprocess.run(
            run_command(
                python, script, corpus, output / f"{label}.json", workspace,
                arguments.container_image, arguments.container_platform, user,
            ),
            check=True,
        )
    reports = [json.loads((output / f"{label}.json").read_text()) for label in ("reference", "product")]
    try:
        verify(*reports)
    except ValueError as error:
        raise SystemExit(f"differential verification failed: {error}") from error
    differences = io.StringIO()
    with contextlib.redirect_stdout(differences):
        differential_tls.diff(output / "reference.json", output / "product.json")
    (output / "differences.txt").write_text(differences.getvalue())
    sys.stdout.write(differences.getvalue())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

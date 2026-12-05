from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github" / "scripts"))

import run_differential


def report(backend: str, cases: dict[str, str]) -> dict:
    return {"backend": backend, "results": cases}


class DifferentialRunTests(unittest.TestCase):
    def cases(self, count: int) -> dict[str, str]:
        return {f"case {index}": "ok" for index in range(count)}

    def test_accepts_matching_reference_and_product_runs(self) -> None:
        cases = self.cases(run_differential.minimum_case_count())
        run_differential.verify(report("OpenSSL 3.5.7 1 Jan 2026", cases), report("Rustls 0.23", cases))

    def test_rejects_a_reference_that_is_not_the_locked_openssl(self) -> None:
        cases = self.cases(run_differential.minimum_case_count())
        with self.assertRaisesRegex(ValueError, "reference backend"):
            run_differential.verify(report("Rustls 0.23", cases), report("Rustls 0.23", cases))

    def test_rejects_a_product_that_is_not_rustls(self) -> None:
        cases = self.cases(run_differential.minimum_case_count())
        with self.assertRaisesRegex(ValueError, "product backend"):
            run_differential.verify(report("OpenSSL 3.5.7", cases), report("OpenSSL 3.5.7", cases))

    def test_rejects_runs_over_different_cases(self) -> None:
        cases = self.cases(run_differential.minimum_case_count())
        other = {**cases, "extra": "ok"}
        with self.assertRaisesRegex(ValueError, "different cases"):
            run_differential.verify(report("OpenSSL 3.5.7", cases), report("Rustls 0.23", other))

    def test_rejects_a_truncated_corpus(self) -> None:
        cases = self.cases(3)
        with self.assertRaisesRegex(ValueError, "expected at least"):
            run_differential.verify(report("OpenSSL 3.5.7", cases), report("Rustls 0.23", cases))

    def test_native_command_runs_the_interpreter_directly(self) -> None:
        workspace = Path("/workspace")
        command = run_differential.run_command(
            Path("/opt/python3.15"), Path("/workspace/backend/differential_tls.py"), Path("/workspace/out/corpus"), Path("/workspace/out/reference.json"),
            workspace, None, None, "1000:1000",
        )
        self.assertEqual(
            command,
            [
                "/opt/python3.15", "-I", "/workspace/backend/differential_tls.py", "run",
                "/workspace/out/corpus", "/workspace/out/reference.json",
            ],
        )

    def test_container_command_maps_workspace_paths_and_isolates_the_network(self) -> None:
        workspace = Path("/workspace")
        command = run_differential.run_command(
            Path("/workspace/.work/prefix/bin/python3.15"), Path("/workspace/backend/differential_tls.py"),
            Path("/workspace/.work/out/corpus"), Path("/workspace/.work/out/product.json"), workspace, "alpine@sha256:abc", "linux/amd64", "1000:1000",
        )
        self.assertEqual(command[:2], ["docker", "run"])
        self.assertIn("--network", command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertEqual(command[command.index("--user") + 1], "1000:1000")
        self.assertEqual(command[command.index("--volume") + 1], "/workspace:/work")
        image = command.index("alpine@sha256:abc")
        self.assertEqual(command[image + 1], "/work/.work/prefix/bin/python3.15")
        self.assertEqual(command[image + 3], "/work/backend/differential_tls.py")
        self.assertEqual(command[-2:], ["/work/.work/out/corpus", "/work/.work/out/product.json"])


if __name__ == "__main__":
    unittest.main()

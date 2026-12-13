from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github" / "scripts"))

from verify_uv_python import verify_identity


class UvInterpreterTests(unittest.TestCase):
    def test_verifies_interpreter_identity_and_fresh_install_location(self) -> None:
        install_dir = ROOT / ".work" / "ci-test-install"
        verify_identity(
            install_dir,
            (3, 15, 1),
            (3, 15, 1),
            "linux",
            "aarch64",
            "cpython",
            "linux",
            "aarch64",
            install_dir / "bin" / "python3.15",
            install_dir,
        )

    def test_rejects_wrong_identity_version_and_paths(self) -> None:
        install_dir = ROOT / ".work" / "ci-test-install"
        arguments = (
            install_dir,
            (3, 15, 1),
            (3, 15, 1),
            "linux",
            "aarch64",
            "cpython",
            "linux",
            "aarch64",
            install_dir / "bin" / "python3.15",
            install_dir,
        )
        wrong_version = (*arguments[:2], (3, 15, 0), *arguments[3:])
        with self.assertRaisesRegex(ValueError, "Python version"):
            verify_identity(*wrong_version)
        wrong_machine = (*arguments[:4], "x86_64", *arguments[5:])
        with self.assertRaisesRegex(ValueError, "machine"):
            verify_identity(*wrong_machine)
        outside_install = (*arguments[:8], Path("/usr/bin/python3"), *arguments[9:])
        with self.assertRaisesRegex(ValueError, "escaped"):
            verify_identity(*outside_install)


WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE_TARGETS = ("aarch64-apple-darwin", "x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl")


def pinned_actions(workflow: str) -> list[tuple[str, str]]:
    return re.findall(r"^\s+uses: ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)@([^\s]+)", workflow, re.MULTILINE)


def locked_uses(workflow_path: str) -> dict[str, str]:
    lock = (WORKFLOWS / "actions.lock").read_text()
    workflows = lock.split("workflows:\n", 1)[1].split("dependencies:\n", 1)[0]
    workflow = re.search(
        rf"(?m)^    '{re.escape(workflow_path)}':\n((?:        - '[^']+'\n)*)",
        workflows,
    )
    if workflow is None:
        return {}
    references = re.findall(r"(?m)^        - '([^']+)'$", workflow.group(1))
    dependencies = lock.split("dependencies:\n", 1)[1]
    commits = {}
    for dependency in re.finditer(r"(?m)^    '([^']+)':\n((?:        [^\n]*\n)*)", dependencies):
        commit = re.search(r"(?m)^        commit: 'sha1-([0-9a-f]{40})'$", dependency.group(2))
        if commit is not None:
            commits[dependency.group(1)] = commit.group(1)
    return {reference: commits[reference] for reference in references if reference in commits}


def assert_actions_are_pinned(test: unittest.TestCase, workflow: str, workflow_path: str) -> None:
    references = pinned_actions(workflow)
    test.assertTrue(references)
    locked = locked_uses(workflow_path)
    for action, revision in references:
        with test.subTest(action=action, revision=revision):
            if re.fullmatch(r"[0-9a-f]{40}", revision):
                continue
            repository = "/".join(action.split("/")[:2])
            pin = f"{repository}@{revision}"
            test.assertIn(pin, locked)
            test.assertRegex(locked[pin], r"\A[0-9a-f]{40}\Z")


class WorkflowContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = (WORKFLOWS / "release.yml").read_text()

    def test_all_actions_use_full_commit_pins(self) -> None:
        assert_actions_are_pinned(self, self.workflow, ".github/workflows/release.yml")

    def test_preflight_and_tests_run_before_assembly(self) -> None:
        self.assertFalse((WORKFLOWS / "build.yml").exists())
        preflight = self.workflow.index("  preflight:")
        tests = self.workflow.index("- name: Run fast controller tests")
        assemble = self.workflow.index("  assemble:")
        self.assertLess(preflight, tests)
        self.assertLess(tests, assemble)
        self.assertEqual(self.workflow.count("needs: [preflight, test]"), 1)
        self.assertIn("workflow_dispatch:\n\npermissions: {}", self.workflow)
        self.assertIn('"$REF" != "refs/heads/$default_branch"', self.workflow)

    def test_targets_and_release_gate_use_current_contract(self) -> None:
        self.assertIn('PYTHON_VERSION: "3.15.1"', self.workflow)
        self.assertEqual(self.workflow.count("runs-on: xcode-27"), 1)
        self.assertIn("- runs-on: ubuntu-26.04\n", self.workflow)
        self.assertIn("runs-on: ubuntu-26.04-arm", self.workflow)
        self.assertNotRegex(self.workflow, r"ubuntu-(latest|24\.04)")
        for target in RELEASE_TARGETS:
            self.assertIn(target, self.workflow)
        self.assertIn('gh release create "$RELEASE_TAG" release/*', self.workflow)
        self.assertIn('--target "$GITHUB_SHA"', self.workflow)
        self.assertIn("--prerelease --verify-tag", self.workflow)
        self.assertIn('--notes-file "$RUNNER_TEMP/release-notes.md"', self.workflow)
        self.assertIn("- name: Write release notes", self.workflow)
        self.assertEqual(
            set(re.findall(r"RELEASE_TAG: (.+)", self.workflow)),
            {"release-${{ github.sha }}"},
        )
        self.assertIn("(cd release && sha256sum -c SHA256SUMS)", self.workflow)
        self.assertIn('--build "$build_id"', self.workflow)
        self.assertNotIn("GH_TOKEN", self.workflow.split("  assemble:", 1)[1].split("  release:", 1)[0])
        self.assertNotIn("3.14", self.workflow)
        self.assertNotIn("macos-26", self.workflow)
        self.assertNotIn("1.2x", self.workflow)
        self.assertNotIn("python-build-standalone size", self.workflow)
        self.assertNotIn("brew update", self.workflow)
        self.assertNotIn("brew upgrade", self.workflow)
        self.assertNotIn("openssl-free-linux-arm64", self.workflow)

    def test_release_assembles_the_artifacts_of_the_reference_qualified_commit(self) -> None:
        preflight = self.workflow.split("  test:", 1)[0]
        self.assertIn("reference_run_id: ${{ steps.reference.outputs.run_id }}", preflight)
        self.assertIn("REFERENCE_WORKFLOW: reference-qualification.yml", preflight)
        self.assertIn("require-reference-qualification.ts", preflight)
        assemble = self.workflow.split("  assemble:", 1)[1].split("  smoke-macos:", 1)[0]
        self.assertIn("needs: [preflight, test]", assemble)
        self.assertIn("actions: read", assemble)
        for target in RELEASE_TARGETS:
            with self.subTest(target=target):
                self.assertIn(f"name: dist-{target}\n          path: dist/{target}\n          run-id: ", assemble)
        self.assertEqual(assemble.count("run-id: ${{ needs.preflight.outputs.reference_run_id }}"), 3)
        self.assertEqual(assemble.count("github-token: ${{ github.token }}"), 3)

    def test_release_builds_nothing_and_runs_no_reference_openssl(self) -> None:
        self.assertNotIn("  build-macos:", self.workflow)
        self.assertNotIn("  build-linux:", self.workflow)
        for forbidden in (
            "build.py build",
            "build.py fetch",
            "backend/build-no-openssl.py",
            "backend/docker-linux.py",
            "backend/differential_tls.py",
            "backend/qualify-no-openssl",
            "build-linux-reference",
            "--reference-python",
            "RUST_TOOLCHAIN",
            "OpenSSL reference",
            "openssl version",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.workflow)

    def test_linux_smoke_images_match_locked_architecture_digests(self):
        runtime = json.loads((ROOT / "bootstrap.lock.json").read_text())["linux_toolchain"]["runtime_image"]
        for arch in ("amd64", "arm64"):
            image = f"{runtime['reference']}@{runtime['digests'][arch]}"
            with self.subTest(arch=arch):
                self.assertIn(f"runtime_image: {image}", self.workflow)

    def test_uv_smokes_verify_exact_assets_and_fresh_install_paths(self) -> None:
        self.assertIn("UV_VERSION: \"0.13.4\"", self.workflow)
        self.assertIn("shasum -a 256 --check", self.workflow)
        self.assertIn("sha256sum --check SHA256SUMS", self.workflow)
        self.assertIn("UV_PYTHON_INSTALL_DIR", self.workflow)
        self.assertIn("UV_PYTHON_CACHE_DIR", self.workflow)
        self.assertIn("UV_CACHE_DIR", self.workflow)
        self.assertIn("verify_uv_python.py", self.workflow)
        self.assertNotIn("uv/install.sh", self.workflow)

    def test_uv_smokes_pin_verified_uv_hashes(self) -> None:
        expected = {
            "e0b1d4743ce64c55d9f0f4a444afa6b81125680070ee04e853fcd0f6c1ebf8f1",
            "28d4385f9f9d1d1c7654d85b3855e0e2615b2f6cc13136a2edff858bbdc16ff1",
            "253a17cadcb659ae77a0fe3b9a2f1c14297528d480c421899e61e64d64f24e8f",
        }
        for digest in expected:
            with self.subTest(digest=digest[:12]):
                self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")
                self.assertIn(digest, self.workflow)


class ReferenceWorkflowContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = (WORKFLOWS / "reference-qualification.yml").read_text()

    def test_is_manual_only_and_named_for_the_reference(self) -> None:
        self.assertTrue(self.workflow.startswith("name: reference-qualification\n"))
        self.assertIn("on:\n  workflow_dispatch:\n\npermissions: {}", self.workflow)
        self.assertNotIn("pull_request", self.workflow)
        self.assertNotIn("push:", self.workflow)

    def test_all_actions_use_full_commit_pins(self) -> None:
        assert_actions_are_pinned(self, self.workflow, ".github/workflows/reference-qualification.yml")

    def test_tests_run_before_builds(self) -> None:
        tests = self.workflow.index("- name: Run fast controller tests")
        macos_build = self.workflow.index("  build-macos:")
        linux_build = self.workflow.index("  build-linux:")
        self.assertLess(tests, macos_build)
        self.assertLess(tests, linux_build)
        self.assertEqual(self.workflow.count("needs: test"), 2)

    def test_targets_use_current_contract(self) -> None:
        self.assertIn('PYTHON_VERSION: "3.15.1"', self.workflow)
        self.assertEqual(self.workflow.count("runs-on: xcode-27"), 1)
        self.assertIn("- runs-on: ubuntu-26.04\n", self.workflow)
        self.assertIn("runs-on: ubuntu-26.04-arm", self.workflow)
        self.assertNotRegex(self.workflow, r"ubuntu-(latest|24\.04)")
        for target in RELEASE_TARGETS:
            self.assertIn(target, self.workflow)
        self.assertIn("backend/build-no-openssl.py", self.workflow)
        self.assertIn("backend/docker-linux.py", self.workflow)
        self.assertIn("build/promote_openssl_free.py", self.workflow)
        self.assertNotIn("3.14", self.workflow)
        self.assertNotIn("macos-26", self.workflow)
        self.assertNotIn("brew update", self.workflow)
        self.assertNotIn("brew upgrade", self.workflow)
        self.assertNotIn("openssl-free-linux-arm64", self.workflow)

    def test_builds_the_reference_and_qualifies_every_target_against_it(self) -> None:
        self.assertIn("name: Build the OpenSSL reference interpreter", self.workflow)
        self.assertIn("python3.15 build.py build --target aarch64-apple-darwin", self.workflow)
        self.assertIn("--reference-python", self.workflow)
        self.assertIn("backend/qualify-no-openssl-archive.py", self.workflow)
        self.assertEqual(self.workflow.count("name: Differential TLS against the OpenSSL reference"), 2)
        self.assertEqual(self.workflow.count(".github/scripts/run_differential.py"), 2)
        self.assertIn('--container-image "$RUNTIME_IMAGE"', self.workflow)
        self.assertIn("--reference \"$REFERENCE_PYTHON\" --product \"$PRODUCT_PYTHON\"", self.workflow)

    def test_uploads_the_artifacts_the_release_assembles(self) -> None:
        self.assertIn("name: dist-aarch64-apple-darwin", self.workflow)
        self.assertIn("name: dist-${{ matrix.triple }}", self.workflow)
        self.assertIn("name: differential-${{ matrix.triple }}", self.workflow)
        self.assertIn("name: differential-aarch64-apple-darwin", self.workflow)

    def test_build_jobs_bind_artifacts_to_the_checked_out_revision(self) -> None:
        self.assertIn("PYTHON_BUILD_SOURCE_REVISION: ${{ github.sha }}", self.workflow)
        self.assertIn("PYTHON_BUILD_SOURCE_DIRTY", self.workflow)
        self.assertIn('--source-revision "$GITHUB_SHA"', self.workflow)
        self.assertIn('--revision "$GITHUB_SHA"', self.workflow)
        self.assertIn("ref: ${{ github.sha }}", self.workflow)

    def test_linux_runtime_images_match_locked_architecture_digests(self):
        runtime = json.loads((ROOT / "bootstrap.lock.json").read_text())["linux_toolchain"]["runtime_image"]
        for arch in ("amd64", "arm64"):
            image = f"{runtime['reference']}@{runtime['digests'][arch]}"
            with self.subTest(arch=arch):
                self.assertIn(f"runtime_image: {image}", self.workflow)


class OrdinaryCiTests(unittest.TestCase):
    def test_pull_request_and_lint_workflows_install_and_run_no_openssl(self) -> None:
        for name in ("ci.yml", "lint.yml", "release.yml"):
            workflow = (WORKFLOWS / name).read_text()
            with self.subTest(workflow=name):
                self.assertNotRegex(workflow, r"(?i)openssl|libssl|libcrypto")


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
HELPER_PATH = REPOSITORY / "backend" / "rust_licenses.py"
SPEC = importlib.util.spec_from_file_location("rust_license_helper", HELPER_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load Rust license helper")
HELPER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = HELPER
SPEC.loader.exec_module(HELPER)


class OwnedGitNoticeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cargo_home = self.root / "cargo-home"
        self.git_root = self.cargo_home / "git" / "checkouts"
        self.registry_root = self.cargo_home / "registry" / "src"
        self.checkout = self.git_root / "graviola-hash" / (
            "000c6abf156da0b5cd6e56349e9f505b0035dc71"
        )
        self.repository = self.checkout
        self.repository.mkdir(parents=True)
        (self.repository / "LICENSE").write_text("owned Graviola license\n")

    def package(self, name: str) -> tuple[dict[str, str], Path]:
        package_root = self.repository / name
        package_root.mkdir()
        manifest = package_root / "Cargo.toml"
        manifest.write_text(f'[package]\nname = "{name}"\n')
        return (
            {
                "manifest_path": str(manifest),
                "name": name,
                "source": HELPER.GRAVIOLA_SOURCE,
            },
            package_root,
        )

    def test_pinned_crates_use_the_repository_license(self) -> None:
        for name in ("graviola", "rustls-graviola"):
            with self.subTest(name=name):
                package, package_root = self.package(name)
                resolved_root, source, notice_root = HELPER._package_location(
                    package,
                    {},
                    self.registry_root,
                    self.git_root,
                )
                self.assertEqual(resolved_root, package_root)
                self.assertEqual(source, HELPER.GRAVIOLA_SOURCE)
                self.assertEqual(notice_root, self.repository)
                self.assertEqual(
                    HELPER._notice_files(resolved_root, notice_root, None),
                    [(self.repository / "LICENSE", self.repository)],
                )

    def test_unpinned_git_source_is_rejected(self) -> None:
        package, _ = self.package("graviola")
        package["source"] = package["source"].rsplit("#", 1)[0] + "#" + "0" * 40
        with self.assertRaisesRegex(HELPER.LicenseCollectionError, "unsupported source"):
            HELPER._package_location(
                package,
                {},
                self.registry_root,
                self.git_root,
            )

    def test_notice_symlink_cannot_escape_package(self) -> None:
        package_root = self.root / "package"
        package_root.mkdir()
        outside = self.root / "outside-LICENSE"
        outside.write_text("outside license\n")
        (package_root / "LICENSE").symlink_to(outside)
        with self.assertRaisesRegex(HELPER.LicenseCollectionError, "symbolic link"):
            HELPER._notice_files(package_root, package_root, None)


if __name__ == "__main__":
    unittest.main()

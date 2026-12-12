from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from buildsys.patches import apply_patch

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
SYSTEM_CAFILE = "/etc/ssl/cert.pem"
SYSTEM_CAPATH = "/etc/ssl/certs"


def system_paths_exist(path) -> bool:
    return path in (SYSTEM_CAFILE, SYSTEM_CAPATH)


class RTLSDefaultVerifyPathsTests(unittest.TestCase):
    """The patched RTLS default trust sources, per platform (issue #47)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(
            prefix="rtls-verify-paths-", dir=os.environ.get("TMPDIR")
        )
        source = Path(cls.temporary.name) / "rtls"
        shutil.copytree(BACKEND / "vendor" / "rtls", source)
        for name in ("rtls-graviola.patch", "rtls-pyo3-0.30.patch"):
            apply_patch(source, BACKEND / name)
        spec = importlib.util.spec_from_file_location(
            "rtls_constants_under_test", source / "src" / "rtls" / "_constants.py"
        )
        cls.constants = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.constants)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def default_paths(self, platform: str, environment: dict[str, str]):
        with (
            patch.object(sys, "platform", platform),
            patch.dict(os.environ, environment, clear=True),
            patch("os.path.isfile", side_effect=system_paths_exist),
            patch("os.path.isdir", side_effect=system_paths_exist),
        ):
            return self.constants._get_default_verify_paths()

    def test_darwin_does_not_default_to_the_libressl_bundle(self) -> None:
        paths = self.default_paths("darwin", {})
        self.assertIsNone(paths.cafile)
        self.assertIsNone(paths.capath)
        self.assertEqual(paths.openssl_cafile, SYSTEM_CAFILE)
        self.assertEqual(paths.openssl_capath, SYSTEM_CAPATH)

    def test_darwin_honors_explicit_paths(self) -> None:
        paths = self.default_paths(
            "darwin",
            {"SSL_CERT_FILE": SYSTEM_CAFILE, "SSL_CERT_DIR": SYSTEM_CAPATH},
        )
        self.assertEqual(paths.cafile, SYSTEM_CAFILE)
        self.assertEqual(paths.capath, SYSTEM_CAPATH)

    def test_linux_keeps_the_system_defaults(self) -> None:
        paths = self.default_paths("linux", {})
        self.assertEqual(paths.cafile, SYSTEM_CAFILE)
        self.assertEqual(paths.capath, SYSTEM_CAPATH)


if __name__ == "__main__":
    unittest.main()

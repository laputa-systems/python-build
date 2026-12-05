import base64
import csv
import hashlib
import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from buildsys.targets import TARGETS
from buildsys.wheels import (
    LOCK,
    MACOS_DEPLOYMENT_TARGET,
    RECIPES,
    TOOLS,
    Input,
    LanePackage,
    Recipe,
    WheelLaneError,
    elf_problems,
    load_lock,
    load_registries,
    macho_problems,
    platform_tag,
    retag,
)

DIST_INFO = "demo-1.0.dist-info"
REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("wheel_lane_driver", REPO / "build" / "wheels.py")
DRIVER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = DRIVER
SPEC.loader.exec_module(DRIVER)


def _record_hash(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _write_wheel(path: Path, tags: list[str], *, blank_after_tags: bool = False) -> None:
    members = {
        "demo/__init__.py": b"VALUE = 1\n",
        "demo/_native.so": b"\x7fELF binary",
        f"{DIST_INFO}/METADATA": b"Metadata-Version: 2.1\nName: demo\nVersion: 1.0\n",
        f"{DIST_INFO}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: false\n"
            + "".join(f"Tag: {tag}\n" for tag in tags)
            + ("\n" if blank_after_tags else "")
        ).encode(),
    }
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name, data in members.items():
        writer.writerow([name, _record_hash(data), str(len(data))])
    writer.writerow([f"{DIST_INFO}/RECORD", "", ""])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
        archive.writestr(f"{DIST_INFO}/RECORD", record.getvalue())


class RetagTests(unittest.TestCase):
    def test_retag_renames_the_wheel_and_keeps_its_record_consistent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "demo-1.0-cp315-cp315-linux_x86_64.whl"
            _write_wheel(source, ["cp315-cp315-linux_x86_64"])
            tagged = retag(source, "musllinux_1_2_x86_64", root / "out")
            self.assertEqual(tagged.name, "demo-1.0-cp315-cp315-musllinux_1_2_x86_64.whl")
            with zipfile.ZipFile(tagged) as archive:
                wheel = archive.read(f"{DIST_INFO}/WHEEL")
                self.assertIn(b"Tag: cp315-cp315-musllinux_1_2_x86_64\n", wheel)
                self.assertNotIn(b"linux_x86_64\n", wheel.replace(b"musllinux_1_2_x86_64", b""))
                rows = {
                    row[0]: row
                    for row in csv.reader(io.StringIO(archive.read(f"{DIST_INFO}/RECORD").decode()))
                }
                for name in archive.namelist():
                    if name.endswith("RECORD"):
                        continue
                    data = archive.read(name)
                    self.assertEqual(rows[name][1:], [_record_hash(data), str(len(data))], name)
                self.assertEqual(archive.read("demo/_native.so"), b"\x7fELF binary")

    def test_retag_collapses_several_platform_tags_into_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "demo-1.0-cp315-cp315-macosx_11_0_arm64.whl"
            _write_wheel(source, ["cp315-cp315-macosx_11_0_arm64", "cp315-cp315-macosx_12_0_arm64"])
            tagged = retag(source, "macosx_15_0_arm64", root / "out")
            with zipfile.ZipFile(tagged) as archive:
                wheel = archive.read(f"{DIST_INFO}/WHEEL").decode()
            self.assertEqual([line for line in wheel.splitlines() if line.startswith("Tag:")],
                             ["Tag: cp315-cp315-macosx_15_0_arm64"])

    def test_retag_keeps_the_tag_in_the_wheel_headers_before_a_blank_line(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "demo-1.0-cp315-cp315-linux_x86_64.whl"
            _write_wheel(source, ["cp315-cp315-linux_x86_64"], blank_after_tags=True)
            tagged = retag(source, "musllinux_1_2_x86_64", root / "out")
            with zipfile.ZipFile(tagged) as archive:
                lines = archive.read(f"{DIST_INFO}/WHEEL").decode().splitlines()
            tag = "Tag: cp315-cp315-musllinux_1_2_x86_64"
            self.assertIn(tag, lines)
            self.assertLess(lines.index(tag), lines.index(""))

    def test_an_interrupted_retag_leaves_no_partial_wheel(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "demo-1.0-cp315-cp315-linux_x86_64.whl"
            _write_wheel(source, ["cp315-cp315-linux_x86_64"])
            with mock.patch.object(zipfile.ZipFile, "writestr", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                retag(source, "musllinux_1_2_x86_64", root / "out")
            self.assertEqual(list((root / "out").iterdir()), [])

    def test_a_pure_wheel_is_not_retagged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "demo-1.0-py3-none-any.whl"
            _write_wheel(source, ["py3-none-any"])
            with self.assertRaises(WheelLaneError):
                retag(source, "musllinux_1_2_x86_64", root / "out")


class PlatformTagTests(unittest.TestCase):
    def test_each_target_gets_the_tag_the_mirror_selects(self) -> None:
        self.assertEqual(platform_tag(TARGETS["x86_64-unknown-linux-musl"]), "musllinux_1_2_x86_64")
        self.assertEqual(platform_tag(TARGETS["aarch64-unknown-linux-musl"]), "musllinux_1_2_aarch64")
        self.assertEqual(platform_tag(TARGETS["aarch64-apple-darwin"]), "macosx_15_0_arm64")


ELF_HEADER = "ELF Header:\n  Class:                             ELF64\n  Machine:                           Advanced Micro Devices X86-64\n"


def _dynamic(*records: tuple[str, str]) -> str:
    return "".join(f" 0x0000000000000001 ({tag}) Shared library: [{value}]\n" for tag, value in records)


class ElfPolicyTests(unittest.TestCase):
    def problems(self, dynamic: str, *, comment: str = "", header: str = ELF_HEADER) -> list[str]:
        return elf_problems(
            "demo/_native.so", header=header, dynamic=dynamic, comment=comment,
            machine="x86_64", bundled_sonames={"libdemo.so.1"},
        )

    def test_musl_and_bundled_libraries_are_the_whole_runtime(self) -> None:
        dynamic = _dynamic(("NEEDED", "libc.musl-x86_64.so.1"), ("NEEDED", "libdemo.so.1"), ("RUNPATH", "$ORIGIN/../demo.libs"))
        self.assertEqual(self.problems(dynamic, comment="String dump:\n  [     0] clang version 23.1.5\n"), [])

    def test_gcc_runtime_libraries_and_glibc_are_rejected(self) -> None:
        for library in ("libgcc_s.so.1", "libstdc++.so.6", "libc.so.6", "libopenblas.so.0"):
            with self.subTest(library=library):
                self.assertTrue(self.problems(_dynamic(("NEEDED", "libc.musl-x86_64.so.1"), ("NEEDED", library))))

    def test_search_paths_outside_the_wheel_and_gcc_objects_are_rejected(self) -> None:
        self.assertTrue(self.problems(_dynamic(("RPATH", "/usr/local/lib"))))
        self.assertTrue(self.problems("", comment="String dump:\n  [     0] GCC: (Alpine 15.2.0) 15.2.0\n"))

    def test_another_architecture_is_rejected(self) -> None:
        arm = ELF_HEADER.replace("Advanced Micro Devices X86-64", "AArch64")
        self.assertTrue(self.problems("", header=arm))


def _load_commands(*commands: tuple[str, str]) -> str:
    text = []
    for command, value in commands:
        text.append(f"Load command 1\n          cmd {command}\n      cmdsize 56\n")
        if command == "LC_BUILD_VERSION":
            text.append(f" platform 1\n    minos {value}\n      sdk 27.2\n")
        else:
            text.append(f"         name {value} (offset 24)\n")
    return "".join(text)


class MachoPolicyTests(unittest.TestCase):
    def problems(self, load_commands: str, architectures: str = "arm64") -> list[str]:
        return macho_problems("demo/_native.so", load_commands=load_commands,
                              architectures=architectures, bundled={"libdemo.dylib"})

    def test_system_and_bundled_libraries_at_the_wheel_floor_are_accepted(self) -> None:
        commands = _load_commands(
            ("LC_BUILD_VERSION", MACOS_DEPLOYMENT_TARGET),
            ("LC_LOAD_DYLIB", "/usr/lib/libSystem.B.dylib"),
            ("LC_LOAD_DYLIB", "/System/Library/Frameworks/Accelerate.framework/Versions/A/Accelerate"),
            ("LC_LOAD_DYLIB", "@rpath/libdemo.dylib"),
        )
        self.assertEqual(self.problems(commands), [])

    def test_host_libraries_and_a_newer_deployment_target_are_rejected(self) -> None:
        self.assertTrue(self.problems(_load_commands(
            ("LC_BUILD_VERSION", MACOS_DEPLOYMENT_TARGET), ("LC_LOAD_DYLIB", "/opt/homebrew/lib/libomp.dylib"))))
        self.assertTrue(self.problems(_load_commands(("LC_BUILD_VERSION", "27.0"))))
        self.assertTrue(self.problems(_load_commands(("LC_LOAD_DYLIB", "/usr/lib/libSystem.B.dylib"))))

    def test_only_arm64_images_are_accepted(self) -> None:
        commands = _load_commands(("LC_BUILD_VERSION", MACOS_DEPLOYMENT_TARGET))
        self.assertTrue(self.problems(commands, architectures="x86_64 arm64"))


class LockTests(unittest.TestCase):
    def test_the_committed_lock_pins_every_recipe_tool_and_target(self) -> None:
        lock = load_lock()
        self.assertEqual(set(lock.packages), set(RECIPES))
        for triple in TARGETS:
            for tool in TOOLS:
                self.assertEqual(lock.tool(tool, TARGETS[triple]).target, triple)
        for package in lock.packages.values():
            self.assertTrue(package.check.is_file(), package.name)
            self.assertTrue(package.sdist.url.endswith(f"-{package.version}.tar.gz"), package.sdist.url)
            self.assertTrue(all(patch.is_file() for patch in package.patches), package.name)
        self.assertEqual(
            sorted(item.extra["cache_path"] for item in lock.packages["matplotlib"].cached_sources),
            ["freetype-2.14.3.tar.xz", "harfbuzz-14.1.0.tar.xz", "libraqm-0.10.5.tar.gz",
             "qhull-8.0.2.tgz", "sheenbidi-3.0.0.tar.gz"],
        )

    def rewritten(self, change) -> Path:
        document = json.loads(LOCK.read_text())
        change(document["inputs"])
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "wheels.lock.json"
        path.write_text(json.dumps(document))
        return path

    def test_a_target_without_a_tool_pin_is_rejected(self) -> None:
        path = self.rewritten(lambda inputs: inputs.remove(
            next(item for item in inputs if item["name"] == "uv-aarch64-apple-darwin")))
        with self.assertRaises(WheelLaneError):
            load_lock(path)

    def test_cached_sources_belong_to_a_source_cache_recipe_and_stay_inside_it(self) -> None:
        def cached_for(package: str, **changes: object):
            def add(inputs: list[dict]) -> None:
                cached = dict(next(item for item in inputs if item.get("cache_path") == "qhull-8.0.2.tgz"))
                inputs.append({**cached, "name": "cached-extra", "package": package, **changes})
            return add
        for change in (cached_for("pydantic-core", cache_path="extra.tgz"),
                       cached_for("matplotlib", cache_path="qhull-8.0.2.tgz"),
                       cached_for("matplotlib", cache_path="../qhull.tgz"),
                       cached_for("matplotlib", cache_path="/qhull.tgz"),
                       cached_for("matplotlib", cache_path="sub//qhull.tgz"),
                       cached_for("matplotlib", cache_path="extra.tgz", target="unsupported-target")):
            with self.assertRaises(WheelLaneError):
                load_lock(self.rewritten(change))

    def test_a_cached_source_for_one_target_reaches_only_that_target(self) -> None:
        def add(inputs: list[dict]) -> None:
            cached = dict(next(item for item in inputs if item.get("cache_path") == "qhull-8.0.2.tgz"))
            inputs.append({**cached, "name": "cached-x86", "cache_path": "x86/qhull-8.0.2.tgz",
                           "target": "x86_64-unknown-linux-musl"})
        package = load_lock(self.rewritten(add)).packages["matplotlib"]
        paths = {triple: {item.extra["cache_path"] for item in package.cached_sources_for(TARGETS[triple])}
                 for triple in TARGETS}
        self.assertIn("x86/qhull-8.0.2.tgz", paths["x86_64-unknown-linux-musl"])
        self.assertNotIn("x86/qhull-8.0.2.tgz", paths["aarch64-unknown-linux-musl"])
        self.assertIn("qhull-8.0.2.tgz", paths["aarch64-unknown-linux-musl"])

    def test_a_source_cache_recipe_without_cached_sources_is_rejected(self) -> None:
        def drop(inputs: list[dict]) -> None:
            inputs[:] = [item for item in inputs if "cache_path" not in item]
        with self.assertRaises(WheelLaneError):
            load_lock(self.rewritten(drop))

    def test_an_sdist_without_a_recipe_is_rejected(self) -> None:
        def add(inputs: list[dict]) -> None:
            sdist = dict(next(item for item in inputs if item.get("package") == "numpy"))
            inputs.append({**sdist, "name": "sdist-unknown", "package": "unknown"})
        with self.assertRaises(WheelLaneError):
            load_lock(self.rewritten(add))


class RegistriesTests(unittest.TestCase):
    def test_lane_builds_resolve_from_the_repository_registries(self) -> None:
        registries = load_registries()
        self.assertEqual(registries.python_index, "https://pypi.17166969.xyz/current/simple/")
        sources = tomllib.loads("\n".join(registries.cargo_config()))["source"]
        self.assertEqual(sources["crates-io"], {"replace-with": "stuff"})
        self.assertEqual(sources["stuff"], {"registry": "sparse+https://crates.17166969.xyz/current/crates-io/"})

    def test_a_cargo_config_that_keeps_crates_io_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            cargo = Path(temporary) / "config.toml"
            cargo.write_text('[source.crates-io]\nreplace-with = "missing"\n')
            with self.assertRaises(WheelLaneError):
                load_registries(cargo=cargo)


if __name__ == "__main__":
    unittest.main()


class SourceCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.files: dict[str, Path] = {}

    def cached(self, name: str, cache_path: str, payload: Path, **extra: object) -> Input:
        self.files[name] = payload
        sha256 = hashlib.sha256(payload.read_bytes()).hexdigest()
        return Input(name=name, version="1.0", sha256=sha256, urls=(f"https://example.invalid/{payload.name}",),
                     size=payload.stat().st_size, role="source", target=extra.pop("target", None),
                     extra={"package": "demo", "cache_path": cache_path, **extra})

    def archive(self, name: str, members: dict[str, bytes]) -> Path:
        path = self.root / name
        with tarfile.open(path, "w:gz") as archive:
            for member, data in members.items():
                info = tarfile.TarInfo(member)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return path

    def build(self, sources: list[Input], target: str) -> Path:
        package = LanePackage("demo", "1.0", sources[0], Recipe(source_cache="DEMO_CACHE"), tuple(sources))
        cache = mock.Mock()
        cache.require.side_effect = lambda item: self.files[item.name]
        with mock.patch.object(DRIVER, "cache", return_value=cache):
            return DRIVER.source_cache(package, TARGETS[target], self.root / "run" / "source-cache")

    def test_downloads_land_at_their_cache_path_and_archives_unpack_without_their_top_directory(self) -> None:
        plain = self.root / "ippicv.tgz"
        plain.write_bytes(b"prebuilt")
        tree = self.archive("dep-1.0.tar.gz", {"dep-1.0/CMakeLists.txt": b"project(dep)\n"})
        sources = [self.cached("plain", "ippicv/0123-ippicv.tgz", plain, target="x86_64-unknown-linux-musl"),
                   self.cached("tree", "dep", tree, unpack=True)]
        x86 = self.build(sources, "x86_64-unknown-linux-musl")
        self.assertEqual((x86 / "ippicv" / "0123-ippicv.tgz").read_bytes(), b"prebuilt")
        self.assertEqual((x86 / "dep" / "CMakeLists.txt").read_bytes(), b"project(dep)\n")
        aarch64 = self.build(sources, "aarch64-unknown-linux-musl")
        self.assertFalse((aarch64 / "ippicv").exists())
        self.assertTrue((aarch64 / "dep" / "CMakeLists.txt").is_file())

    def test_an_unpacked_archive_needs_one_top_level_directory(self) -> None:
        tree = self.archive("loose.tar.gz", {"a/CMakeLists.txt": b"", "b/CMakeLists.txt": b""})
        with self.assertRaises(WheelLaneError):
            self.build([self.cached("loose", "dep", tree, unpack=True)], "x86_64-unknown-linux-musl")


class LinuxBuildContainerTests(unittest.TestCase):
    def test_the_compile_container_keeps_temporary_files_in_its_writable_run_mount(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        run = Path(directory.name) / "run"
        target = TARGETS["aarch64-unknown-linux-musl"]
        with mock.patch.object(DRIVER, "fetch"), \
                mock.patch.object(DRIVER, "run_dir", return_value=run), \
                mock.patch.object(DRIVER, "out_dir", return_value=Path(directory.name) / "out"), \
                mock.patch.object(DRIVER, "linux_images", return_value=("toolchain", "runtime")), \
                mock.patch.object(DRIVER, "run_container") as container:
            DRIVER.build(mock.Mock(), target, [], 2)
        arguments = container.call_args.args[1]
        temporary = arguments[arguments.index("--env") + 1].removeprefix("TMPDIR=")
        self.assertTrue(temporary.startswith(f"{DRIVER.CONTAINER_RUN}/"), temporary)
        self.assertIn(f"type=bind,source={run},target={DRIVER.CONTAINER_RUN}", arguments)
        self.assertTrue((run / Path(temporary).relative_to(DRIVER.CONTAINER_RUN)).is_dir())


class RustFlagsTests(unittest.TestCase):
    def test_rust_wheels_build_for_the_fleet_cpu_floor(self) -> None:
        expected = {
            "x86_64-unknown-linux-musl": [
                "-C", "target-cpu=x86-64-v3", "-C", "target-feature=+adx,+aes,+pclmulqdq",
            ],
            "aarch64-unknown-linux-musl": [
                "-C", "target-cpu=generic", "-C", "target-feature=+aes,+sha2,+neon",
            ],
        }
        for triple, cpu in expected.items():
            with self.subTest(triple=triple):
                flags = DRIVER.rust_flags(TARGETS[triple], Path("/unwinder"))
                self.assertEqual(flags[:4], cpu)
        self.assertEqual(
            DRIVER.rust_flags(TARGETS["aarch64-apple-darwin"], None),
            ["-C", "target-cpu=apple-m1"],
        )

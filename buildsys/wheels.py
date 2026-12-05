"""Wheels built from upstream sdists for the product targets.

Upstream PyPI publishes no cp315 wheel for some releases on some of the
product targets. This lane builds those wheels from the pinned upstream sdist
with the released product interpreter and the product toolchain, holds every
binary to the target's runtime contract, and retags the wheel for the
platform the stuff PyPI mirror selects for that target. The lock, recipes,
tags and binary policies live here; `build/wheels.py` runs them.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import shlex
import tomllib
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from buildlib.locks import Input

from .elf import (
    compiler_comment_report,
    dynamic_tags,
    forbidden_runtime_libraries,
    machine_report,
)
from .inputs import InputError, locked_inputs
from .targets import TARGETS, Target

REPO = Path(__file__).resolve().parent.parent
LOCK = REPO / "wheels" / "wheels.lock.json"
CHECKS = REPO / "wheels" / "checks"
PATCHES = REPO / "wheels" / "patches"
BUILD_CONSTRAINTS = REPO / "wheels" / "build-constraints.txt"
PYPROJECT = REPO / "pyproject.toml"
CARGO_CONFIG = REPO / ".cargo" / "config.toml"

MACOS_DEPLOYMENT_TARGET = "15.0"
MUSLLINUX_POLICY = "musllinux_1_2"
TOOLS = ("cpython", "uv", "gluon", "cmake")
MACOS_RUST_COMPONENTS = ("cargo", "rustc", "rust-std")

_WHEEL_NAME = re.compile(
    r"^(?P<distribution>[^-]+)-(?P<version>[^-]+)(?:-(?P<build>\d[^-]*))?"
    r"-(?P<python>[^-]+)-(?P<abi>[^-]+)-(?P<platform>[^-]+)\.whl$"
)
_ELF_MAGIC = b"\x7fELF"
_MACHO_MAGICS = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")
_SYSTEM_DYLIB_PREFIXES = ("/usr/lib/", "/System/Library/")
_BUNDLED_DYLIB_PREFIXES = ("@rpath/", "@loader_path/")
_ORIGIN_PREFIXES = ("$ORIGIN", "${ORIGIN}")


class WheelLaneError(Exception):
    """A lock, recipe, build, or wheel does not satisfy the lane contract."""


@dataclass(frozen=True)
class Recipe:
    """How one distribution builds and what its native-target check needs."""

    linux_config_settings: tuple[str, ...] = ()
    macos_config_settings: tuple[str, ...] = ()
    meson: bool = False
    rust: bool = False
    cmake: bool = False
    environment: tuple[tuple[str, str], ...] = ()
    patches: tuple[str, ...] = ()
    source_cache: str | None = None
    check_requires: tuple[str, ...] = ()

    def config_settings(self, target: Target) -> tuple[str, ...]:
        return self.macos_config_settings if target.is_macos else self.linux_config_settings


OPENCV_UNDECLARED_HEADERS = (
    "iterator", "algorithm", "functional", "numeric", "memory", "limits", "utility", "cstdlib", "cstring", "cmath",
)

RECIPES: dict[str, Recipe] = {
    "numpy": Recipe(
        meson=True,
        linux_config_settings=("setup-args=-Dblas=none", "setup-args=-Dlapack=none"),
        macos_config_settings=("setup-args=-Dblas=accelerate", "setup-args=-Dlapack=accelerate"),
    ),
    "pydantic-core": Recipe(rust=True, check_requires=("pydantic==2.13.5",)),
    "llguidance": Recipe(rust=True),
    "cohere-melody": Recipe(rust=True, environment=(("PYO3_USE_ABI3_FORWARD_COMPATIBILITY", "1"),)),
    "sentencepiece": Recipe(
        cmake=True,
        patches=("sentencepiece-0.2.3-without-openmp.patch", "sentencepiece-0.2.3-pinned-dependencies.patch"),
        source_cache="SPM_FETCHCONTENT_SOURCES",
    ),
    "matplotlib": Recipe(meson=True, source_cache="MESON_PACKAGE_CACHE_DIR"),
    "opencv-python": Recipe(
        cmake=True,
        environment=(("CMAKE_ARGS", shlex.join((
            "-DWITH_KLEIDICV=OFF",
            "-DENABLE_PRECOMPILED_HEADERS=OFF",
            "-DCMAKE_SKIP_INSTALL_RPATH=ON",
            "-DCMAKE_CXX_FLAGS_INIT=" + " ".join(f"-include {header}" for header in OPENCV_UNDECLARED_HEADERS),
        ))),),
        patches=("opencv-python-5.1.0.95-numpy-for-cpython-3.15.patch",),
        source_cache="OPENCV_DOWNLOAD_PATH",
    ),
}


@dataclass(frozen=True)
class LanePackage:
    name: str
    version: str
    sdist: Input
    recipe: Recipe
    cached_sources: tuple[Input, ...] = ()

    @property
    def check(self) -> Path:
        return CHECKS / f"{self.name}.py"

    @property
    def patches(self) -> list[Path]:
        return [PATCHES / name for name in self.recipe.patches]

    def cached_sources_for(self, target: Target) -> list[Input]:
        return [item for item in self.cached_sources if item.target in (None, target.triple)]

    @property
    def requirement(self) -> str:
        return f"{self.name}=={self.version}"

    @property
    def wheel_prefix(self) -> str:
        return f"{self.name.replace('-', '_')}-{self.version}-"

    def built(self, directory: Path) -> Path:
        matches = sorted(directory.glob(f"{self.wheel_prefix}*.whl"))
        if len(matches) != 1:
            raise WheelLaneError(f"{self.requirement}: expected one built wheel in {directory}, found {matches}")
        return matches[0]


@dataclass(frozen=True)
class LaneLock:
    tools: dict[tuple[str, str], Input]
    macos_rust: tuple[Input, ...]
    packages: dict[str, LanePackage]

    def tool(self, name: str, target: Target) -> Input:
        return self.tools[(name, target.triple)]

    def select(self, names: list[str] | None) -> list[LanePackage]:
        if not names:
            return list(self.packages.values())
        unknown = sorted(set(names) - set(self.packages))
        if unknown:
            raise WheelLaneError(f"not in the wheel lock: {', '.join(unknown)}")
        return [self.packages[name] for name in names]


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _inside_source_cache(cache_path: object) -> bool:
    if not isinstance(cache_path, str) or not cache_path or cache_path.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in cache_path.split("/"))


def load_lock(path: Path = LOCK) -> LaneLock:
    try:
        inputs = locked_inputs(path)
    except InputError as error:
        raise WheelLaneError(str(error)) from error
    tools: dict[tuple[str, str], Input] = {}
    macos_rust: list[Input] = []
    packages: dict[str, LanePackage] = {}
    cached: dict[str, list[Input]] = {}
    for item in inputs:
        tool = item.extra.get("tool")
        package = item.extra.get("package")
        if (tool is None) == (package is None):
            raise WheelLaneError(f"{path}: {item.name} must name exactly one of tool or package")
        if tool == "rust":
            if item.target != "aarch64-apple-darwin":
                raise WheelLaneError(f"{path}: {item.name}: Linux Rust comes from the backend toolchain image")
            macos_rust.append(item)
        elif tool is not None:
            if tool not in TOOLS or item.target not in TARGETS:
                raise WheelLaneError(f"{path}: {item.name}: unknown tool or target")
            if (tool, item.target) in tools:
                raise WheelLaneError(f"{path}: {tool} is pinned twice for {item.target}")
            tools[(tool, item.target)] = item
        elif "cache_path" in item.extra:
            if not _inside_source_cache(item.extra["cache_path"]):
                raise WheelLaneError(f"{path}: {item.name}: cache_path must be a relative path inside the source cache")
            if item.role != "source" or item.target not in (None, *TARGETS):
                raise WheelLaneError(f"{path}: {item.name}: a cached source is a source for every target or one lane target")
            if not isinstance(item.extra.get("unpack", False), bool):
                raise WheelLaneError(f"{path}: {item.name}: unpack must be true or false")
            cached.setdefault(package, []).append(item)
        else:
            if package != canonical_name(package):
                raise WheelLaneError(f"{path}: {item.name}: {package!r} is not a canonical name")
            if item.role != "source" or item.target is not None:
                raise WheelLaneError(f"{path}: {item.name}: an sdist is a target-independent source")
            recipe = RECIPES.get(package)
            if recipe is None:
                raise WheelLaneError(f"{path}: {package} has no recipe")
            if package in packages:
                raise WheelLaneError(f"{path}: {package} is pinned twice")
            packages[package] = LanePackage(package, item.version, item, recipe)
    missing = [(tool, triple) for tool in TOOLS for triple in TARGETS if (tool, triple) not in tools]
    if missing:
        raise WheelLaneError(f"{path}: missing tool pins {missing}")
    components = sorted(item.extra.get("component", "") for item in macos_rust)
    if components != sorted(MACOS_RUST_COMPONENTS):
        raise WheelLaneError(f"{path}: macOS Rust needs exactly {MACOS_RUST_COMPONENTS}, found {components}")
    unpinned = sorted(set(RECIPES) - set(packages))
    if unpinned:
        raise WheelLaneError(f"{path}: recipes without an sdist pin: {unpinned}")
    for package, sources in cached.items():
        if package not in packages or packages[package].recipe.source_cache is None:
            raise WheelLaneError(f"{path}: cached sources for {package}, whose recipe has no source cache")
        for triple in TARGETS:
            paths = [item.extra["cache_path"] for item in sources if item.target in (None, triple)]
            if len(set(paths)) != len(paths):
                raise WheelLaneError(f"{path}: {package} caches one path twice for {triple}")
        packages[package] = replace(packages[package], cached_sources=tuple(sources))
    uncached = sorted(name for name, lane in packages.items() if lane.recipe.source_cache and not lane.cached_sources)
    if uncached:
        raise WheelLaneError(f"{path}: recipes with a source cache but no cached sources: {uncached}")
    unpatched = [str(patch) for package in packages.values() for patch in package.patches if not patch.is_file()]
    if unpatched:
        raise WheelLaneError(f"missing recipe patches: {unpatched}")
    absent = [package.name for package in packages.values() if not package.check.is_file()]
    if absent:
        raise WheelLaneError(f"no native-target check for {absent} in {CHECKS}")
    return LaneLock(tools, tuple(macos_rust), packages)


def platform_tag(target: Target) -> str:
    if target.is_macos:
        return f"macosx_{MACOS_DEPLOYMENT_TARGET.replace('.', '_')}_arm64"
    return f"{MUSLLINUX_POLICY}_{target.machine}"


@dataclass(frozen=True)
class Registries:
    """The stuff registries this repository resolves Python and Cargo dependencies from."""

    python_index: str
    cargo_sources: dict[str, dict[str, str]]

    def cargo_config(self) -> list[str]:
        lines: list[str] = []
        for name, settings in self.cargo_sources.items():
            lines.append(f"[source.{json.dumps(name)}]")
            lines.extend(f"{key} = {json.dumps(value)}" for key, value in settings.items())
        return lines


def load_registries(pyproject: Path = PYPROJECT, cargo: Path = CARGO_CONFIG) -> Registries:
    indexes = tomllib.loads(pyproject.read_text()).get("tool", {}).get("uv", {}).get("index", [])
    defaults = [index["url"] for index in indexes if index.get("default")]
    if len(defaults) != 1:
        raise WheelLaneError(f"{pyproject}: expected one default uv index, found {defaults}")
    sources = tomllib.loads(cargo.read_text()).get("source", {})
    replacement = sources.get("crates-io", {}).get("replace-with")
    if replacement not in sources:
        raise WheelLaneError(f"{cargo}: crates-io must be replaced by a source defined there")
    for name, settings in sources.items():
        if not all(isinstance(value, str) for value in settings.values()):
            raise WheelLaneError(f"{cargo}: source {name} must hold string settings only")
    return Registries(python_index=defaults[0], cargo_sources=sources)


@dataclass(frozen=True)
class WheelName:
    distribution: str
    version: str
    build: str | None
    python: str
    abi: str
    platform: str

    @classmethod
    def parse(cls, filename: str) -> WheelName:
        match = _WHEEL_NAME.fullmatch(filename)
        if match is None:
            raise WheelLaneError(f"not a wheel filename: {filename}")
        return cls(**match.groupdict())

    @property
    def filename(self) -> str:
        build = f"-{self.build}" if self.build else ""
        return f"{self.distribution}-{self.version}{build}-{self.python}-{self.abi}-{self.platform}.whl"


def _record_hash(data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    return f"sha256={digest.decode()}"


def _dist_info(names: list[str], name: WheelName) -> str:
    candidates = {
        PurePosixPath(member).parts[0]
        for member in names
        if PurePosixPath(member).parts[0].endswith(".dist-info")
    }
    expected = f"{name.distribution}-{name.version}.dist-info"
    if candidates != {expected}:
        raise WheelLaneError(f"{name.filename}: expected one {expected}, found {sorted(candidates)}")
    return expected


def retag(wheel: Path, platform: str, destination: Path) -> Path:
    """Copy `wheel` into `destination` with every platform tag replaced by `platform`."""
    name = WheelName.parse(wheel.name)
    if name.platform == "any":
        raise WheelLaneError(f"{wheel.name}: a pure wheel has no platform to retag")
    tagged = WheelName(name.distribution, name.version, name.build, name.python, name.abi, platform)
    with zipfile.ZipFile(wheel) as source:
        members = source.infolist()
        dist_info = _dist_info([member.filename for member in members], name)
        metadata = f"{dist_info}/WHEEL"
        record = f"{dist_info}/RECORD"
        lines = source.read(metadata).decode().splitlines()
        tags = [line.partition(":")[2].strip() for line in lines if line.startswith("Tag:")]
        if not tags:
            raise WheelLaneError(f"{wheel.name}: WHEEL declares no tags")
        rewritten: list[str] = []
        for tag in dict.fromkeys(tags):
            python, abi, _ = tag.split("-")
            rewritten.append(f"{python}-{abi}-{platform}")
        replacement = [f"Tag: {tag}" for tag in dict.fromkeys(rewritten)]
        body: list[str] = []
        inserted = False
        for line in lines:
            if line.startswith("Tag:"):
                if not inserted:
                    body.extend(replacement)
                    inserted = True
                continue
            body.append(line)
        wheel_text = ("\n".join(body) + "\n").encode()
        rows = list(csv.reader(io.StringIO(source.read(record).decode())))
        rows = [
            [metadata, _record_hash(wheel_text), str(len(wheel_text))] if row and row[0] == metadata else row
            for row in rows
        ]
        record_text = io.StringIO()
        csv.writer(record_text, lineterminator="\n").writerows(rows)
        destination.mkdir(parents=True, exist_ok=True)
        output = destination / tagged.filename
        staged = output.with_name(f".{output.name}.part")
        try:
            with zipfile.ZipFile(staged, "w") as target:
                for member in members:
                    if member.filename == metadata:
                        data = wheel_text
                    elif member.filename == record:
                        data = record_text.getvalue().encode()
                    else:
                        data = source.read(member)
                    target.writestr(member, data, compress_type=member.compress_type)
        except BaseException:
            staged.unlink(missing_ok=True)
            raise
    staged.replace(output)
    return output


def binary_members(root: Path) -> list[Path]:
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as handle:
            magic = handle.read(4)
        if magic == _ELF_MAGIC or magic in _MACHO_MAGICS:
            found.append(path)
    return found


def elf_problems(
    member: str,
    *,
    header: str,
    dynamic: str,
    comment: str,
    machine: str,
    bundled_sonames: set[str],
) -> list[str]:
    problems: list[str] = []
    if not machine_report(header, machine)["ok"]:
        problems.append(f"{member}: not an ELF64 {machine} object")
    tags = dynamic_tags(dynamic)
    allowed = {f"libc.musl-{machine}.so.1"} | bundled_sonames
    for needed in tags["needed"]:
        if needed not in allowed:
            problems.append(f"{member}: needs {needed}, which a musl runtime does not provide")
    for library in forbidden_runtime_libraries(tags["needed"]):
        problems.append(f"{member}: forbidden runtime library {library}")
    for path in tags["rpath"] + tags["runpath"]:
        if not all(entry.startswith(_ORIGIN_PREFIXES) for entry in path.split(":")):
            problems.append(f"{member}: search path {path} leaves the wheel")
    gcc = compiler_comment_report(comment)["gcc_objects"]
    if gcc:
        problems.append(f"{member}: GCC-compiled objects {gcc}")
    return problems


_LOAD_COMMAND = re.compile(r"^\s*cmd (LC_\w+)\s*$")
_NAME_FIELD = re.compile(r"^\s*name (\S+) \(offset \d+\)\s*$")
_MINOS_FIELD = re.compile(r"^\s*(?:minos|version) (\d+(?:\.\d+)*)\s*$")
_DYLIB_COMMANDS = frozenset({"LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB", "LC_LOAD_UPWARD_DYLIB"})
_MINOS_COMMANDS = frozenset({"LC_BUILD_VERSION", "LC_VERSION_MIN_MACOSX"})


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def macho_problems(member: str, *, load_commands: str, architectures: str, bundled: set[str]) -> list[str]:
    problems: list[str] = []
    if architectures.split() != ["arm64"]:
        problems.append(f"{member}: architectures {architectures.split()} are not exactly arm64")
    command = None
    minimums: list[str] = []
    for line in load_commands.splitlines():
        if (match := _LOAD_COMMAND.match(line)) is not None:
            command = match.group(1)
            continue
        if command in _DYLIB_COMMANDS and (match := _NAME_FIELD.match(line)) is not None:
            library = match.group(1)
            if library.startswith(_SYSTEM_DYLIB_PREFIXES):
                continue
            if library.startswith(_BUNDLED_DYLIB_PREFIXES) and PurePosixPath(library).name in bundled:
                continue
            problems.append(f"{member}: links {library}, which neither macOS nor the wheel provides")
        elif command in _MINOS_COMMANDS and (match := _MINOS_FIELD.match(line)) is not None:
            minimums.append(match.group(1))
            command = None
    if not minimums:
        problems.append(f"{member}: no macOS deployment target")
    for minimum in minimums:
        if _version_tuple(minimum) > _version_tuple(MACOS_DEPLOYMENT_TARGET):
            problems.append(f"{member}: requires macOS {minimum}, above the {MACOS_DEPLOYMENT_TARGET} wheel floor")
    return problems

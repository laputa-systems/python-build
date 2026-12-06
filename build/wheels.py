"""Build cp315 wheels from pinned upstream sdists and run them on their target.

    python3 build/wheels.py fetch --target TRIPLE [--package NAME ...]
    python3 build/wheels.py build --target TRIPLE [--package NAME ...] [--jobs N]
    python3 build/wheels.py check --target TRIPLE [--package NAME ...]

Linux targets build inside the backend's locked toolchain image (the product's
Alpine and LLVM toolchain plus its Rust nightly) on a native Docker daemon, and
are checked in the bare locked Alpine image, which provides musl and nothing
else. The macOS target builds and checks natively with the locked LLVM and the
Xcode SDK. Wheels land in dist/wheels/TRIPLE/.

Ctrl-C stops the running build or check, removes its container, and exits by
SIGINT; a second Ctrl-C forces exit. Fetched inputs stay cached, and a re-run
starts the interrupted package again.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from buildsys.inputs import Cache, InputError, safe_extract
from buildsys.patches import PatchError, apply_patch
from buildsys.targets import TARGETS, Target, native_target
from buildsys.wheels import (
    BUILD_CONSTRAINTS,
    MACOS_DEPLOYMENT_TARGET,
    LaneLock,
    LanePackage,
    Registries,
    WheelLaneError,
    binary_members,
    elf_problems,
    load_lock,
    load_registries,
    macho_problems,
    platform_tag,
    retag,
)

CONTAINER_REPO = "/lane/repo"
CONTAINER_RUN = "/lane/run"
CONTAINER_OUT = "/lane/out"
LINUX_TOOL_PATH = "/opt/rust/bin:/opt/llvm/bin:/usr/local/bin:/usr/bin:/bin"
MACOS_SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
CHECK_INDEX = "https://pypi.org/simple"


def run_dir(target: Target) -> Path:
    return REPO / ".work" / "wheels" / target.triple


def out_dir(target: Target) -> Path:
    return REPO / "dist" / "wheels" / target.triple


def cache() -> Cache:
    return Cache(REPO / ".cache")


def required_inputs(lock: LaneLock, target: Target, packages: list[LanePackage]):
    items = [lock.tool(name, target) for name in ("cpython", "uv", "gluon")]
    if any(package.recipe.cmake for package in packages):
        items.append(lock.tool("cmake", target))
    for package in packages:
        items.append(package.sdist)
        items.extend(package.cached_sources_for(target))
    if target.is_macos and any(package.recipe.rust for package in packages):
        items.extend(lock.macos_rust)
    return items


def fetch(lock: LaneLock, target: Target, packages: list[LanePackage]) -> None:
    for item in required_inputs(lock, target, packages):
        print(f"fetch   {item.name}", flush=True)
        cache().fetch(item)


def fresh(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def install_interpreter(lock: LaneLock, target: Target, destination: Path) -> Path:
    root = safe_extract(cache().require(lock.tool("cpython", target)), destination / "cpython")
    python = root / "python" / "bin" / "python3"
    if not python.is_file():
        raise WheelLaneError(f"the CPython archive has no {python.relative_to(root)}")
    return python


def relocate_pkgconfig(python: Path) -> None:
    for pc in (python.parent.parent / "lib" / "pkgconfig").glob("*.pc"):
        lines = pc.read_text().splitlines()
        lines = ["prefix=${pcfiledir}/../.." if line.startswith("prefix=") else line for line in lines]
        pc.write_text("\n".join(lines) + "\n")


def install_tools(lock: LaneLock, target: Target, destination: Path) -> Path:
    binaries = destination / "bin"
    binaries.mkdir(parents=True)
    uv_root = safe_extract(cache().require(lock.tool("uv", target)), destination / "uv")
    gluon_root = safe_extract(cache().require(lock.tool("gluon", target)), destination / "gluon")
    for source in (uv_root / f"uv-{target.triple}" / "uv", gluon_root / "ninja"):
        if not source.is_file():
            raise WheelLaneError(f"tool archive has no {source.name}: {source}")
        shutil.copy2(source, binaries / source.name)
    return binaries


def install_cmake(lock: LaneLock, target: Target, destination: Path) -> Path:
    root = safe_extract(cache().require(lock.tool("cmake", target)), destination / "cmake")
    binaries = root / "usr" / "bin"
    if not (binaries / "cmake").is_file():
        raise WheelLaneError(f"the CMake archive has no usr/bin/cmake: {root}")
    return binaries


def install_macos_rust(lock: LaneLock, destination: Path) -> Path:
    prefix = destination / "rust"
    for item in sorted(lock.macos_rust, key=lambda item: item.extra["component"] != "rustc"):
        unpacked = safe_extract(cache().require(item), destination / f"rust-{item.extra['component']}")
        installers = list(unpacked.glob("*/install.sh"))
        if len(installers) != 1:
            raise WheelLaneError(f"{item.name}: expected one installer, found {installers}")
        subprocess.run(
            ["sh", str(installers[0]), f"--prefix={prefix}", "--disable-ldconfig"],
            check=True, stdout=subprocess.DEVNULL,
        )
    return prefix / "bin"


def rust_flags(target: Target, unwinder: Path | None) -> list[str]:
    if target.is_macos:
        return ["-C", f"target-cpu={target.cpu_baseline_cflag.removeprefix('-mcpu=')}"]
    if unwinder is None:
        raise WheelLaneError(f"{target.triple} Rust wheels link the locked LLVM's static libunwind")
    cpu = (
        ["-C", "target-cpu=x86-64-v3", "-C", "target-feature=+adx,+aes,+pclmulqdq"]
        if target.machine == "x86_64"
        else ["-C", "target-cpu=generic", "-C", "target-feature=+aes,+sha2,+neon"]
    )
    return [
        *cpu,
        "-C", "target-feature=-crt-static",
        "-L", f"native={unwinder}",
        "-C", "link-arg=-fuse-ld=lld",
        "-C", "link-arg=-Wl,-z,noexecstack",
        "-C", "link-arg=-Wl,-z,relro",
        "-C", "link-arg=-Wl,-z,now",
    ]


def cargo_config(target: Target, scratch: Path, linker: str, registries: Registries) -> Path:
    home = fresh(scratch / "cargo-home")
    unwinder = None
    if not target.is_macos:
        unwinder = fresh(scratch / "unwinder")
        shutil.copy2(Path("/opt/llvm/lib/libunwind.a"), unwinder / "libunwind.a")
    flags = ", ".join(f'"{flag}"' for flag in rust_flags(target, unwinder))
    config = [
        f'[target.{target.triple}]', f'linker = "{linker}"', f"rustflags = [{flags}]",
        *registries.cargo_config(),
    ]
    if not target.is_macos:
        config = [
            "[unstable]",
            'build-std = ["std", "panic_unwind"]',
            'build-std-features = ["panic-unwind", "backtrace", "llvm-libunwind"]',
            *config,
        ]
    (home / "config.toml").write_text("\n".join(config) + "\n")
    return home


def build_environment(
    lock: LaneLock,
    registries: Registries,
    target: Target,
    scratch: Path,
    tools: Path,
    jobs: int,
    package: LanePackage,
) -> dict[str, str]:
    environment = {
        "HOME": str(fresh(scratch / "home")),
        "TMPDIR": str(fresh(scratch / "tmp")),
        "LANG": "C.UTF-8",
        "UV_CACHE_DIR": str(scratch / "uv-cache"),
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_NO_PROGRESS": "1",
        "CFLAGS": target.cpu_baseline_cflag,
        "CXXFLAGS": target.cpu_baseline_cflag,
        "MAKEFLAGS": f"-j{jobs}",
        "CMAKE_BUILD_PARALLEL_LEVEL": str(jobs),
        "CARGO_BUILD_JOBS": str(jobs),
    }
    if target.is_macos:
        from buildsys.bootstrap import load_macos_toolchain, problems

        locked = load_macos_toolchain(REPO / "bootstrap.lock.json")
        found = problems(locked)
        if found:
            raise WheelLaneError("macOS toolchain: " + "; ".join(found))
        llvm = locked.llvm_prefix / "bin"
        path = [str(tools), str(llvm), MACOS_SYSTEM_PATH]
        environment.update({
            "CC": str(llvm / "clang"),
            "CXX": str(llvm / "clang++"),
            "AR": str(llvm / "llvm-ar"),
            "RANLIB": str(llvm / "llvm-ranlib"),
            "SDKROOT": str(locked.sdkroot),
            "MACOSX_DEPLOYMENT_TARGET": MACOS_DEPLOYMENT_TARGET,
        })
        linker = str(llvm / "clang")
    else:
        path = [str(tools), LINUX_TOOL_PATH]
        environment.update({
            "CC": "clang",
            "CXX": "clang++",
            "AR": "llvm-ar",
            "RANLIB": "llvm-ranlib",
            "LDFLAGS": "-Wl,--exclude-libs,ALL",
        })
        linker = "clang"
    recipe = package.recipe
    if recipe.rust:
        environment["CARGO_HOME"] = str(cargo_config(target, scratch, linker, registries))
        environment["CARGO_BUILD_TARGET"] = target.triple
        if target.is_macos:
            path.insert(1, str(install_macos_rust(lock, scratch / "rust-toolchain")))
    if recipe.cmake:
        path.insert(1, str(install_cmake(lock, target, scratch / "cmake-toolchain")))
        environment["CMAKE_GENERATOR"] = "Ninja"
    if recipe.source_cache:
        environment[recipe.source_cache] = str(source_cache(package, target, scratch / "source-cache"))
    environment.update(recipe.environment)
    environment["PATH"] = os.pathsep.join(path)
    return environment


def source_cache(package: LanePackage, target: Target, destination: Path) -> Path:
    fresh(destination)
    unpacked = fresh(destination.with_name(f"{destination.name}-unpacked"))
    for item in package.cached_sources_for(target):
        path = destination / item.extra["cache_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not item.extra.get("unpack", False):
            shutil.copyfile(cache().require(item), path)
            continue
        roots = list(safe_extract(cache().require(item), unpacked / item.name).iterdir())
        if len(roots) != 1 or not roots[0].is_dir():
            raise WheelLaneError(f"{item.name}: the archive must hold one top-level directory, found {roots}")
        roots[0].rename(path)
    return destination


def prepare_source(package: LanePackage, scratch: Path) -> Path:
    sdist = scratch / "sdist" / Path(package.sdist.url).name
    sdist.parent.mkdir()
    shutil.copyfile(cache().require(package.sdist), sdist)
    if not package.patches:
        return sdist
    extracted = safe_extract(sdist, scratch / "source")
    roots = list(extracted.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise WheelLaneError(f"{package.requirement}: the sdist must hold one top-level directory, found {roots}")
    for patch in package.patches:
        try:
            apply_patch(roots[0], patch)
        except PatchError as error:
            raise WheelLaneError(f"{package.requirement}: {error}") from error
    return roots[0]


def compile_package(target: Target, package: LanePackage, run: Path, out: Path, jobs: int) -> Path:
    lock = load_lock()
    registries = load_registries()
    scratch = fresh(run / "scratch" / package.name)
    logs = run / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    python = install_interpreter(lock, target, scratch)
    relocate_pkgconfig(python)
    tools = install_tools(lock, target, scratch / "tools")
    source = prepare_source(package, scratch)
    raw = fresh(scratch / "raw")
    settings = list(package.recipe.config_settings(target))
    if package.recipe.meson:
        settings.append(f"compile-args=-j{jobs}")
    if package.recipe.meson and package.recipe.source_cache:
        settings.append("setup-args=--wrap-mode=nodownload")
    command = [
        str(tools / "uv"), "build", "--wheel", "--no-config",
        "--python", str(python),
        "--default-index", registries.python_index,
        "--build-constraints", str(BUILD_CONSTRAINTS), "--require-hashes",
        "--out-dir", str(raw),
        *(argument for setting in settings for argument in ("--config-setting", setting)),
        str(source),
    ]
    environment = build_environment(lock, registries, target, scratch, tools, jobs, package)
    log = logs / f"{package.name}.log"
    print(f"build   {package.requirement} for {target.triple} (log {log})", flush=True)
    with log.open("w") as handle:
        result = subprocess.run(command, env=environment, stdout=handle, stderr=subprocess.STDOUT, check=False)
    if result.returncode != 0:
        tail = log.read_text(errors="replace").splitlines()[-40:]
        raise WheelLaneError(f"{package.requirement} failed to build:\n" + "\n".join(tail))
    built = list(raw.glob("*.whl"))
    if len(built) != 1:
        raise WheelLaneError(f"{package.requirement}: expected one wheel, found {built}")
    inspect(target, built[0], scratch / "inspect")
    for stale in out.glob(f"{package.wheel_prefix}*.whl"):
        stale.unlink()
    wheel = retag(built[0], platform_tag(target), out)
    print(f"wheel   {wheel.name} sha256={sha256(wheel)}", flush=True)
    return wheel


def tool_output(command: list[str]) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def inspect(target: Target, wheel: Path, destination: Path) -> None:
    import zipfile

    root = fresh(destination)
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(root)
    members = binary_members(root)
    names = {member.name for member in members}
    problems: list[str] = []
    for member in members:
        label = member.relative_to(root).as_posix()
        if target.is_macos:
            problems.extend(macho_problems(
                label,
                load_commands=tool_output(["xcrun", "otool", "-l", str(member)]),
                architectures=tool_output(["xcrun", "lipo", "-archs", str(member)]),
                bundled=names,
            ))
        else:
            problems.extend(elf_problems(
                label,
                header=tool_output(["llvm-readelf", "-h", str(member)]),
                dynamic=tool_output(["llvm-readelf", "-d", str(member)]),
                comment=tool_output(["llvm-readelf", "-p", ".comment", str(member)]),
                machine=target.machine,
                bundled_sonames=names,
            ))
    if not members:
        problems.append(f"{wheel.name} carries no native binary; a pure wheel needs no target build")
    if problems:
        raise WheelLaneError(f"{wheel.name} breaks the {target.triple} runtime contract:\n" + "\n".join(problems))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def docker_linux(target: Target) -> ModuleType:
    spec = importlib.util.spec_from_file_location("docker_linux", REPO / "backend" / "docker-linux.py")
    if spec is None or spec.loader is None:
        raise WheelLaneError("cannot load backend/docker-linux.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.configure(target.triple)
    return module


def linux_images(target: Target, run: Path) -> tuple[str, str]:
    """The locked toolchain image that builds and the bare Alpine image that checks."""
    module = docker_linux(target)
    try:
        module.docker_daemon()
        bootstrap, experimental, digest = module.load_locks()
        module.acquire_experimental_inputs(experimental)
        (run / "logs").mkdir(parents=True, exist_ok=True)
        image = module.prepare_toolchain_image(run, bootstrap, experimental, digest)[0]
        runtime = module.runtime_base_image(bootstrap)
    except module.DockerBuildError as error:
        raise WheelLaneError(str(error)) from error
    subprocess.run(["docker", "pull", "--platform", target.docker_platform, runtime], check=True,
                   stdout=subprocess.DEVNULL)
    return image, runtime


def mount(source: Path, target: str, *, readonly: bool) -> list[str]:
    if "," in str(source):
        raise WheelLaneError(f"bind mount paths cannot contain commas: {source}")
    suffix = ",readonly" if readonly else ""
    return ["--mount", f"type=bind,source={source},target={target}{suffix}"]


def build(lock: LaneLock, target: Target, packages: list[LanePackage], jobs: int) -> None:
    fetch(lock, target, packages)
    run = run_dir(target)
    out = out_dir(target)
    out.mkdir(parents=True, exist_ok=True)
    if target.is_macos:
        require_native(target)
        for package in packages:
            compile_package(target, package, run, out, jobs)
        return
    image, _ = linux_images(target, run)
    (run / "tmp").mkdir(parents=True, exist_ok=True)
    run_container(target, [
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--env", f"TMPDIR={CONTAINER_RUN}/tmp",
        *mount(REPO, CONTAINER_REPO, readonly=True),
        *mount(run, CONTAINER_RUN, readonly=False),
        *mount(out, CONTAINER_OUT, readonly=False),
        "--workdir", CONTAINER_RUN,
        image,
        "python3", f"{CONTAINER_REPO}/build/wheels.py", "compile",
        "--target", target.triple, "--jobs", str(jobs),
        *(argument for package in packages for argument in ("--package", package.name)),
    ])


def run_container(target: Target, arguments: list[str]) -> None:
    name = f"wheel-lane-{target.triple}-{os.getpid()}"
    command = ["docker", "run", "--rm", "--name", name, "--platform", target.docker_platform, *arguments]
    try:
        subprocess.run(command, check=True)
    except KeyboardInterrupt:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True, check=False)
        raise


def require_native(target: Target) -> None:
    if native_target().triple != target.triple:
        raise WheelLaneError(f"{target.triple} builds and runs natively; this host is {native_target().triple}")


def check_script(packages: list[tuple[LanePackage, str]], python: str, uv: str, wheels: str, repo: str, scratch: str) -> str:
    lines = [
        "set -eu",
        f"export UV_CACHE_DIR={shlex.quote(scratch)}/uv-cache UV_PYTHON_DOWNLOADS=never UV_NO_PROGRESS=1",
    ]
    for package, wheel in packages:
        venv = f"{scratch}/venv-{package.name}"
        install = [
            uv, "pip", "install", "--quiet", "--no-config", "--only-binary", ":all:",
            "--default-index", CHECK_INDEX,
            "--python", f"{venv}/bin/python", f"{wheels}/{wheel}", *package.recipe.check_requires,
        ]
        lines.extend([
            shlex.join([uv, "venv", "--quiet", "--no-config", "--python", python, venv]),
            shlex.join(install),
            shlex.join([f"{venv}/bin/python", "-I", f"{repo}/wheels/checks/{package.name}.py"]),
        ])
    return "\n".join(lines) + "\n"


def check(lock: LaneLock, target: Target, packages: list[LanePackage]) -> None:
    fetch(lock, target, packages)
    run = run_dir(target)
    wheels = out_dir(target)
    built = [(package, package.built(wheels)) for package in packages]
    names = [(package, wheel.name) for package, wheel in built]
    tools = fresh(run / "check-tools")
    python = install_interpreter(lock, target, tools)
    binaries = install_tools(lock, target, tools / "tools")
    if target.is_macos:
        require_native(target)
        with tempfile.TemporaryDirectory(prefix="check-", dir=run) as scratch:
            script = check_script(names, str(python), str(binaries / "uv"), str(wheels), str(REPO), scratch)
            subprocess.run(["sh", "-c", script], check=True, env={"PATH": MACOS_SYSTEM_PATH, "HOME": scratch})
    else:
        _, runtime = linux_images(target, run)
        inside = "/lane/tools"
        script = check_script(
            names,
            f"{inside}/{python.relative_to(tools).as_posix()}",
            f"{inside}/{binaries.relative_to(tools).as_posix()}/uv",
            "/lane/wheels", CONTAINER_REPO, "/tmp/check",
        )
        run_container(target, [
            "--user", f"{os.getuid()}:{os.getgid()}", "--env", "HOME=/tmp",
            *mount(REPO, CONTAINER_REPO, readonly=True),
            *mount(wheels, "/lane/wheels", readonly=True),
            *mount(tools, inside, readonly=True),
            runtime, "sh", "-c", script,
        ])
    for _, wheel in built:
        print(f"checked {wheel.name} sha256={sha256(wheel)}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("fetch", "build", "check", "compile"))
    parser.add_argument("--target", required=True, choices=sorted(TARGETS))
    parser.add_argument("--package", action="append", dest="packages")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    arguments = parser.parse_args(argv)
    target = TARGETS[arguments.target]
    try:
        lock = load_lock()
        packages = lock.select(arguments.packages)
        if arguments.command == "fetch":
            fetch(lock, target, packages)
        elif arguments.command == "build":
            build(lock, target, packages, arguments.jobs)
        elif arguments.command == "check":
            check(lock, target, packages)
        else:
            for package in packages:
                compile_package(target, package, Path(CONTAINER_RUN), Path(CONTAINER_OUT), arguments.jobs)
    except (WheelLaneError, InputError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted: fetched inputs stay cached; a re-run starts the interrupted package again", file=sys.stderr)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

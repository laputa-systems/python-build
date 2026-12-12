# Wheel lane

The stuff PyPI mirror serves the fleet's Python packages for the three product
targets. Upstream PyPI publishes no cp315 wheel for some locked releases on
some targets, usually musl, and the mirror does not build source archives
itself. This lane builds those wheels from the pinned upstream sdist with the
released product interpreter and the product toolchain, checks every binary
against the target's runtime contract, and runs each wheel on its native
target. The mirror then publishes them with `stuff publish pypi
--built-wheel`. The owner chose this lane over `--allow-sdist` on 2026-12-04
(stuff STUF-153).

The lane does not change the product: it consumes a released interpreter
archive and builds nothing into it.

## Inputs

`wheels/wheels.lock.json` is a sources lock. Each tool input names its `tool`
and `target`, and each sdist names its `package`:

| Tool | Source | Use |
| --- | --- | --- |
| `cpython` | this repository's release archive for the target | builds the wheel, then runs it in the check |
| `uv` | Astral's release binary | PEP 517 frontend and installer; the product ships no pip or venv |
| `gluon` | laputa-systems/gluon release | the owned Ninja executor for Meson and CMake builds |
| `cmake` | laputa-systems/cmake-build release | CMake for packages whose build runs it, with gluon as its Ninja generator |
| `rust` | Rust nightly 2026-09-15, macOS only | Rust extensions on macOS; Linux uses the backend image's identical nightly |

Builds resolve from the stuff registries this repository uses: Python build
requirements from the default index in `pyproject.toml` and crates from the
source replacement in `.cargo/config.toml`, which the lane writes into its own
Cargo home on every target. A build therefore needs its requirements and, for
a Rust package, every crate in the sdist's `Cargo.lock` on stuff first:

```sh
stuff publish pypi cython==3.3.2 maturin==1.16.0 meson==1.12.1 meson-python==0.22.1 pyproject-metadata==0.12.1
stuff publish cargo --lockfile pydantic_core-2.46.5/Cargo.lock
```

`wheels/build-constraints.txt` pins every build requirement with hashes, and
the build passes `--require-hashes`, so a backend that asks for an unpinned
distribution fails. Regenerate it after editing `wheels/build-constraints.in`:

```sh
uv pip compile --no-config --default-index https://pypi.17166969.xyz/current/simple/ \
  wheels/build-constraints.in --universal --python-version 3.15 \
  --generate-hashes --no-header -o wheels/build-constraints.txt
```

`buildsys/wheels.py` holds one `Recipe` per package: config settings per
target family, whether it compiles Rust or runs CMake, extra build environment
variables, sdist patches, and the extra requirements its check installs. numpy
builds without BLAS on Linux (its bundled LAPACK) and against Accelerate on
macOS, so no BLAS library enters the lane.

A package whose build downloads files while it configures names, in its
recipe's `source_cache`, the environment variable its build reads a download
cache from. The lock pins each download as an input with the package's
`package` and its path inside that cache in `cache_path`, for every target or
for one `target`; `"unpack": true` unpacks an archive's single top-level
directory to that path instead of copying the file. The lane fills a fresh
directory with the target's downloads and points the variable at it. A Meson
recipe also gets
`--wrap-mode=nodownload`, so Meson checks each archive against the wrap's
`source_hash` and fails instead of fetching a subproject the lock lacks.
matplotlib's `MESON_PACKAGE_CACHE_DIR` holds its five subprojects: freetype,
harfbuzz, libraqm, qhull and sheenbidi.

A recipe's `patches` name files in `wheels/patches/`, each with a `.md` record
of its purpose and scope. The lane extracts the sdist, applies them with
`patch --fuzz=0`, and builds the patched tree.

Package notes:

- cohere-melody 0.15.3 uses pyo3 0.27.2, which predates CPython 3.15. Its
  recipe sets `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1`, so pyo3 builds the
  extension against the stable ABI of its newest supported version, which
  3.15 runs.
- sentencepiece 0.2.3 links GCC's `libgomp` on Linux, and the owned LLVM
  ships no `libomp`. Its patch builds the library and the extension without
  OpenMP, which upstream's CMake supports: unigram training builds its suffix
  array on one thread, and encoding and decoding are unchanged. Its CMake
  build clones abseil-cpp, protobuf and flatbuffers by Git tag; a second
  patch builds them from the lock's unpacked release archives in
  `SPM_FETCHCONTENT_SOURCES` with FetchContent disconnected.

## Build environment

Linux wheels build inside the backend's locked toolchain image
(`backend/Dockerfile.linux`): the product's Alpine userspace and
llvm-prebuilt-musl clang with lld, static libc++, compiler-rt and no GCC, plus
the Rust nightly with `rust-src`. Rust extensions rebuild `std` with
`llvm-libunwind` and the dynamic CRT, as the product's own Rust extensions do,
so no wheel needs `libgcc_s`. The link hides static runtime symbols with
`--exclude-libs,ALL`. The macOS wheel builds natively with the locked official
LLVM and the Xcode SDK.

Each target compiles at its product CPU baseline. macOS wheels set
`MACOSX_DEPLOYMENT_TARGET=15.0`, because the mirror selects macOS arm64 wheels
tagged at most `macosx_15_0`; the binaries run on the product's macOS 27.

The released archive's pkg-config files still carry the builder's absolute
prefix, so Meson cannot find `Python.h` through them. The lane rewrites their
`prefix` to `${pcfiledir}/../..` in its extracted copy; the roadmap tracks the
packaging fix that removes this step.

## Binary contract

Before a wheel is tagged, every ELF or Mach-O image in it must pass:

- Linux: an ELF64 image for the target machine whose `DT_NEEDED` entries are
  `libc.musl-<arch>.so.1` or a library shipped in the wheel, with `$ORIGIN`
  search paths only and no GCC-compiled object.
- macOS: an arm64-only image that links only `/usr/lib`, `/System/Library`,
  or a library shipped in the wheel, with a deployment target of at most 15.0.

The wheel is then retagged `musllinux_1_2_<arch>` or `macosx_15_0_arm64` and
written to `dist/wheels/<target>/`.

## Commands

```sh
python3 build/wheels.py fetch --target x86_64-unknown-linux-musl
python3 build/wheels.py build --target x86_64-unknown-linux-musl --jobs 24
python3 build/wheels.py check --target x86_64-unknown-linux-musl
python3 build/wheels.py build --target aarch64-apple-darwin --package numpy --jobs 6
```

`--package` selects packages; without it every locked package builds.
Linux targets need a native Docker daemon and the backend toolchain image's
inputs in the Git common root (`python3 build.py fetch --target <triple>`
there). Build x86-64 on an x86-64 Linux host and aarch64 natively; never under
emulation.

`check` installs each wheel and its check requirements into a fresh uv
environment of the released interpreter and runs `wheels/checks/<package>.py`
with `-I`. Linux checks run in the bare fleet Alpine root locked as
`linux_toolchain.runtime_image`, which carries musl and neither OpenSSL nor a GCC
runtime, so a wheel that needs anything else fails there.
Check requirements come from upstream PyPI: a requirement such as pydantic
cannot reach stuff before the wheel it depends on is published.

## Publish

Copy the checked wheels of all three targets to the publishing host and
publish them with the release they belong to:

```sh
stuff publish pypi numpy==2.3.5 \
  --built-wheel numpy-2.3.5-cp315-cp315-musllinux_1_2_x86_64.whl \
  --built-wheel numpy-2.3.5-cp315-cp315-musllinux_1_2_aarch64.whl \
  --built-wheel numpy-2.3.5-cp315-cp315-macosx_15_0_arm64.whl
```

The publisher validates them again: statically for every target and by
installing and importing on its own. Pass `--built-wheel` only for the targets
upstream PyPI does not serve; llguidance, for example, publishes lane wheels
for the two musl targets and keeps upstream's macOS wheel.

## Add a package

1. Pin the sdist in `wheels/wheels.lock.json` (`package`, `version`, `url`,
   `sha256`, `size`, `license`, role `source`).
2. Add its `Recipe` to `RECIPES` and a check at
   `wheels/checks/<package>.py` that exercises its native code.
3. Add new build backends to `wheels/build-constraints.in`, publish them to
   stuff, and regenerate the constraints. For a Rust package, publish its
   sdist's `Cargo.lock` with `stuff publish cargo --lockfile`.
4. Build and check it on all three targets, then publish.

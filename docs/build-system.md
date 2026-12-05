# Build system

`build.py` drives one target at a time from locked inputs:

```text
python3 build.py doctor
python3 build.py fetch --target <triple>
python3 build.py build --target <triple> [--pgo-jobs N]
python3 build.py qualify --target <triple> [--pgo-jobs N]
python3 build.py controller-test
python3 build.py verify --target <triple>
python3 build.py compare-reference --target <triple>
python3 build.py reproduce --target aarch64-apple-darwin [--pgo-jobs N]
python3 build/uvmirror.py --build <YYYYMMDD> --repo <owner/repo>
```

`build` is the development build. `qualify` uses `sandbox-exec` on the native
macOS host and the locked, network-disabled BuildKit path for Linux. Linux
targets build and run in native-architecture containers; emulated timing is
never performance evidence. `compare-reference` and `reproduce` are optional
and cannot change an accepted package.

## Inputs

`sources.lock.json` pins build, trust, and comparison inputs with URL, version,
SHA-256, size, role, license, and purpose. The SHA-256 is checked against the
downloaded bytes before an input is used. Reference-only entries are never
build inputs. All three lock files (`sources.lock.json`, `bootstrap.lock.json`,
and `release-budgets.json`) carry `"schema_version": 1`, and the readers reject
any other value. `bootstrap.lock.json` pins the macOS compiler archive and
attestation, host requirements, the Linux image, the Linux LLVM archive, and
the complete APK closure.
`buildsys/inputs.py` verifies cached bytes and safe extraction; invalid
objects are replaced only after the downloaded bytes pass verification. Lock
parsing, pinned downloads, release manifests and `SHA256SUMS`, Mach-O
inspection, and the released target triples come from `laputa-buildlib`; this
repository adds its roles, mirror, load-command edits, and target fields on top.

`laputa-buildlib` is pinned as a `sources.lock.json` input, a `pyproject.toml`
dependency, and in `uv.lock`; `tests/test_wheel.py` checks that the three agree.
`buildsys/wheel.py` runs when `buildsys` is imported: unless `buildlib` is
already installed it puts the verified wheel from the input cache on `sys.path`
(a pure wheel is a zip archive), downloading it first if the cache lacks it. So
plain `python3`, the sealed and offline Linux builds (the cache is copied into
the image), and `uv run` all import it the same way, and the Linux toolchain
image receives the wheel through `.cache/bootstrap/buildlib/`, published by
`build.py fetch`, for its CPU-baseline probe.

Every pinned object is also stored as an asset named by its SHA-256 in the
`bootstrap-inputs` release of this repository. Fetches try that mirror first
and the recorded upstream URL second. A source that fails or serves bytes
that do not match the lock is skipped and the next is tried; the fetch fails,
listing every source's failure, unless one serves the pinned bytes. Alpine
drops superseded APKs, so the mirror is what keeps an existing pin
buildable. The mirror is an input store, not a product release: it lives under
the `bootstrap-inputs` tag, never a `release-` tag.

```text
python3 build/relock_linux.py     # re-resolve both APK closures (Alpine stable 3.24)
python3 build/mirror_inputs.py    # upload every pin the mirror lacks
python3 build/mirror_inputs.py --check
```

`build/relock_linux.py` exports each locked base image without running it
and installs each layer's direct packages into that root with x86_64 `apk`
and scripts disabled. Both architectures therefore resolve on one host. The
recorded closure is the change in the installed database, which is what the
image builds assert. Run `mirror_inputs.py` before committing a new lock.

## Owned Rust Expat

The shipped product's `pyexpat` links the fleet's owned Rust Expat producer,
not C Expat. Its source is the `expat-parity` entry in `sources.lock.json`:
the GitHub archive of `laputa-systems/expat-parity` at the pinned commit,
verified by SHA-256 and size and mirrored in `bootstrap-inputs` like every
other pin. `buildsys.deporder.product_dependency_order` substitutes it for
`expat`. The pin must include expat-parity D-071, which lets a parser have
several external entity parsers created outside a handler; CPython's
`test_pyexpat` creates two. The C `expat` pin remains an input of the
OpenSSL reference build only, which still uses `dependency_order`.

`backend/build-no-openssl.py --phase fetch` extracts the verified archive and
fetches its locked crates into the run's `cargo-home`. The producer's
lockfile resolves through the stuff crates mirror like the RTLS and hashing
lockfiles. The base phase extracts the archive again and builds
`cargo build --release --offline --locked -p expat-capi --target <triple>`
with the pinned Rust toolchain and the product's Rust CPU floor. On Linux it
rebuilds `std` with `llvm-libunwind`, as the Rust extensions do. The base
phase then installs `libexpat.a`, `expat.h` and `expat_external.h` into
the private prefix, with an `expat_config.h` that `pyexpat.c` includes. That
header records the producer's libexpat configuration, which matches CPython's
bundled one: `XML_NS`, `XML_DTD`, `XML_GE=1` and `XML_CONTEXT_BYTES=1024`.
`buildsys.cpython.owned_expat_environment` passes the archive to configure by
path (`LIBEXPAT_LDFLAGS`). On Linux it also passes the locked LLVM's
static `libunwind.a`, installed beside it as
`lib/expat-parity/libunwind.a`. Naming the archive means configure cannot
fall back to a platform `libexpat`, such as the macOS SDK's.

After installing CPython, the base phase rejects a prefix in which any image
loads a shared Expat, contains C Expat's internal `Xml*` symbols, or defines
`XML_ParserCreate` anywhere but `pyexpat`, or in which `pyexpat` lacks the
producer's `expat_capi` symbols. It also requires `pyexpat.EXPAT_VERSION`
to be `expat_2.10.0`, the libexpat release the producer implements.

## Build records

The common build record binds source and patch identities, target and CPU
baseline, dependency inputs, compiler policy and effective flags, bootstrap
identity, commands, build mode, and isolation evidence. Locked identity and
observed host paths are separate. A sealed build must identify the enforced
network boundary. macOS `sandbox-exec` containment is weaker than a Linux
container and must be reported as such.

Recipes compose baseline, optimization, PIC, hardening, frame-pointer, and
ThinLTO policy in one place. Use the selected toolchain's actual tools and run
the LTO compile/archive/link/run fixture before expensive builds. Never
silently drop a required compiler flag or accept staged output from a
different source, patch set, target, or recipe.

PGO is deferred on every target and out of scope until the owner reopens it;
`Target.pgo` and `--pgo-jobs` keep the machinery. JIT, BOLT, the free-threaded
ABI, and the tail-call interpreter are disabled.

## Outputs

Packaging publishes one immutable generation under
`dist/<target>/generations/`, selected by an atomic `dist/<target>/ACTIVE`
file. Readers use `buildsys.generations.active_generation` and never read
loose files in `dist/<target>/`. See
[qualification-and-packaging.md](qualification-and-packaging.md) for the
verdict, publication, comparison, and reproduction contracts.

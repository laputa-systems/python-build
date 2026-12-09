# Rust-for-CPython research lane

**Paused indefinitely by owner direction (2026-12-09, OD26).** The
[Rust CPython research campaign](../docs/roadmap.md#od26-2026-12-09-owner-pause-rust-cpython-research-indefinitely),
including JIT and Serc work, is on hold while the owner prioritizes eventual
replacement of Python workloads with XSH. Only a new explicit owner instruction
to resume this research campaign can reopen it. A generic roadmap resume,
an available host or a cleared timing gate does not override the pause.

The commands, candidate checkpoints and engineering contracts below are
preserved reference material, not an active work queue. OD26 supersedes the
earlier OD21 continuous mandate, including source experiments while timing is
deferred. Preserve existing code and evidence without starting new research
or qualification. Normal production Python distribution maintenance remains
separate under its existing scope and gates.

This isolated lane builds upstream CPython **3.16.0a1+dev** with a Rust overlay.
It is not the shipping 3.15.1 product. JIT experiments run only in this lane:
the product build keeps the JIT disabled, and `--jit` here never changes the
product configuration. Historical 3.16.0a1 receipts cover all 71 named
public-behavior targets on native macOS arm64 and Linux x86-64; they do not
qualify the current epoch. Current same-epoch parity evidence and known-red
attribution are recorded in the campaign. Linux arm64 is not implemented here
and is never described as qualified. The engineering contract, verdict policy, and
closed mechanisms are in [ENGINEERING.md](ENGINEERING.md); each route's suite
contract is in [ROUTES.md](ROUTES.md); open work is in
[../docs/roadmap.md](../docs/roadmap.md).

The current source is upstream `python/cpython` `main`, commit
`e891a9117985888df3e5d48145cf07ddda098335`, pinned with its archive digest in
[`sources.lock.json`](sources.lock.json). The overlay supplies the Cargo
workspace and the `cpython-sys`/`cpython-build-helper` bridge crates; the
overlay lockfile is the build lock, and its digest is pinned in the same
source record. The Rust toolchain is pinned in
[`rust-toolchain.toml`](../rust-toolchain.toml) for interactive Cargo use;
the lane itself builds with `nightly-2026-09-15` (`RUST_CHANNEL` in
[`build.py`](build.py)) with the `rust-src` component, deliberately separate
from that file. The private Cargo home is used
offline after fetching. Release perf builds build std from the pinned
`rust-src` with ThinLTO; `fetch` caches the toolchain's std crates with the
workspace crates. Do not update the source, toolchain, or Cargo lock accidentally; a
source refresh happens only as a campaign source epoch. The LLVM pins never
change; intentional vetted crate additions update the overlay lockfile.

Track C's compiler is Serc 0.1.11, pinned by archive digest in the same lock
with `MIT OR Apache-2.0`. `fetch` verifies the archive, applies
`serc-overlay/` to it, and caches its crates from the official
`https://index.crates.io` index in the private Cargo home; the repo-wide
`.cargo/config.toml` keeps its `stuff` replacement. The lane owns `serc-lane`,
a one-dependency anchor, and the Serc tree stays an excluded path dependency
rather than a workspace member, so `overlay/Cargo.lock` pins only the
compiler library's 97 normal and 19 build-only crates. Serc's CLI, benchmark
crates, `mimalloc`, and `rayon` stay out of the lane lock; they exist only in
the archive's own test workspace, which `fetch` also caches. The closure is
permissive (MIT, Apache-2.0, BSD, Unicode-3.0, Unicode-DFS-2016, Zlib,
Unlicense), including `psm` 0.1.32 through `stacker` 0.1.25 and
`ruff_python_parser` 0.0.15 at git `9d0f58b1`. Every lane cargo invocation
exports `HOST_CC`, `HOST_CXX`, and `HOST_AR` as the locked LLVM tools because
cc-rs prefers them over `CC`; `psm` compiles its assembly through that clang.
`cargo test --locked` in the serc crate runs offline in the assembled archive tree
(`work/source/serc` after a build) on `nightly-2026-09-15`.
`python3 tests/serc_parity.py` builds Serc's CLI from the same archive and
overlay under `work/serc-census/` and compares its 3.16 bytecode with
`stage-perf-upstream` over the stdlib, the Django closure, the tooling fixture
and the source-mode fixtures. The census compares `exec`, `eval` and `single`
at all three optimization levels; `--mode` selects one or more modes, and
`--oracle` names another 3.16 interpreter. Explicit CPython routes are counted
separately from exact matches. Unexpected refusals, compiler crashes and
sources Serc accepts but the oracle rejects fail the census.
Every valid source-mode fixture must compile directly through Serc.
The CLI's `--mode eval` and `--mode single` use mode-specific cache names
(`cpython-316.eval.pyc`, `cpython-316.single.pyc`, and their `.opt-N`
variants), so they neither reuse nor overwrite importable `exec` caches.

The lane uses a shared `cpython-binding` layer and `cpython-deflate` engine,
a static Rust carrier for built-in modules, a shared `_ssl_rs` extension, and
ThinLTO release builds. Build, test, and benchmark commands run through
`build.py` for coverage and `perf.py` for optimized builds.

## Retained lane commands

Run only after explicit owner resumption of this research campaign.

```sh
python3 rust-cpython/build.py doctor
python3 rust-cpython/build.py fetch
python3 rust-cpython/build.py build
python3 rust-cpython/build.py build --jit
python3 rust-cpython/build.py build --serc
python3 rust-cpython/build.py test --suite test_bz2
python3 rust-cpython/build.py test --all
python3 rust-cpython/build.py clean
```

`build` configures CPython with `--with-pydebug`, no PGO or LTO, C/C++
`-O0 -g3`, and the overlay's Cargo `dev` profile. It runs offline and installs
`stage/bin/python3.16d`. `build --jit` enables the experimental JIT and
generates its stencils with the locked LLVM; a build without the flag keeps
the JIT disabled. `build --serc` links Serc into `libpython`; see
[In-process Serc](#in-process-serc). `test` accepts repeated `--suite test_NAME` options
and runs only those complete CPython Python test modules or packages.
`test --all` runs all CPython test modules under the test runner's default
resource policy on the integrated tree. Each test file has a 900-second
timeout. Neither command runs Cargo tests. Choose every suite relevant to the
public behavior before editing; a passing subset is not a coverage result.
Each agent's Git worktree has its own build and stage tree. `build --jobs N`
and `test --jobs N` let the coordinator divide CPU capacity among lanes.

For a candidate, edit real source files under `overlay/`, using paths relative
to the pinned CPython source root. The builder copies those files over a
fresh verified source extraction before Cargo fetch and build. For example,
`overlay/Modules/_bz2_rs/src/lib.rs` could hold a future Rust codec source.
Put Rust in `.rs` files, Python in `.py` files, and C integration in C or
header files. For a new extension, put its module declaration in
`overlay/Modules/Setup.local`; the builder copies it to CPython's build
directory after configure. Do not embed Rust source in Python strings or patch
hunks. An edited `Cargo.lock` is an ordinary overlay file and `fetch` caches
its approved dependencies; `build` checks it offline. The overlay refuses
changes under `Lib/test/`, keeping the CPython suite unchanged. The generated
build report records one digest for the overlay. Optimized builds, profiles,
and paired measurements use `perf.py` (`python3 rust-cpython/perf.py --help`).

## Porting and evidence

Use a maintained Rust library where its semantics fit. Vetted Rust crates
with compatible recorded licenses and pinned `Cargo.lock` entries are
preauthorized for this isolated lane. Keep CPython's Python and C-ABI
boundaries where they carry public object, callback, or exception behavior. A
route's line in `ROUTES.md` names the suites that must stay green when its
implementation changes or moves. Check a public import and representative
call in a CPython subinterpreter before handing off a candidate.

Develop in a committed branch and isolated worktree. Keep candidate source in
Git under `overlay/`. Put the public Rust route, crate licenses, target,
focused-suite command, and pass/skip counts in the implementation commit
message. Generated interpreters, compiler output, and raw test logs remain
ignored. Avoid per-attempt reports and coordinator bookkeeping commits.

`linux-toolchain.lock.json` pins the x86-64 LLVM and Ubuntu package inputs.
Ubuntu 24.04 has no first-party libmpdec, so the Linux build compiles the root
lock's `mpdecimal` source into a private static library for `_decimal`. The
macOS lane uses the root `bootstrap.lock.json` LLVM 23.1.4 and Xcode SDK
identity. `fetch` verifies inputs; build and install use an offline boundary
with a network-denial self-test. The Linux boundary uses user and network
namespaces; macOS uses `sandbox-exec`.

## Fresh Linux host setup

The measurement host must be native x86-64 Linux, not an emulated host. The
lane builds and measures inside the pinned Alpine/musl container via
`tools/musl-run`; the glibc production toolchain installed by the phased
bootstrap below still requires native Ubuntu 24.04 (glibc 2.39). Start in a
fresh clone at the intended campaign revision. Use the checked-in phased
bootstrap (which reads pinned package versions from
`linux-toolchain.lock.json`, without requiring `jaq` or `jq`):

```sh
bash rust-cpython/bootstrap-linux.sh install   # apt + Rust nightly + gate checker
bash rust-cpython/bootstrap-linux.sh fetch     # verified LLVM, CPython, Serc, Cargo, Django wheels
bash rust-cpython/bootstrap-linux.sh smoke     # debug CPython build + interpreter smoke
bash rust-cpython/bootstrap-linux.sh check     # toolchain doctors + gate controls
```

These are explicit phases; `all` invokes the sequence. The `install`
phase uses `sudo apt-get`, installs rustup only when absent, and copies
the repo's fail-closed `tools/perf-gate-ready` into `~/.local/bin`.
The scripts prepend `~/.cargo/bin` and `~/.local/bin` to PATH for their
own processes. **For a new shell or an unattended agent session**, also use
`export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"`. Leave
`RUSTUP_TOOLCHAIN` unset; the lane explicitly selects
`nightly-2026-09-15` with `rust-src` even though the root
`rust-toolchain.toml` names another interactive toolchain.

Bootstrap deliberately fails if
`/usr/bin/unshare --user --map-root-user --net -- true` cannot run.
Ubuntu 24.04's AppArmor policy can block unprivileged user namespaces; an
administrator must grant a **narrow reviewed policy** for the build isolation
entrypoint or provide a host with the required permissions. Never disable
system-wide AppArmor/user-namespace protections to obtain a green check.
Likewise, installability of exact Ubuntu package versions can drift over
time; refresh verified package pins in a separate commit, never as part
of a performance candidate.

The supplied quiet-host checker is intentionally conservative (3 one-second
CPU samples, ≥95% idle, ≤2% iowait, ≤0.2% steal, no observed swap,
≥4 GiB available memory, ≥20 GiB free disk, load ≤0.7/core). It checks host
readiness only: the host's OS is recorded on the receipt but does not decide
quietness, and no toolchain lock is read. Measured-stage identity (pinned image,
target, allocator, toolchain, source and binary) is verified by `perf.py`'s
build reports and stage digests; H0/A/A statistical qualification is decided by
the harness verdicts. `perf-gate-ready -s .` is the pre-gate check and
`perf-gate-ready -1` the post-gate check; the benchmark's internal quietness
and output parity checks are still mandatory. A busy host can complete
bootstrap but cannot produce accepted timing evidence.

The **Linux host itself still needs to run** the build and verification
steps above; CI on a different runner or a syntax/self-test check is not
a native-host qualification. Baseline reconstruction and the full
predetermined P0 protocol are in the campaign's
[Fresh Linux host bring-up](../docs/roadmap.md#fresh-linux-host-bring-up-2026-11-18-od20).

## Performance harness

`python3 rust-cpython/perf.py` builds optimized interpreters (`-O2`, Cargo
`release` with ThinLTO and std built from the pinned `rust-src`, no PGO or
tail-call interpreter; `--jit` opts into the experimental JIT), runs suites on
them, profiles, and measures paired comparisons. It is the only entry point while measurements may run: it holds
the host lease, and the coverage `build.py build` and `test` commands bypass
it. On Linux the optimized harness uses the pinned Alpine/musl toolchain and
`inputs.linux-cp316.lock.json`; the macOS harness uses the macOS lock.
`tools/p0-bench` keeps its pre/post host checks outside the container and runs
`perf.py bench` inside the pinned Alpine container when invoked from the host.
When already inside Alpine, it runs `perf.py bench` directly. Both paths call
`_require_measurement_environment()` before sampling, so a direct run on an
unpinned Alpine host fails closed instead of relying on `/etc/alpine-release`.
`_measure` also requires a comparable pair: target, upstream source epoch,
toolchain/runtime identity and allocator configuration must match, with no
missing identity hidden by a stage's own digest.

| Command | Purpose |
| --- | --- |
| `build --name N [--incremental] [--jobs J] [--jit [--pystats]] [--serc]` | Clean optimized build verified per Rust extension; `--incremental` syncs changed overlay files and refuses build-system, Cargo, JIT-flag, pystats-flag, or Serc-flag changes; `--pystats` adds CPython's statistics counters to a JIT build; `--serc` links Serc into `libpython` |
| `build --name perf-upstream --empty-overlay` | Pristine-upstream control |
| `build --name perf-upstream-jit --empty-overlay --jit` | Pristine-upstream JIT control |
| `build --name N --upstream-compression` | Link CPython's stock `zlib`, `_bz2` and `binascii` against static `zlib-rs` and `libbz2-rs` archives of the locked crates, and omit the private `_zlib_rs`, `_bz2_rs` and `Lib/zlib.py` |
| `test --name N --suite test_X ...` or `--all` `[--serc-verify]` | Complete CPython suites on a perf build; `--serc-verify` runs a `--serc` build with `PYTHONSERCVERIFY=1` from an empty bytecode cache |
| `cargo --name N -- <cargo args>` | Sync changed overlay files as `build --incremental` does, then run the pinned cargo in build `N`'s assembled source with the build's environment; exits with cargo's status |
| `profile --ref R (--module M \| --workload W) --tool sample\|cprofile\|importtime [--jit-map]` | Native stacks, Python call costs, or import time; `--jit-map` attributes macOS JIT-set samples to uops |
| `bench --baseline R --candidate R [--module M] [--workload W] [--gate] [--jit-set]` | Paired measurement with a coded verdict |
| `jit-stats --ref R (--workload W \| --jit-set)` | JIT residency, warmup ratio, libpython text/data size, and `sys._jit` state; diagnostic only |
| `calibrate --ref R --gate` | Self-comparison; identical interpreters must not read different |
| `goals [--candidate R] [--module M ...]` | Module rows against the control |
| `setup-worktree` | Share verified caches from the primary checkout into a worktree |
| `status` | Lease holders and every perf build with commit, flags, and suite state |

On Linux x86-64, `jit-stats --ref perf-rust-jit --workload spectral_norm`
now obtains JIT `code_b` from the same per-trace TSV map used on macOS,
while the ELF libpython section sizes come from `llvm-readelf`. A
successful native Linux JIT build and nonzero `code_b` are **required
bring-up evidence**, not assumed from compiling the source.
`perf.py profile --tool sample --jit-map` remains macOS-only.
For Linux native profiling, run `perf record`/`perf report` on the exact
training workload in an isolated, documented run and retain the separate
`PYTHON_JIT_MAP` address TSV for attribution; never claim per-uop sample
attribution until sampled IPs have actually been joined to this mapping.
Kernel `perf_event_paranoid` or missing perf tools may block hardware
profiling; record the restriction and ask the host administrator rather
than changing system security policy silently. This does not block
correctness tests or paired wall/CPU timing.

On macOS arm64, `profile --tool sample --jit-map --workload W` sets
`PYTHON_JIT_MAP` to a file in the profile result directory. The instrumented
lane build appends trace and uop ranges to that file. The profiler starts
sampling after the workload loads its inputs and joins the complete sample
call graph to those ranges. Reused addresses remain unresolved. The command
fails if fewer than 90% of samples in recorded JIT ranges can be named. The
map path follows parent symlinks but rejects a final symlink or non-regular
file. `PYTHON_JIT_MAP` is diagnostic and is ignored when environment variables
are disabled with `-E` or `-I`.

`@control` is the primary checkout's `perf-upstream` and `@incumbent` its
`perf-rust`; `@control-jit` and `@incumbent-jit` are their JIT builds. A bare
name is a build in the current worktree. `jit-stats` reports anonymous
executable mapping count and RSS from `/proc/<pid>/smaps` on Linux, the
first-pass over median-pass CPU ratio in one process, and the installed
libpython text/data sizes. It diagnoses only and never feeds a verdict. Builds, suites,
and profiles share the host, while `bench` and `calibrate` hold it exclusively
(`WAIT  host lease busy` is normal). A bench refuses a stage whose bytes
changed since its build. `--gate` requires clean builds of committed overlays,
a candidate that contains the incumbent commit, the `GATE_WORKLOADS` guards,
and two runs. Runs without `--gate` steer and are never acceptance evidence.
`--memory-only` skips timing. Verdicts follow [ENGINEERING.md](ENGINEERING.md).

Builds and `test --all` outlast a 10-minute foreground limit; run them in the
background. A clean perf build takes about 7-13 minutes; a worktree build
costs about 3 GB under `work/perf/<name>/` and `stage-perf-<name>/`;
`perf.py clean --name N` removes one. Gates run from long worktree paths have
biased startup-bound guards (`import_django`, `python_startup`) by 1-3%
against the primary-path incumbent, so gate an integration batch in the
primary checkout. When two lanes' `overlay/Cargo.lock` edits merge textually
but `cargo fetch --locked` rejects the result, regenerate it with `cargo
metadata --offline` in the build's `work/perf/<name>/source/cpython-*/` using
the primary `rust-cpython/.cargo-home`, copy the lock back, and rebuild.

## In-process Serc

A `--serc` build defines `Py_SERC` for the core C files and enables the static
carrier's `serc` feature, which links the `serc-lane` crate and Serc into
`libpython`. A default build compiles neither: its `pythonrun.c` and
`marshal.c` objects are byte-identical to those built without the Serc hook.

`overlay/Python/pythonrun.c` sends a compile request to Serc when all of these
hold, and every other request to the C compiler:

- the mode is `exec`, `eval` or `single` (`Py_file_input`, `Py_eval_input` or
  `Py_single_input`): source `compile()`, `exec()`, `eval()`, imports, `-c`,
  and `PyRun_String*`;
- the input is a source string or bytes, not an AST object or a `FILE *`
  (`PyRun_File*`, the main script);
- the effective compiler flags carry only the source-form bits
  (`PyCF_SOURCE_IS_UTF8`, `PyCF_IGNORE_COOKIE`, and the obsolete `CO_NESTED`):
  no future feature inherited or passed, no `PyCF_ONLY_AST`,
  `PyCF_ALLOW_TOP_LEVEL_AWAIT`, or other compile-mode flag;
- the filename is an exact `str`;
- the source is text, or bytes that CPython decodes as UTF-8 without its codec
  registry: no encoding cookie, or one that CPython's tokenizer maps to
  `utf-8`. Any other cookie goes through `codecs.lookup`, which Serc cannot
  call;
- the thread has at least 2 MiB of C stack left: the C parser and compiler
  stop where the C stack runs out, and every source Serc accepts compiles in
  1 MiB;
- the source uses nothing that only CPython's parser or compiler handles:
  Serc parses it first and hands it to the C compiler if it imports the
  `barry_as_FLUFL` future, nests more than 200 statements and expressions
  deep, approaches the C parser's 6000-slot stack (estimated from bracket,
  block, expression, parameter-default, and `elif` nesting), nests f-strings
  or t-strings 150 deep or format specs more than 3 deep, uses a
  `\N{...}` name Ruff's Unicode table lacks, mixes tabs and spaces in a way
  CPython's tokenizer rejects, binds a parenthesized walrus
  target or a `__debug__` match capture, or has a `return` inside a
  `finally` body or a `break` or `continue` that leaves one.

`optimize=-1` resolves to the interpreter's `-O` level, and Serc receives the
current `sys.get_int_max_str_digits()` limit. Serc's marshal bytes are loaded
without the `marshal.loads` audit event and with the C compiler's object
identity: marshal normally returns the shared singleton for a 1-byte bytes
object or a 1-character Latin-1 string, but CPython gives each code object its
own 1-byte `co_localspluskinds` and `co_linetable` and can produce
non-interned 1-character constants, so `marshal.dumps(compile(...))` matches
the C compiler's bytes.

`eval` returns its expression's value. `single` sends top-level expression
statements, including those in compound statements, to `sys.displayhook`;
expressions inside nested functions and classes keep their ordinary behavior.
`single` string literals are expressions, not module docstrings, at every
optimization level. AST objects, `FILE *` inputs and flagged requests continue
through CPython's existing compiler path.

The C compiler stays the diagnostic authority. When Serc refuses a source, the
hook compiles it with the C compiler only to raise CPython's exception; if the
C compiler accepts it, the hook raises `SystemError("Serc cannot compile ...")`
instead of returning the C result. Serc emits no warnings; when its scan finds
a construct for which CPython may emit a `SyntaxWarning`, the C compiler runs
for its warnings (or their errors under an `error` filter) and its code object
is discarded.

`PYTHONSERCVERIFY=1` (honoured unless `-E` or `-I`) compiles every Serc
request with the C compiler too and raises `SystemError` when the marshal
bytes differ or when the C compiler rejects a source Serc compiled. Serc
converts decimal literals natively, so a replaced `_pylong.int_from_string`
changes only the C compiler's constants; verification reports that
difference. `tests/test_serc_compile.py` covers routing, diagnostics, and
verification against the interpreter named by `SERC_PYTHON`.

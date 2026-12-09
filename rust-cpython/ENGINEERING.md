# Lane engineering contract

The lane is an isolated CPython 3.16 research interpreter with a Rust overlay,
pinned by [`sources.lock.json`](sources.lock.json). It is not the shipping
3.15.1 product. **The entire research campaign is paused indefinitely by owner
direction (2026-12-09, OD26)** while the owner prioritizes eventual replacement
of Python workloads with XSH. Only a new explicit owner instruction to resume
this research campaign can reopen it; host readiness and generic roadmap
resumption do not. The [roadmap's OD26](../docs/roadmap.md#od26-2026-12-09-owner-pause-rust-cpython-research-indefinitely)
supersedes the earlier continuous-execution mandate.

This contract and its receipts are retained for a possible future resumption;
they do not authorize implementation or qualification during the pause.
Acceptance requirements remain unchanged. Historical macOS arm64 receipts do
not qualify the Linux x86-64 campaign; Linux arm64 is not implemented here.
Build and benchmark commands are in [README.md](README.md); route suites are
in [ROUTES.md](ROUTES.md); the preserved checkpoint is in
[../docs/roadmap.md](../docs/roadmap.md). Normal production distribution
maintenance remains separate under its existing scope and gates.

## Rules

1. Never bend a Rust `GlobalAlloc`, aliasing, initialized-memory, allocator,
   or CPython C-API contract (reference ownership, attached thread state,
   interpreter lifetime) to move a metric. A violation is fixed before
   further optimization of that route.
2. Python object, type, and module layouts, refcount constants, `Py_buffer`
   wrappers, and panic handlers exist only in the shared binding crate.
3. A new custom allocator, synchronization primitive, parser, or cache needs a
   comparison with maintained alternatives and the semantic reason in the
   commit body.
4. A consolidation deletes implementations or removes a boundary. Keeping
   every old copy is unfinished.
5. A fast path falls back before any observable side effect, or carries a
   proven continuation. User callbacks never run twice.
6. A performance claim names the exercised path and the application workload
   it moves.
7. A new or changed unsafe kernel gets targeted differential or fuzz tests,
   plus Miri or a sanitizer where either can run. CPython suites stay required
   but do not prove Rust soundness.
8. A route has no tenure. A Rust adapter may be merged, bypassed, or deleted
   when a shared, upstream, or maintained implementation keeps its ROUTES.md
   line green within budget.
9. Crates pin exact versions in the overlay `Cargo.lock` and record their
   license in the route's `THIRD_PARTY_LICENSES.md`. No OpenSSL, no production
   dependency, no handwritten assembly or SIMD.

## Verdicts

Each metric is improved (95% interval below 0.99), regressed (above 1.01),
within budget (upper bound at most `1 + allowance`), or inconclusive.
Decisions are REJECT on any regressed metric or output mismatch,
INCONCLUSIVE when any metric is inconclusive, ACCEPT when a target improved
and every other metric is improved or within budget, and WITHIN-BUDGET when
all metrics are within budget. Goal rows use OVER, MET, BEYOND, and UNCLEAR.

Application wall, CPU, and peak RSS use a predeclared 1% floor. Module rows
diagnose: 64 KiB load and 256 KiB working-peak floors. Gate evidence needs
two runs on clean committed optimized builds with a matched control. Do not
move thresholds to clear debt. Identical interpreters must not read
differently under calibration.

## Findings

These receipts describe their recorded source epochs and hosts. Historical
Linux, macOS or 3.16.0a1 results do not qualify the current campaign on the
Linux x86-64 host; use same-epoch, same-host evidence for current
acceptance.

- Startup and Django RSS debt is dyld fixup residency proportional to Rust
  text in `libpython`. Moving `_ssl_rs` to a shared extension cut `libpython`
  from 14.1 MB to 8.5 MB; ThinLTO with std built from source cut it to
  7.25 MB and roughly halved small extensions.
- Removing `std` entirely is not worth its global allocator and panic work
  after ThinLTO; revisit only if a target needs the residual megabytes. If
  tried, measure against the ThinLTO baseline.
- The overlay import path adds a `marshal._loads_importlib_bytecode` call per
  pyc load and extra imports; this is visible on import-heavy Django rows.
- JIT, Linux x86-64 (locked LLVM 23.1.2, GIL build). Both JIT builds fail
  exactly their no-JIT siblings' full-suite sets, plus `test_socket`
  `RDSTest.testPeek` hanging to the 15-minute timeout on `perf-upstream-jit`;
  it hangs identically on the no-JIT `perf-upstream`, so the cause is the host
  RDS socket, not the JIT. All 16 JIT-set kernel digests are identical across
  the four builds. The JIT adds about 0.4 MB of `libpython` text on the
  upstream build; every kernel maps 2-6 anonymous `r-x` regions after a hot
  loop. Wall time on the 16 kernels (geometric mean, candidate/baseline): JIT
  0.81-0.82 against the same build without it, with RSS +2-9% and private
  +2-12%; the Rust build adds nothing on the kernels. The `django_template_realistic`
  and `import_django` rejects are present without the JIT.
- JIT cost profile: of executed tier-2 uops, type guards are 10.5%, `_SET_IP`
  9.6%, `_CHECK_VALIDITY` 8.1%, and `_SPILL_OR_RELOAD` 7.5%; side exits are
  0.7%. A whole-trace register-cache
  allocator cut spill uops 8.0% but moved kernel wall by 0.9993, so it was
  reverted.
- macOS JIT compact-integer fast path (`212822d`): the clean parent and
  candidate builds ran `perf.py bench --baseline perf-jit-base --candidate
  perf-jit-compact --jit-set --gate`. The two-run verdict was INCONCLUSIVE,
  with `perf-gate-ready` passing before and after. The geometric mean of the
  16 pooled median candidate-to-baseline ratios was 0.9961 CPU and 0.9886
  wall. `spectral_norm` wall was 0.916, `scimark_fft` 0.964, and
  `scimark_sor` 0.970. The candidate is reverted.
- macOS JIT float allocation probe: `nbody` samples spent time in float
  allocation and deallocation's thread-local interpreter lookup. A stencil
  experiment reused its thread-state argument for both freelist paths. Five
  paired exploratory runs against `perf-rust-jit` gave an `nbody` CPU ratio
  of 0.993 and `float` 0.998, with equal digests. Both sides of the run
  passed `perf-gate-ready`. This did not meet the 1% floor and duplicated
  reference-count logic, so the experiment was removed. The candidate was
  incremental and the result is not gate evidence.
- macOS JIT stencil `-O2` probe: five paired exploratory runs over `nbody`,
  `float`, `richards`, `spectral_norm`, and `scimark_lu` found no CPU target
  improvement at the 1% floor. Digests matched and both host checks passed.
  The clean candidate's `libpython` `__text` was 3,289,304 bytes against
  3,288,216 for `-Os`. The candidate was uncommitted and is not gate evidence.
  The existing `-Os` setting stays.
- macOS JIT boxed-float reuse (`lane/jit-boxed-float-reuse`): runtime
  ownership checks found allocation opportunities that static uniqueness
  analysis misses. Five quiet interleaved exploratory runs of the outlined
  helper gave 0.9953 CPU and 0.9920 wall across the 16 kernels, INCONCLUSIVE.
  Inlining improved sparse matrix CPU to 0.954 and FFT to 0.971, but raytrace
  wall regressed in all five runs, REJECT. The guarded path and differential
  probe remain parked. Neither candidate is clean gate evidence. Detailed
  commands, intervals, correctness checks, and limits are in
  `docs/CAMPAIGN-JIT.md` at `76de0e1`.
- `_bz2_rs` once gave a codec a `&mut [u8]` over uninitialized `bytes`
  storage; the shared writer wrapper replaced it.

## Closed mechanisms

Do not repeat without new evidence: SSL process-wide provider `OnceLock`,
TLS identity cache and `Arc`-shared chains; HMAC state behind a
`_hashlib_rs` capsule; datetime stack formatters and packed `c_long` fields;
ElementTree single-write, streaming, slab, and bytes-sink designs; the
`csv_core` writer; libpython export trimming; a concurrent `bbtree`. Module
rows for `_strptime`, `warnings`, `html.parser`, `uuid`, `decimal`,
`sqlite3`, `bisect`, and ElementTree flip on page-quantized values and are
measurement-floor rows.

## Decisions

ICU4X 2.4.0 with Unicode 18 data stays. Do not redesign around the proposed
3.17 Rust API. A concurrent `bbtree` stays closed. Route tenure follows rule 8.
The OpenSSL-free rule holds. Release builds use ThinLTO with std built from
source; removing `std` entirely is dropped unless a measured target needs it.

## Known red

The historical 3.16.0a1 receipts list `test_ssl` (RTLS policy gaps) and
`test_support` (hashlib shim), plus Linux host-specific `test_socket` RDS and
multiprocessing `TMPDIR` failures. These are not a current failure allowlist.

The campaign's epoch-e891 macOS baseline records five failed files:
`test_asyncio.test_sendfile`, `test_asyncio.test_sslproto`,
`test_multiprocessing_forkserver.test_misc`, `test_ssl`, and `test_support`.
Use the campaign's source-matched baseline and exact failure attribution;
each candidate must reproduce its control's failures without introducing
new ones. Historical counts or a matching filename alone do not establish
parity. The macOS baseline does not transfer; the Linux host re-derives its
same-epoch failed-file baseline during bring-up.

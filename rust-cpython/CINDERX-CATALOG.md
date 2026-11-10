# CinderX reference catalog

CinderX `e48f370dfcc045db32ac19142419043342b10cfb` on stock CPython 3.15.1,
macOS arm64.  Ablation contribution is `variant / all - 1` from 5 interleaved
runs over the 16 training kernels: positive means removing the mechanism slowed
the run, so the mechanism helps; negative means the mechanism costs more than it
saves.  The base `all` mode compiles every function on first call, so this is
compile-inclusive kernel CPU and a pass that adds compile work can score
negative even when it helps steady-state execution.  Ratios within about 2% are
at the run-to-run resolution.  `bin_caches_on` is the one enable variant, so its
headroom is `1 - variant / all`.

| # | Mechanism | CinderX source | Measured contribution (variant / `all`) | Semantics it must preserve | Tier |
| ---: | --- | --- | --- | --- | --- |
| 1 | Attribute inline caches | `Jit/lir/generator.cpp:3677`, `:3799`, `:4440`; `Jit/inline_cache.h:505`, `:664`; invalidation `Jit/inline_cache.cpp:1212`, `Jit/context.cpp:638` | **+20.7%** (`no_attr_caches` 1.207) | descriptors, class and instance attrs, inheritance and `PyType_Modified` invalidation, split dicts | T3 |
| 2 | Global and import caches | `Jit/hir/preload.cpp:639`; `Jit/global_cache.cpp:110`, `:138`; `Jit/config.h:216` | **+3.6%** (`no_global_caches` 1.036) | globals/builtins rebinding, dict update/clear, lazy imports, subinterpreters | T3 |
| 3 | HIR simplify and type specialization | `Jit/hir/simplify.cpp:1281`, `:1515`, `:1859`; pipeline `Jit/compiler.cpp:152` | **+3.1%** (`no_simplify` 1.031) | implied guards, exact-float and compact-int forms, deopt on overflow, NaN, and divide-by-zero | T2 |
| 4 | Binary-op caches (default off) | `Jit/config.h:224`; `Jit/lir/generator.cpp:3884`; `Jit/inline_cache.h:1029` | **+1.9% headroom** (`bin_caches_on` 0.981) | operand-type dispatch, result type, deopt on unsupported operands | T3 |
| 5 | Specialized opcodes | `Jit/hir/builder.cpp:1467`; `Jit/config.h:229` | -0.2% (`no_specialized_opcodes` 0.998) | use a specialized form only when its bytecode guarantees the types; otherwise generic | T1 |
| 6 | Sink primitive box | `Jit/hir/sink_primitive_box.cpp:102` | -0.4% (`no_sink_primitive_box` 0.996) | delay boxing without changing allocation visibility or refcounts | T2 |
| 7 | BeginInlinedFunction elimination | `Jit/hir/inliner.cpp:1149` | -0.5% (`no_begin_inlined_function_elim` 0.995) | remove bookkeeping only; keep deopt frame metadata for inlined callers | T3 |
| 8 | Guard type removal | `Jit/hir/guard_removal.cpp:86` | -0.5% (`no_guard_type_removal` 0.995) | remove only guards implied by dataflow; never drop mutation-sensitive guards | T2 |
| 9 | Dynamic comparison elimination | `Jit/hir/dynamic_comparison_elimination.cpp:50` | -0.7% (`no_dynamic_comparison_elim` 0.993) | specialize only behind a guard; preserve rich-comparison semantics | T3 |
| 10 | Builtin LoadMethod elimination | `Jit/hir/load_method_elimination.cpp:316` | -0.9% (`no_builtin_load_method_elim` 0.991) | direct builtin call without a bound-method allocation; preserve descriptor behavior | T3 |
| 11 | Dead code elimination | `Jit/hir/dead_code_elimination.cpp:19` | -0.9% (`no_dead_code_elim` 0.991) | side-effect model; retain refcount and deopt-relevant instructions | T3 |
| 12 | TLS thread-state load | `Jit/codegen/tls.cpp:235`; `Jit/config.h:220` | -1.1% (`no_tls` 0.989), within noise | correct tstate under threads/subinterpreters; fall back when the offset is not decoded | T1 |
| 13 | Clean CFG | `Jit/hir/clean_cfg.cpp:9` | -1.1% (`no_clean_cfg` 0.989) | preserve exception edges and deopt targets | T4 |
| 14 | Common-subexpression elimination | `Jit/hir/common_subexpression_elimination.cpp:243`; ordering `Jit/compiler.cpp:177` | -1.1% (`no_cse` 0.989) | never CSE across borrows, mutation, or refcount insertion | T3 |
| 15 | Phi elimination | `Jit/hir/phi_elimination.cpp:9` | -1.7% (`no_phi_elim` 0.983) | parallel-copy semantics on edges and refcount ownership | T4 |
| 16 | HIR inliner | `Jit/hir/inliner.cpp:956`; lazy frames `:949`; limits `:969`; generators refused `:964` | **-5.5%** (`no_inliner` 0.945) | frame and traceback materialization, deopt of inlined frames, generator refusal | T3 |
| 17 | Float and int unboxing | `Jit/hir/simplify.cpp:518`, `:719`, `:1302`, `:1859` | unmeasured: no isolated switch (bundled into row 3) | exact-float and compact-int values; box at calls, stores, and deopt; overflow/NaN/zero guards | T2 |
| 18 | Refcount insertion and elision | `Jit/hir/refcount_insertion.cpp:23`, `:1132` | unmeasured: no switch | reference ownership across calls, phis, deopt live values, and free-threading | T3 |
| 19 | Type and function watcher invalidation | `Jit/context.cpp:638`, `:663`; `Jit/type_deopt_patchers.h:14`; `Jit/func_deopt_patcher.cpp:7` | unmeasured: no switch | patch compiled code on type modification and `__code__` swap; eager deopt on races | T3 |
| 20 | Type feedback and recompilation | `Jit/profile.h:228`; `Jit/profile.cpp:149`; stale-profile drop `Jit/context.cpp:465` | unmeasured: no switch | guard deopt drops the stale profile entry; specialization matches observed types | T3 |
| 21 | Deopt metadata and frame materialization | `Jit/deopt.h:198`; `Jit/context.cpp:465`; `Jit/codegen/gen_asm.cpp:1235`; `Jit/hir/materialize_steals.cpp:14` | unmeasured: no switch | rebuild interpreter frames and inline frames at side exits and release owned refs | T4 |
| 22 | LIR rewrite, post-allocation, LIR DCE | `Jit/lir/rewrite.cpp:32`; `Jit/lir/postalloc.cpp`; `Jit/lir/dce.cpp` | unmeasured: no switch | keep liveness, spill, deopt, and call-clobber constraints intact | T4 |
| 23 | Native code emission | `Jit/codegen/gen_asm.cpp:1437`; `Jit/codegen/arch/aarch64.cpp` | unmeasured: no switch | calling convention, frame layout, branch range, deopt patch sites | T4 |
| 24 | Linear-scan register allocation | `Jit/lir/linear_scan.cpp:370`, `:308` | unmeasured: `-X cinderx-jit-reg-alloc=spill` aborts (SIGABRT) on `nbody` and `nqueens` | spill correctness, deopt trampoline saving, fixed-register clobbers | T4 |

**Timed result.** The required 24-kernel, 5-run interleaved run held
`perf.py`'s measure lease for its whole duration, with `perf-gate-ready` exit 0
immediately before and `perf-gate-ready -1` exit 0 immediately after; all 24
digests matched across off, auto, and all, with zero retried attempts.
Pooled median kernel-CPU ratio vs off: **training** auto **1.002**, all
**1.167**; **held-out** auto **1.019**, all **1.119**.  Under kernel CPU that
includes compilation inside the timed region, compile-all is slower than
CinderX's own interpreter on these single-invocation kernels; `cinderx.jit.auto()`,
the documented default policy, is near parity.  These are 3.15-to-3.15
uplifts and are never compared to lane 3.16 numbers.

**Reference flake.** Two earlier full runs aborted on a rare CinderX JIT
SIGSEGV (null+8 in JIT code through `resumeInInterpreter`) in `comprehensions`
and `go`; `comprehensions` reproduced 1 time in 100 direct runs, `go` 0 in 100.
The two `.ips` reports are beside the JSON.  The reported run needed no retry.

Raw records: `rust-cpython/results/cinderx/20261110T013130Z.json` (required run)
and `rust-cpython/results/cinderx/20261110T013619Z-ablation.json` (16 variants,
19 modes, gates exit 0, zero retries).  A discarded `regalloc_spill` attempt is
recorded in the shell log; the switch aborts before any measurement completes.

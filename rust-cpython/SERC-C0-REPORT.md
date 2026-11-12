# C0 vetting report: Serc 0.1.11 for the rust-cpython lane

Vetting only. No lockfile, overlay, or tracked file was edited. Base
`442b1a0f6ead8af57071c34db2bcc15b5be126c7`; macOS arm64; scratch/logs in `.work/c0/` (gitignored).

## 1. Source archive

- URL: https://codeload.github.com/astral-experiments/serc/tar.gz/bc563167d6c03d620367d8fb9832f43f247b06dd
- commit `bc563167d6c03d620367d8fb9832f43f247b06dd`; crate `serc 0.1.11`, `MIT OR Apache-2.0` (`LICENSE-MIT`, `LICENSE-APACHE`); 9201 members under `serc-bc563167.../`; `vendor/ruff` is an empty submodule stub.
- **sha256 `4db43e58bd6f3b7e46728f686c7482d4404b61fe5143371642e1940041d3e84b`; size `3445293` bytes.** `curl -sSL -o .work/c0/archive/serc-bc563167.tar.gz <URL>` exit 0; `shasum -a 256` and `stat -f %z` produced these values.
## 2. Toolchain and locked LLVM

`python3 rust-cpython/perf.py setup-worktree` exit **1**: `FAIL  primary checkout lacks /Users/josh/d/python-build/.cache/objects; run fetch there first`. The primary checkout has no `.cache/llvm`/`.cache/objects`; `r0`'s `.cache/llvm` holds only a partial 859,832,320-byte `.download`. The pinned prefix was unavailable and was provisioned from the locked input rather than substituted:

- Downloaded the `bootstrap.lock.json` URL to `.work/c0/llvm/LLVM-23.1.4-macOS-ARM64.tar.xz`; sha256 `5d3179db39adeca5b17a34d82708fe976bc60e055b05fe557878fb3fb64d39ef` and size `1570051292` match the lock.
- Verified the pinned Sigstore attestation (sha256 `6813c366...`) with `buildsys.llvm.verify_llvm_attestation_metadata` ("attestation OK"), then extracted with `buildsys.llvm.extract_llvm_archive` (the lane's allowlisted extractor) into `.work/c0/llvm/prefix`; `.verified.json` records `23.1.4` and the archive sha256. `clang --version` → `clang version 23.1.4 (https://github.com/llvm/llvm-project 7a941dfb2877a0b8cf30323fefa85ad019e0b0f5)`; `llvm-ar --version` → `LLVM version 23.1.4`.

`rustc -V` = `rustc 1.100.0-nightly (574ff7d98 2026-09-14)`, selected by `RUSTUP_TOOLCHAIN=nightly-2026-09-15` from the repo `rust-toolchain.toml`; Serc's own `rust-toolchain.toml` pins `1.97.0` and was deliberately not used. `.work/c0/fakeme` (empty `CARGO_HOME`) and `.work/c0/fakemehome` (empty `HOME`) were scratch probes for cargo config discovery; with both redirected, `cargo config get env.HOST_CC` still returned `kache clang`, so the injection source was not isolated (§7). They are not build inputs.
## 3. Tests (acceptance item 2)

Run in `.work/c0/src`:

```
LLVM=.work/c0/llvm/prefix
RUSTUP_TOOLCHAIN=nightly-2026-09-15 CARGO_HOME=.work/c0/cargo-home CARGO_TARGET_DIR=.work/c0/target \
CC=$LLVM/bin/clang CXX=$LLVM/bin/clang++ AR=$LLVM/bin/llvm-ar RANLIB=$LLVM/bin/llvm-ranlib HOST_CC=$LLVM/bin/clang HOST_CXX=$LLVM/bin/clang++ HOST_AR=$LLVM/bin/llvm-ar \
SERC_TEST_PYTHON_312=<uv cpython-3.12.14>/bin/python3.12 SERC_TEST_PYTHON_313=<uv cpython-3.13.15>/bin/python3.13 SERC_TEST_PYTHON=<uv cpython-3.14.5>/bin/python3.14 SERC_TEST_PYTHON_315=<uv cpython-3.15.0rc2>/bin/python3.15 \
cargo --config 'source.stuff.registry="sparse+https://rsproxy.cn/index/"' test -p serc --locked
```

**exit 0** (`logs/serc-test-final.log`): 19 test binaries, 8624 passed, 0 failed, e.g. `test result: ok. 4468 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out` (fixtures) and `test result: ok. 1195 passed; ...` (lib). Oracles were exact uv-managed CPython 3.12.14/3.13.15/3.14.5/3.15.0rc2 builds; identity assertions passed in every binary. CI documents `cargo test --workspace --all-targets --all-features --locked` and `cargo test -p serc --test fixtures ... -- cpython::`; the literal filter `--python-version-relevant` does not exist in the repo. `vendor/ruff` was not initialised and no test needed it (only the non-cargo `scripts/check-ruff-pin` does).

psm 0.1.32 (pulled by `stacker 0.1.25`) compiles `src/arch/aarch_aapcs64.s` through `cc`. Proof (`logs/psm-provenance.txt`, from `target/debug/build/psm/7b84.../run/stdout` and the crate fingerprint):

```
HOST_CC = Some(/Users/josh/d/python-build/.work/wt/c0/.work/c0/llvm/prefix/bin/clang)
HOST_AR = Some(/Users/josh/d/python-build/.work/wt/c0/.work/c0/llvm/prefix/bin/llvm-ar)
```

The extracted object `4f9a91766097c4c5-aarch_aapcs64.o` embeds `clang version 23.1.4 (https://github.com/llvm/llvm-project 7a941dfb2877a0b8cf30323fefa85ad019e0b0f5)` (sha256 `80eb8dd4c5adf6a59903cb7a159e15adc689ea009dd738726e08ca224934501c`, `LC_BUILD_VERSION minos 27.2`). A verbose `CC_ENABLE_DEBUG_OUTPUT=1` run showed `running: env ... "<prefix>/bin/clang" ... -xassembler-with-cpp ... -c src/arch/aarch_aapcs64.s` (host `kache` wrapper), `exit status: 0`. `CC` alone is insufficient: the host cargo config supplies `HOST_CC="kache clang"`, which cc-rs prefers for host builds, so the first run produced an Apple clang 21 object; that artifact was discarded and the suite rerun.
## 4. Non-dev dependency closure (acceptance item 3)

From `cargo metadata --locked` plus `cargo tree -p serc -e normal,build --locked` (`closure.json`, `logs/tree-normal*.txt`): **97 normal** packages (incl. `serc`) and **19 build-only**. All crates.io except `ruff_python_parser` (git rev `9d0f58b1d2fb1cf1062d3ff99b18ebf293563f6f`) and `serc` (path). No license outside MIT/Apache-2.0/BSD/Unicode/Zlib-style permissive; no copyleft. Normal closure (`name version`, grouped by license/source):

| license | source | crates |
| --- | --- | --- |
| MIT OR Apache-2.0 | crates.io | arrayvec 0.7.8, attribute-derive 0.10.5, bitflags 2.13.0, bstr 1.12.3, cfg-if 1.0.4, dashu-base 0.6.1, dashu-int 0.6.2, derive-where 1.6.1, displaydoc 0.2.6, drop_bomb 0.1.5, either 1.16.0, get-size-derive2 0.11.0, get-size2 0.11.0, hashbrown 0.17.1, heck 0.5.0, interpolator 0.5.0, itertools 0.15.0, itoa 1.0.18, libc 0.2.186, manyhow 0.11.4, manyhow-macros 0.11.4, proc-macro-utils 0.10.0, proc-macro2 1.0.106, psm 0.1.32, quote 1.0.46, regex 1.12.4, regex-automata 0.4.14, regex-syntax 0.8.11, rustversion 1.0.22, serde_core 1.0.228, serde_derive 1.0.228, simdutf8 0.1.5, smallvec 1.15.2, stable_deref_trait 1.2.1, stacker 0.1.25, static_assertions 1.1.0, syn 2.0.118, syn 3.0.6, thin-vec 0.2.18, thiserror 2.0.18, thiserror-impl 2.0.18, unicode-normalization 0.1.25, windows-link 0.2.1, windows-sys 0.61.2 |
| MIT OR Apache-2.0 | path | serc 0.1.11 |
| MIT | crates.io | attribute-derive-macro 0.10.5, castaway 0.2.4, char_str 0.0.4, collection_literals 1.0.3, compact_str 0.10.0, phf 0.11.3, phf_shared 0.11.3, quote-use 0.8.4, quote-use-macros 0.8.4, ruff_index 0.0.15, ruff_macros 0.0.15, ruff_python_ast 0.0.15, ruff_python_codegen 0.0.15, ruff_python_literal 0.0.15, ruff_python_trivia 0.0.15, ruff_source_file 0.0.15, ruff_text_size 0.0.15, synstructure 0.13.2, zmij 1.0.21 |
| MIT | git 9d0f58b1d2fb1cf1062d3ff99b18ebf293563f6f | ruff_python_parser 0.0.15 |
| Unicode-3.0 | crates.io | icu_collections 2.2.0, icu_locale_core 2.2.0, icu_properties 2.2.0, icu_properties_data 2.2.0, icu_provider 2.2.0, litemap 0.8.2, potential_utf 0.1.5, tinystr 0.8.3, writeable 0.6.3, yoke 0.8.3, yoke-derive 0.8.2, zerofrom 0.1.8, zerofrom-derive 0.1.7, zerotrie 0.2.4, zerovec 0.11.6, zerovec-derive 0.11.3 |
| Apache-2.0 OR MIT | crates.io | equivalent 1.0.2, indexmap 2.14.0, ordermap 1.2.0, rustc-hash 2.1.3, utf8_iter 1.0.4 |
| Apache-2.0 | crates.io | is-macro 0.3.7, num-modular 0.6.5 |
| Unlicense OR MIT | crates.io | aho-corasick 1.1.4, memchr 2.8.2 |
| MIT/Apache-2.0 | crates.io | siphasher 1.0.3 |
| Zlib OR Apache-2.0 OR MIT | crates.io | tinyvec 1.11.0 |
| MIT OR Apache-2.0 OR Zlib | crates.io | tinyvec_macros 0.1.1 |
| Apache-2.0 OR BSL-1.0 | crates.io | ryu 1.0.23 |
| (MIT OR Apache-2.0) AND Unicode-3.0 | crates.io | unicode-ident 1.0.24 |
| (MIT OR Apache-2.0) AND Unicode-DFS-2016 | crates.io | unicode_names2 1.3.0 |
| (Apache-2.0 OR MIT) AND BSD-3-Clause | crates.io | encoding_rs 0.8.35 |

Build-only closure (psm/stacker `cc` chain):

| license | source | crates |
| --- | --- | --- |
| MIT OR Apache-2.0 | crates.io | cc 1.2.66, find-msvc-tools 0.1.9, getopts 0.2.24, getrandom 0.2.17, log 0.4.33, ppv-lite86 0.2.21, rand 0.8.6, rand_chacha 0.3.1, rand_core 0.6.4, shlex 2.0.1, unicode-width 0.2.2, unicode_names2_generator 1.3.0 |
| MIT | crates.io | phf_codegen 0.11.3, phf_generator 0.11.3 |
| Apache-2.0 OR MIT | crates.io | object 0.39.1 |
| Apache-2.0 WITH LLVM-exception | crates.io | ar_archive_writer 0.5.3 |
| Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | crates.io | wasi 0.11.1+wasi-snapshot-preview1 |
| BSD-2-Clause OR Apache-2.0 OR MIT | crates.io | zerocopy 0.8.52, zerocopy-derive 0.8.52 |

Flagged (all permissive): Unlicense, ryu's BSL-1.0 option, LLVM-exception (ar_archive_writer, wasi), Unicode-DFS-2016, BSD-2/3-Clause. Nothing needs review as non-permissive.
## 5. Staticlib probe (acceptance item 4)

`.work/c0/probe/` depends only on `path = "../src/crates/serc"` (repeating Serc's `[patch.crates-io]` ruff pin) and exposes one `extern "C"` function calling `serc::compile(...).marshal()`. `cargo build --release` exit 0, profile `panic = "abort"`, `lto = "thin"` (the lane sets no `codegen-units`, so cargo's release default 16 was used).

- `libserc_probe.a`: **28,837,160 bytes**, 568 members.
- `size -m` summed over members (`logs/probe-size-m.txt`): `__TEXT,__text` = **8,061,404 bytes**; all segments 14,845,772; `total` 29,688,024.
- Linked with the locked clang, a C `main` calling the entry point runs (`len=119 first=e3000000`, exit 0, 3.14 magic); `size` __TEXT 9,224,192 vs 16,384 for an empty `main` linked to the same archive → **~9.2 MB of text enters a binary that pulls the compiler in**. Upper-bound estimate for the libpython delta: the probe used prebuilt std, not the lane's `-Z build-std` abort std, and `size -m` does not model link-time dead-code stripping across the 568 members.
## 6. Lane offline `fetch` for the ruff git dependency

`fetch()` (`rust-cpython/build.py:896`) → `_fetch_cargo_dependencies` (`rust-cpython/build.py:878`) runs from the assembled source tree with a private `CARGO_HOME=rust-cpython/.cargo-home`, `CARGO_NET_OFFLINE=false`, and `cargo fetch --locked -Z build-std=std -Z build-std-features= --manifest-path <source>/Cargo.toml`, then re-hashes `Cargo.lock` and fails if it changed. For Serc:

- The overlay `Cargo.lock` must carry the `serc` closure and `git+https://github.com/astral-sh/ruff?rev=9d0f58b1...`; `--locked` fails otherwise.
- `cargo fetch` must run online against the lane's private `CARGO_HOME`, which caches the git dep as `$CARGO_HOME/git/db/ruff-<hash>` (168 MB) and `git/checkouts/ruff-<hash>/9d0f58b` (118 MB), measured in `.work/c0/cargo-home`. Offline reuse works: `CARGO_NET_OFFLINE=true cargo build -p serc --locked` exit 0.
- `git` must be on the fetch PATH (Serc sets `git-fetch-with-cli = true`; the lane does not). No lockfile edit is proposed here.
## 7. Environment findings and open items

1. The tracked repo `.cargo/config.toml` (commit `b3a7de7`) replaces crates-io with `sparse+https://crates.17166969.xyz/current/crates-io/`, which 404s **47 of the 211** locked registry crates Serc needs — every crates.io `ruff_*` 0.0.15 crate, `dashu-int`, `psm`, `cc`, `stacker`, `datatest-stable`. Vetting overrode it per invocation with `--config 'source.stuff.registry="sparse+https://rsproxy.cn/index/"'` (Cargo.lock checksums still verified; fetch exit 0). Lane fetch/build needs an equivalent decision.
2. `HOST_CC` beats `CC`: `~/.cargo/config.toml` sets `[env] HOST_CC="kache clang"`, and cc-rs prefers `<build-kind>_<var>` over plain `CC` (cc 1.2.66 `src/lib.rs:100-118`; `get_base_compiler` at `src/lib.rs:2956`). `buildsys/recipes.py:58-80` exports `CC`/`AR` but not `HOST_CC`, so a lane build of psm on this host would silently use Apple clang 21. C0 must export `HOST_CC`/`HOST_CXX`/`HOST_AR` or scrub the host cargo config.
3. Not verified: Linux x86-64; clippy/fmt/style gates; `scripts/check-ruff-pin` (needs the `vendor/ruff` submodule) and Python `test_ruff_pin.py`; the `vendor/ruff` gitlink is absent from the codeload archive, so the workspace pin `9d0f58b1...` is what was built. No lane `fetch`/`build` was executed (production frozen); §6 describes the code path and the working cache, not a lane run. The probe size is an estimate (§5 caveats).

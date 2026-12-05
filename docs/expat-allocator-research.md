# Rust Expat allocator research

## Donor decision

`chemicalpeace/expat-parity` is the selected Rust Expat donor (owner decision,
2026-12-05). `Gordion-Solutions/expat-rs` failed symbol parity: the CPython
extension built against it cannot import because `XML_SetHashSalt16Bytes` is
absent, and it exports no `XML_ResumeParser`. The `expat-parity` archive
provides all 57 `XML_` symbols the extension uses and imports without a shim.
The evidence for both candidates follows. It is qualification evidence; neither
donor is a production dependency of this repository yet, and the allocator
ownership and platform gaps listed below remain open.

## Candidate: expat-rs

The candidate is `Gordion-Solutions/expat-rs` commit
`0a5b1c383756e788ff729de9e9c87b03da32ba23` (the `target3-python`
branch). Apply `tests/fixtures/expat-rs-target3-python-input-buffer.patch`
with `git apply --check` followed by `git apply` at that exact commit.

The patch allocates the C input buffer with the supplied memory suite, retains
its allocation when growth fails, and frees it on reset or parser destruction.
Its C regression checks allocation ownership, successful growth, parsing,
reset, failed growth, and cleanup. On Linux x86-64 musl, the regression passed
against Expat 2.8.1 and failed against the unmodified candidate at the ownership
check. With the patch, the donor's C ABI suite passed 11 tests with one existing
ignored test. The CPython 3.15.1 PyMem-backed canary in
`tests/expat_memory_suite.py` passed with the patched static library; the
unmodified donor failed that same canary's ownership check.

Run the donor's regression with `cargo test --locked -p expat-capi --test abi`.
Then run `python3 tests/expat_memory_suite.py` with its four required include
and library environment variables naming the candidate and CPython installations.
The canary runs a real Python allocator and Expat C calls; it does not build or
run `pyexpat` itself.

These results cover the input buffer only. Other parser allocations still use
Rust allocation. Python's complete extension build and XML regression suite,
CMake's private Expat ABI and consumers, and macOS arm64 and Linux arm64 remain
unqualified. The patched Linux static archive exports `XML_StopParser` and
`XML_GetInputContext`, but does not export `XML_ResumeParser`. The donor
documentation reports unsupported parser suspension and an always-null
`XML_GetInputContext`. Those behaviors have not been independently checked.
Passing this slice is not evidence of full allocator or consumer compatibility.
The new unsafe path has not been checked with Miri or a sanitizer.

## Python extension probe

`tests/expat_python_probe.py` compares CPython 3.15.1's actual `pyexpat.c`
against the installed CPython 3.15.1 extension with Expat 2.8.1. Set
`CPYTHON_SOURCE` to the CPython source tree, `PYTHON_HOME` to that installed
runtime, `EXPAT_INCLUDE_DIR` to the Expat 2.8.1 headers, `EXPAT_CONFIG_DIR` to
its generated configuration directory, `EXPAT_REFERENCE_LIBRARY` to its static
archive, and `EXPAT_LIBRARY` to the patched candidate archive. Set
`EXPAT_LINK_ARGS` to additional static-link arguments when needed. Run
`python3 tests/expat_python_probe.py`. A nonzero result means a build failure
or a difference in the reported observations.

On Linux x86-64 musl, the extension built from the locked CPython source and
Expat 2.8.1 headers requires 57 distinct `XML_` symbols. The patched candidate
provides 56 of them. Its extension cannot import because
`XML_SetHashSalt16Bytes` is absent. The reference runtime reports CPython
3.15.1 and `expat_2.8.1`.

To observe behavior after the failed import, the probe builds a diagnostic
shim that discards the 16-byte salt and calls the candidate's older salt API.
The shim is not an implementation of the missing API and is not for production.
With it, the sampled `ParseFile` callbacks, callback exception, malformed XML
error and ElementTree parse matched the reference. During callbacks,
`GetInputContext` returned the input bytes with the reference and `None` with
the candidate. A native C probe also observed that a resumable stop succeeds
and resumes with the reference. The candidate rejected the stop, returned
error 37 and has no `XML_ResumeParser` export. CPython's sampled callback error
uses a non-resumable stop, which is distinct from that suspension test.

These are sampled observations, not a complete Python compatibility suite or
CMake qualification. The original candidate remains unable to load the actual
extension. Other allocator ownership and platform gaps above remain open.

## Selected donor: expat-parity

The selected donor is `chemicalpeace/expat-parity` commit
`ba46312c72485ad706c6fb65f08f3965165acd58`. Its C API copies all 16 bytes
from `XML_SetHashSalt16Bytes` into the parser's SipHash key. The parser's
hash tables use that key. The function rejects null inputs and a busy parser.
This is closer to the reference than the `expat-rs` shim, whose existing
`XML_SetHashSalt` ignores its argument and whose independently initialized Rust
maps have no way to receive the caller's salt. A correct 16-byte API in that
donor requires wiring the key through its table and parser ownership, including
external entities and parser state. A no-op or narrower salt cannot establish
that contract.

On the same Linux x86-64 musl runtime, the actual CPython extension linked
against the retained `expat-parity` static archive imported without a shim.
All 57 XML symbols used by that extension were present. The same sampled
Python and suspension probes matched Expat 2.8.1, including callback input
context and resumable stop. A native salt API probe also matched the reference
for null arguments, before parsing, while busy, and after parsing completed.
This probe checks return values, while the source inspection establishes where
the key is used. The donor reported `expat_2.10.0` as its version.
Before the allocator patch below, the PyMem-backed buffer canary failed with
exit 20 because `XML_GetBuffer` returned storage outside the supplied
allocator. The sampled extension results do not establish allocator safety or
complete Python and CMake compatibility.

### PyMem input-buffer patch

The pinned donor has no Laputa-owned fork, so the allocator repair is kept as
the reproducible consumer patch
`tests/fixtures/expat-parity-pymem-buffer.patch`, against the commit above.
Apply it only after checking the donor revision:

```sh
git apply --check tests/fixtures/expat-parity-pymem-buffer.patch
git apply tests/fixtures/expat-parity-pymem-buffer.patch
```

The C wrapper now allocates the buffer returned to callers by the parser's
actual `XML_Memory_Handling_Suite`; it grows that allocation with the same
suite, keeps the old pointer and capacity when `realloc` fails, and frees it
through the same suite on reset or parser destruction. `XML_ParseBuffer`
copies the caller-filled bytes into the Rust parser's working buffer before
parsing. The internal parser storage remains Rust-owned, so this establishes
ownership only for the C-visible input buffer; complete allocator callback
parity and ownership of other parser allocations remain unqualified.

The existing `tests/expat_memory_suite.py` canary now checks zero-length and
maximum-size requests, initial allocation, growth, a refused external-buffer
reallocation with the previous allocation still live, external entity parser
allocation, parse, reset, and parser cleanup against CPython's actual `PyMem`
allocator wrappers. On a Linux x86-64 musl runtime, the exact donor pin
builds with the patch and the canary passes.

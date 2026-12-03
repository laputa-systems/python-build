# Rust Expat allocator research

This is qualification evidence, not a production dependency or a donor selection.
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

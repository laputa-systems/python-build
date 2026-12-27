Upstream source: CPython 3.15.1, `Lib/ctypes/util.py` and
`Lib/test/test_ctypes/test_find.py`.
Origin: project-authored compatibility fix; no third-party code copied.
License: Python Software Foundation License Version 2.

Explanation: `ctypes.util.find_library` asks glibc's `ldconfig`, then gcc and
`objdump`, then `ld`. musl has no such `ldconfig` and users rarely have the
rest, so it returned None for every library and packages such as pyusb found
none. On musl it now looks through `LD_LIBRARY_PATH` and the directories of
musl's loader, from `/etc/ld-musl-<arch>.path` or its built-in list. It returns
the newest soname, and `libc.so`, `libm.so` and so on for the names that the
loader takes for musl itself.

Scope: both Linux musl targets; the code is not reached elsewhere.

Applicability check: the patch applies to the locked CPython 3.15.1 source
with no fuzz or rejected hunks.

Regression test: `test_ctypes.test_find.FindLibraryMusl`, added by the patch.
`FindLibraryLinux` now also passes and is no longer excluded.

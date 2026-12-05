# sentencepiece: build against pinned dependency sources

- **Upstream source/version**: `build_bundled.sh` in the sentencepiece 0.2.3
  sdist (`wheels/wheels.lock.json` entry `sdist-sentencepiece`, SHA-256
  `21618ad31f0453a1ebf5ec58defed99758d54af0b670546ecac639ddd8b86fbd`), after
  `sentencepiece-0.2.3-without-openmp.patch`.
- **Origin / license**: original to this project. sentencepiece is
  Apache-2.0; this diff carries the license of the file it modifies.
- **Explanation**: sentencepiece's CMake build clones abseil-cpp
  `20260817.0`, protobuf `v36.2` and flatbuffers
  `v25.12.19-2026-02-06-03fffb2` with `FetchContent` by Git tag while it
  configures, so the sources it compiles are neither pinned by hash nor in
  the lock. The lock pins the tags' archives as cached sources that the lane
  unpacks into `SPM_FETCHCONTENT_SOURCES`. The patch copies them to the
  directories FetchContent would populate, where `setup.py` also looks for
  the protobuf and abseil headers, and sets
  `FETCHCONTENT_FULLY_DISCONNECTED=ON`, so CMake fetches nothing. The
  script also used every host CPU for its build; it now takes
  `CMAKE_BUILD_PARALLEL_LEVEL`, which the lane sets to `--jobs`, before
  falling back to `nproc`.
- **Scope**: the `NPROC` line, one required `SPM_FETCHCONTENT_SOURCES`
  variable, three copies into the build directory, and one CMake argument
  in `build_bundled.sh`.
- **Applicability check**: `build/wheels.py` applies it with `patch
  --fuzz=0 --dry-run --forward` before building and fails on any mismatch;
  the script stops when `SPM_FETCHCONTENT_SOURCES` is unset.
- **Regression test**: `wheels/checks/sentencepiece.py` trains, encodes
  and decodes with the wheel built from the pinned sources.
- **Removal**: drop the patch when upstream pins these dependencies by hash
  in the sdist or vendors them.

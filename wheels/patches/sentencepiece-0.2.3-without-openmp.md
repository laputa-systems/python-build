# sentencepiece: build without OpenMP

- **Upstream source/version**: `setup.py` and `build_bundled.sh` in the
  sentencepiece 0.2.3 sdist (`wheels/wheels.lock.json` entry
  `sdist-sentencepiece`, SHA-256
  `21618ad31f0453a1ebf5ec58defed99758d54af0b670546ecac639ddd8b86fbd`).
- **Origin / license**: original to this project. sentencepiece is
  Apache-2.0; this diff carries the license of the files it modifies.
- **Explanation**: on Linux, `setup.py` links the extension with `-lgomp` and
  `-fopenmp` unconditionally. `-lgomp` is GCC's OpenMP runtime, which the
  lane's binary contract rejects, and the owned LLVM (llvm-prebuilt-musl)
  ships no `libomp` to link statically in its place. sentencepiece's own
  CMake build already treats OpenMP as optional (`find_package(OpenMP)`), and
  its only OpenMP code is libsais's parallel suffix-array construction in
  the unigram trainer's seed extraction (`LIBSAIS_OPENMP`). The patch makes
  the library build disable OpenMP explicitly and drops the two hardcoded
  link flags, so the extension links nothing beyond musl.
- **Performance consequence**: `SentencePieceTrainer` with the unigram
  model builds its suffix array on one thread instead of `num_threads`.
  Encoding, decoding and every other trainer step are unchanged.
- **Scope**: the `-lgomp` entry of the GNU linker group and the two
  `-fopenmp` lines of the Linux branch in `setup.py`, and one
  `-DCMAKE_DISABLE_FIND_PACKAGE_OpenMP=ON` argument in `build_bundled.sh`.
  The macOS branch is untouched; the lane builds sentencepiece for the two
  musl targets only.
- **Applicability check**: `build/wheels.py` applies it with `patch
  --fuzz=0 --dry-run --forward` before building and fails on any mismatch.
- **Regression test**: the binary contract rejects a `libgomp` dependency,
  and `wheels/checks/sentencepiece.py` trains a unigram model, which runs
  the libsais path, then encodes and decodes with it.
- **Removal**: drop the patch when the owned LLVM ships a static `libomp`
  (llvm-prebuilt-musl LLVM-3) and the lane links it, or when upstream makes
  the OpenMP link optional.

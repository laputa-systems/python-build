# opencv-python: request numpy when building for CPython 3.15

- **Upstream source/version**: `pyproject.toml` in the opencv-python
  5.1.0.95 sdist (`wheels/wheels.lock.json` entry `sdist-opencv-python`,
  SHA-256 `3d4a901a458e9503c92610f237850cfc970c66b3f1cc94f45f2942715280ebab`).
- **Origin / license**: original to this project. opencv-python is
  Apache-2.0; this diff carries the license of the file it modifies.
- **Explanation**: the sdist's build requirements pin numpy per Python
  version with markers that end at 3.14, so a CPython 3.15 build
  environment has no numpy. OpenCV's CMake then reports `numpy: NO` and
  skips the Python bindings, and the wheel would carry no `cv2` extension.
  The patch adds `numpy>=2` for Python 3.15 and later, matching the
  sdist's own `numpy>=2` runtime requirement; `wheels/build-constraints.txt`
  pins the version.
- **Scope**: one build requirement in `pyproject.toml`.
- **Applicability check**: `build/wheels.py` applies it with `patch
  --fuzz=0 --dry-run --forward` before building and fails on any mismatch.
- **Regression test**: `wheels/checks/opencv-python.py` imports `cv2` and
  exercises it.
- **Removal**: drop the patch when an opencv-python release requests numpy
  for Python 3.15.

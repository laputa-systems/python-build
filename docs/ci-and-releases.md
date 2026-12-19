# CI and releases

Where OpenSSL may appear:

| Workflow | Trigger | OpenSSL |
| --- | --- | --- |
| `ci.yml`, `lint.yml` | pull request, push | none |
| `release.yml` | `workflow_dispatch` on the default branch | none; it builds nothing |
| `reference-qualification.yml` | `workflow_dispatch` | the locked OpenSSL 3.5.7 reference interpreter, the `openssl` CLI that generates differential corpora and certificate fixtures |

`.github/workflows/reference-qualification.yml` builds and qualifies the three
targets. Each job builds the OpenSSL reference interpreter (macOS with
`build.py build`, Linux with `backend/build-linux-reference.py` inside the
locked Docker image), builds the OpenSSL-free candidate, qualifies the archive
against the reference, runs the differential TLS corpus
(`.github/scripts/run_differential.py`, see
[DIFFERENTIAL_TLS.md](../backend/DIFFERENTIAL_TLS.md)) and uploads
`dist-<target>` and `differential-<target>`. Fast controller tests run first.
It runs only on `workflow_dispatch`, for any ref, and always builds the
dispatching commit.

`.github/workflows/release.yml` is the release workflow. It runs only on
`workflow_dispatch`, and its preflight job rejects any ref other than the
default branch. Preflight runs Buildlib's `release-gate`, which requires the `ci` and `lint` push runs of the
commit to have passed, every other run of it to be clear, and `release-<commit>` to be free. It also requires a successful
`reference-qualification.yml` run of the same commit and passes its run id to
assembly, which downloads the three `dist-<target>` artifacts from that run. The
release therefore ships the exact bytes the reference qualification checked.
macOS smoke uses `xcode-27`; Linux smoke uses native `ubuntu-26.04` amd64 and
`ubuntu-26.04-arm` runners. `lint.yml` runs `make lint`. Fast controller tests
run before assembly.

Assembly validates the exact three-target set, product version, built
revision, LLVM policy, qualification verdicts, and archive digests before
producing the release assets. Smoke installs the assembled
python-build-standalone-compatible archive bytes through a local uv mirror into
fresh uv directories. Linux smoke runs in the fleet Alpine root locked as
`linux_toolchain.runtime_image` and adds no packages, so an archive that needs
OpenSSL or the GCC runtime fails there. The release job then rechecks the ref, refuses to run when
the tag exists, creates `release-<commit>` at the triggering commit through the
GitHub API, writes notes with the shared `Write release notes` step, and
publishes with `gh release create ... --prerelease --verify-tag`.

## Release assets

Each target has, per the build-repository contract:

- `cpython-<version>-<target>.tar.xz`, the installation extracted from the
  qualified archive and repacked by `laputa-buildlib` (same tar content, xz
  preset 6).
- `cpython-<version>-<target>.manifest.json`, with `schema_version`,
  `product`, `version`, `target`, `source_revision`, `sources_lock_sha256`, and
  the archive and compatibility asset digests, in that key order.

uv, the consumer of the compatibility layout, reads these beside them:

- `cpython-<version>+<date>-<target>-install_only_stripped.tar.gz`, the
  qualified archive bytes. `<date>` is the UTC build date (`YYYYMMDD`).
- `download-metadata.json`, whose URLs point into the `release-<commit>`
  release, and `smoke-metadata.json`, the same entries under the canonical
  python-build-standalone prefix for the local-mirror smoke.
- `artifact-<triple>.json`, the qualification record of each target.
- `assembly.json`, the assembly report.

`SHA256SUMS` covers every other asset in file-name order, and the workflow
checks it with `sha256sum -c` before publishing. Consumers that pin the
compatibility archives, such as pi-build's `tools/toolchain.pins`, name the
`release-<commit>` tag and the dated file name of a published release.

`bootstrap-inputs` is an input mirror, not a product release; see
[build-system.md](build-system.md).

A final release requires P1-P5 receipts, the Linux wave, a fresh
three-platform qualification at the release revision, exact uv-installed
archive checksums, source and tag identity, and full failure accounting with
no stale production claims. An earlier CI success cannot substitute for that
run. The open items are tracked in [roadmap.md](roadmap.md).

`build/uvmirror.py` validates the three target artifacts and their manifests,
then creates the release assets and uv metadata in a new output directory.

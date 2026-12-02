# Third-party licenses

The Python 3.15 TLS backend vendors the pinned RTLS source under
`backend/vendor/rtls/`. This table records packages added or changed by the
patched RTLS lockfile; they are build inputs for the Python product backend,
not runtime dependencies of the `python-build` tool or registry services.

| Package | Version | License expression |
| --- | --- | --- |
| `rustls-webpki` (locally adapted verified-path API) | 0.103.17 | ISC |
| `rustls` (session metadata accessors) | 0.23.46 | Apache-2.0 OR ISC OR MIT |
| `x509-parser` | 0.16.0 | MIT OR Apache-2.0 |
| `ring` (WASI-only Rustls provider) | 0.17.14 | Apache-2.0 AND ISC |
| RTLS source (`backend/vendor/rtls/`, commit `302423b49e494863d07630d50b15a9488ec85ef7`) | 2026.10.3 | MIT |
| `pyo3` (upgrade, ABI3-py315) | 0.30.1 | MIT OR Apache-2.0 |
| `rustls-graviola` | 0.4.0 | Apache-2.0 OR ISC OR MIT-0 |
| `graviola` | 0.4.5 | Apache-2.0 OR ISC OR MIT-0 |
| `getrandom` | 0.4.3 | MIT OR Apache-2.0 |
| `r-efi` | 6.0.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later |
| `block-buffer` | 0.12.1 | MIT OR Apache-2.0 |
| `cpufeatures` | 0.3.1 | MIT OR Apache-2.0 |
| `crypto-common` | 0.2.2 | MIT OR Apache-2.0 |
| `digest` | 0.11.3 | MIT OR Apache-2.0 |
| `hybrid-array` | 0.4.15 | MIT OR Apache-2.0 |

`rustls-graviola` and `graviola` are from the Laputa-owned fork at revision
[`000c6abf156da0b5cd6e56349e9f505b0035dc71`](https://github.com/laputa-systems/graviola/tree/000c6abf156da0b5cd6e56349e9f505b0035dc71).
The fork's root `LICENSE` carries the declared license expression for both
packages. The lockfile also removes the AWS-LC
native build dependencies. `r-efi` is recorded by Cargo for `getrandom`'s
target support, but is absent from all three filtered product-target graphs.
The PyO3 upgrade also moves `cc` to 1.10.0 and
`find-msvc-tools` to 0.1.15; both remain MIT OR Apache-2.0. Exact registry
checksums remain in the complete lock update in
[`rtls-graviola.patch`](rtls-graviola.patch). The separate
[`rtls-pyo3-0.30.patch`](rtls-pyo3-0.30.patch) updates the manifest and ABI metadata.

The no-`_ssl` contract harness uses certificate and key fixtures from the
CPython 3.15.1 `Lib/test/certdata` directory, including its PSF-licensed test
CA key to generate a local expired leaf. These files are not copied into this
repository or the product.

`prepare_webpki.py` pins the original rustls-webpki 0.103.17 crate archive by
SHA-256. `webpki-policy.patch` adapts path-length counting and exposes existing
DNS validation to the policy layer. The extracted source retains its ISC
license notices. The CPython protocol-message enums in `ssl_metadata.py` are
covered by the Python Software Foundation license.

The TLS backend uses Graviola's typed SHA1 context and verification-only
RSA/SHA1 primitive for historical root self-signatures during implicit-anchor
classification. The x509-parser `verify` feature and the direct `sha1` dependency
are not enabled. SHA1 remains unavailable for leaf, intermediate, and TLS
signature verification. Ring remains in the shared lock only for the WASI Rustls
provider; it is not used for this root classification.

The modern private-key policy removes the direct `md-5`, `des`, `aes`, `cbc`,
`cipher`, and `base64ct` dependencies and the PKCS#8 `3des` feature. The
`md-5` 0.10.6 and `des` 0.8.1 packages leave the resolved TLS dependency
closure. AES, CBC, cipher, and base64ct remain transitive dependencies of
modern PKCS#8 parsing and PBES2 encryption. No package versions or new
licenses are added by this removal. The separate hashing backend and
trusted-root SHA1 classification use the same owned Graviola implementation.

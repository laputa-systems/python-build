# Generic Linux amd64 benchmark environment. Interpreters, locked dependency
# prefixes, and wheelhouses arrive as read-only runtime mounts; no baseline or
# candidate is part of the image.
FROM oci.17166969.xyz/fleet/alpine@sha256:2d75a80170d9754876d0afe00242df944d95f78d69098c39b1651fcb5aa789c4
ADD --checksum=sha256:720a05ea4b6dbac75d19bb8fd9540e5083a429f0023aeb2bb08f19f97a1eb8dd https://mirror.17166969.xyz/current/alpine/keys/stuff-078fd572.rsa.pub /etc/apk/keys/stuff-078fd572.rsa.pub

RUN apk add --no-cache --repository=https://mirror.17166969.xyz/current/alpine/v3.24/main --repository=https://mirror.17166969.xyz/current/alpine/v3.24/community \
      bash=5.3.9-r1 \
      coreutils=9.11-r0 \
      libstdc++=15.2.0-r5 \
      perf=7.1.5-r0 \
      procps-ng=4.0.6-r0 \
      python3=3.14.10-r2 \
      tar=1.35-r5 \
    && [ "$(uname -m)" = "x86_64" ] \
    || (echo "benchmark image is Linux amd64 only" >&2; exit 1)

ENV PYTHONHASHSEED=0 \
    PYTHONNOUSERSITE=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

WORKDIR /workspace

# The controller bind-mounts benchmark code, inputs, and artifacts at runtime.
# docker run replaces CMD with the command supplied by the caller.
CMD ["python3", "/workspace/benchmarks/bench.py", "--help"]

FROM ubuntu@sha256:73b999393d07f2bf65a40373778a44dc9a6d54ad7718d29247d8ff9413c4d6a8
COPY linux-toolchain.lock.json /tmp/lane-lock.json
# git is the owned static musl release; apt supplies the rest of the lane's pinned packages.
COPY --from=oci.17166969.xyz/owned-tools@sha256:eec462469e1c37ed397ef3aab7a8e4fbcff940729e31b948ff7efdcc89118ba2 /opt/laputa/git /opt/laputa/git
ENV PATH=$PATH:/opt/laputa/git/bin
RUN apt-get update && apt-get install -y --no-install-recommends python3 ca-certificates && \
    python3 -c 'import json; print("\n".join(json.load(open("/tmp/lane-lock.json"))["system_packages"]))' >/tmp/pins && \
    xargs apt-get install -y --no-install-recommends curl tar xz-utils util-linux procps time dpkg-dev make=4.3-4.1build2 pkgconf=1.8.1-2build1 </tmp/pins && \
    rm -rf /var/lib/apt/lists/* /tmp/pins /tmp/lane-lock.json

#!/usr/bin/env bash
# Run in a freshly extracted directory on Linux amd64.
set -euo pipefail
cd "$(dirname "$0")"
base=$PWD
mkdir -p engine/{libs,downloads} build/{bin,downloads,images}
get() {
  local sum="$1" target="$2" source="$3"
  if [[ ! -s "$target" ]]; then curl --fail --location --retry 2 -o "$target" "$source"; fi
  printf '%s  %s\n' "$sum" "$target" | sha256sum --check -
}
cd build
get 4fa4f869b0f7fc6bb1eb2660e74657fbf04cdd290b5aef905585c86051b34d43 downloads/go.tar.gz https://go.dev/dl/go1.22.12.linux-amd64.tar.gz
get c14340087103ba9dadf61d45acd20675490fd0ccbd56ac7901fc1b502137f44b downloads/crane.tar.gz https://github.com/google/go-containerregistry/releases/download/v0.20.2/go-containerregistry_Linux_x86_64.tar.gz
get f0577a2581fbf090716d8bd57f14d0b25a25eba6c87c3a8c252ddbf1a6bd0470 downloads/registry.deb https://deb.debian.org/debian/pool/main/d/docker-registry/docker-registry_2.8.3+ds1-2+b8_amd64.deb
tar -xzf downloads/go.tar.gz
tar -xzf downloads/crane.tar.gz -C bin crane
dpkg-deb -x downloads/registry.deb dist
cp dist/usr/bin/docker-registry bin/
if [[ ! -s images/base-rootfs.tar ]]; then
  bin/crane export alpine@sha256:b58899f069c47216f6002a6850143dc6fae0d35eb8b0df9300bbe6327b9c2171 images/base-rootfs.tar
fi
echo 'a086806ed718668f800ecc28847b436798072fb350aacfa8c520f78940c4839f  images/base-rootfs.tar' | sha256sum --check -
source env.sh
cd "$base/engine"
get a9cede81aa3337f310132c2c920dba2edc8d29b7d97065b63ba41cf47ae1ca4f downloads/docker.tgz https://download.docker.com/linux/static/stable/x86_64/docker-26.1.4.tgz
tar -xzf downloads/docker.tgz
mapfile -t debs < <(awk '/^Package: / {print $2}' Packages)
python3 fetch.py "${debs[@]}"
for lib in capstone pmem fdt slirp vdeplug aio uring ndctl daxctl execs; do
  cp -a usrroot/usr/lib/x86_64-linux-gnu/lib"$lib".so* libs/
done
LD_LIBRARY_PATH=$PWD/libs usrroot/usr/bin/qemu-system-x86_64 -version
cd "$base"
ref=7f7b8b7dfc826d25de26e27e2f0975a86629936c
if [[ ! -d repo ]]; then
  git clone --no-checkout https://github.com/aCuttlefish/OJ.git repo
  git -C repo checkout --detach "$ref"
fi
(cd repo && find services/problem-submission -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) > build/input.sha256
cmp evidence/source.sha256 build/input.sha256
cmp repo/services/problem-submission/Dockerfile evidence/Dockerfile.original
(cd repo/services/problem-submission && go mod download)
echo 'Ready. Run: bash engine/record.sh'

#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p root/{bin,sbin,usr/bin,usr/sbin,lib64,lib/x86_64-linux-gnu,proc,sys,dev,run,tmp,root,var,app,etc}
cp usrroot/usr/bin/busybox root/bin/
ln -sf busybox root/bin/sh
cp docker/{containerd,containerd-shim-runc-v2,docker,docker-init,docker-proxy,dockerd,runc} root/bin/
cp usrroot/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 root/lib64/
cp usrroot/usr/lib/x86_64-linux-gnu/libc.so.6 root/lib/x86_64-linux-gnu/
cp ../build/bin/docker-registry root/bin/
cp ../build/images/base-rootfs.tar root/app/alpine-rootfs.tar
cp problem-submission root/app/
cp Dockerfile.offline root/app/
cp init root/init
cp guest-init root/guest-init
chmod +x root/guest-init
cp experiment.sh root/
cp ../build/registry.yml root/
chmod +x root/init root/experiment.sh
(cd root; find . -print0 | ../usrroot/usr/bin/cpio -o --null --owner=0:0 --format=newc --quiet) > initrd.cpio
export LD_LIBRARY_PATH="$PWD/libs"
exec usrroot/usr/bin/qemu-system-x86_64 -accel tcg -cpu max -machine pc -smp 2 -m 2200 \
    -nic none -vga none -display none -serial stdio -monitor none -no-reboot \
    -L "$PWD/usrroot/usr/share/qemu" -bios "$PWD/usrroot/usr/share/seabios/bios-256k.bin" \
    -kernel usrroot/boot/vmlinuz-* -initrd "$PWD/initrd.cpio" \
    -append 'console=ttyS0,115200 rdinit=/init quiet loglevel=3 panic=-1'

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Factory image: 32 MiB MX25L25635E, boot ROM header at offset zero."""
import pathlib
import subprocess
import sys
import tempfile

SIZE = 0x2000000
BOOT = (0x120000, 0x600000)
ROOT = (0x720000, 0x800000)
USER = (0xF20000, SIZE - 0xF20000)


def build(output, uboot, kernel, rootfs, mkfs, mcopy):
    uboot = pathlib.Path(uboot).read_bytes()
    kernel = pathlib.Path(kernel)
    rootfs = pathlib.Path(rootfs).read_bytes()
    if uboot[4:12] != b'eGON.BT0' or len(uboot) > 0x100000:
        raise ValueError('invalid or oversized U-Boot/SPL (maximum 1 MiB)')
    # Leave sufficient space for OpenWrt to create its JFFS2 overlay.
    if rootfs[:4] != b'hsqs' or len(rootfs) > ROOT[1] - 0x100000:
        raise ValueError('rootfs must be SquashFS with >=1 MiB overlay space')
    if kernel.stat().st_size > BOOT[1] - 0x10000:
        raise ValueError('kernel FIT does not fit BOOT')
    image = bytearray(b'\xff' * SIZE)
    image[:len(uboot)] = uboot
    image[ROOT[0]:ROOT[0] + len(rootfs)] = rootfs
    with tempfile.TemporaryDirectory(prefix='lichee-nor-') as tmp:
        for label, (offset, length) in [('BOOT', BOOT), ('USERDATA', USER)]:
            fat = pathlib.Path(tmp) / label
            # FAT16 superfloppy: each USB LUN presents one complete FAT volume.
            subprocess.run([mkfs, '-C', '-F', '16', '-s', '1', '-n', label,
                            str(fat), str(length // 1024)], check=True)
            if label == 'BOOT':
                subprocess.run([mcopy, '-i', str(fat), str(kernel), '::uImage'], check=True)
            blob = fat.read_bytes()
            if len(blob) != length:
                raise ValueError('unexpected FAT image size')
            image[offset:offset + length] = blob
    pathlib.Path(output).write_bytes(image)


if __name__ == '__main__':
    if len(sys.argv) != 7:
        sys.exit('usage: gen_lichee_nor.py OUTPUT UBOOT FIT ROOTFS MKFS_FAT MCOPY')
    build(*sys.argv[1:])

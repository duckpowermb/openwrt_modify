#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect a LicheePi NOR factory image without mounting or modifying it."""
import gzip
import hashlib
import pathlib
import struct
import sys
import zlib


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fdt(blob):
    magic, total, blocks, strings = struct.unpack_from('>4I', blob)
    require(magic == 0xD00DFEED and total <= len(blob), 'invalid FDT/FIT header')
    props, stack, pos = {}, [], blocks
    while True:
        token, = struct.unpack_from('>I', blob, pos)
        pos += 4
        if token == 1:
            end = blob.index(b'\0', pos)
            stack.append(blob[pos:end].decode())
            pos = (end + 4) & ~3
        elif token == 2:
            stack.pop()
        elif token == 3:
            length, nameoff = struct.unpack_from('>2I', blob, pos)
            pos += 8
            end = blob.index(b'\0', strings + nameoff)
            name = blob[strings + nameoff:end].decode()
            props[('/'.join(stack), name)] = blob[pos:pos + length]
            pos = (pos + length + 3) & ~3
        elif token == 9:
            break
        else:
            require(token == 4, 'invalid FDT token')
    return props


def fat16(blob, label, filename=None):
    sector, cluster, reserved, fats, entries, small, _, fat_sectors = struct.unpack_from('<HBHBHHBH', blob, 11)
    total = small or struct.unpack_from('<I', blob, 32)[0]
    require(sector == 512 and total * sector == len(blob), f'{label}: invalid size')
    require(blob[510:512] == b'\x55\xaa', f'{label}: invalid boot signature')
    require(blob[43:54].rstrip() == label.encode(), f'{label}: label mismatch')
    root = (reserved + fats * fat_sectors) * sector
    data = root + ((entries * 32 + sector - 1) // sector) * sector
    clusters = (len(blob) - data) // (cluster * sector)
    require(4085 <= clusters < 65525, f'{label}: not FAT16')
    if filename is None:
        return None
    for pos in range(root, root + entries * 32, 32):
        entry = blob[pos:pos + 32]
        if entry[:11] != filename:
            continue
        current = struct.unpack_from('<H', entry, 26)[0]
        length = struct.unpack_from('<I', entry, 28)[0]
        parts, seen = [], set()
        while current < 0xFFF8:
            require(2 <= current < clusters + 2 and current not in seen, 'invalid FAT chain')
            seen.add(current)
            start = data + (current - 2) * cluster * sector
            parts.append(blob[start:start + cluster * sector])
            current = struct.unpack_from('<H', blob, reserved * sector + current * 2)[0]
        result = b''.join(parts)
        require(0 < length <= len(result), 'invalid FIT file length')
        return result[:length]
    raise ValueError('BOOT does not contain uImage')


def check(path):
    raw = pathlib.Path(path).read_bytes()
    blob = gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw
    require(len(blob) == 0x2000000, 'factory image must be exactly 32 MiB')
    require(blob[4:12] == b'eGON.BT0', 'missing SPL at offset zero')
    checksum, length = struct.unpack_from('<II', blob, 12)
    require(0 < length <= 0x8000 and length % 4 == 0, 'invalid SPL length')
    words = list(struct.unpack_from(f'<{length // 4}I', blob))
    words[3] = 0x5F0A6C39
    require(sum(words) & 0xFFFFFFFF == checksum, 'SPL checksum mismatch')
    header = bytearray(blob[0x8000:0x8040])
    magic, header_crc, _, payload_size, _, _, payload_crc = struct.unpack_from('>7I', header)
    require(magic == 0x27051956 and payload_size <= 0x100000 - 0x8040,
            'missing or oversized U-Boot at SPI offset 0x8000')
    header[4:8] = b'\0' * 4
    require(zlib.crc32(header) == header_crc, 'U-Boot header CRC mismatch')
    require(zlib.crc32(blob[0x8040:0x8040 + payload_size]) == payload_crc,
            'U-Boot payload CRC mismatch')
    require(blob[0x100000:0x120000] == b'\xff' * 0x20000, 'reserved area is not erased')
    require(blob[0x720000:0x720004] == b'hsqs', 'missing SquashFS rootfs')
    fit = fat16(blob[0x120000:0x720000], 'BOOT', b'UIMAGE     ')
    fat16(blob[0xF20000:], 'USERDATA')
    props = fdt(fit)
    device_tree = None
    images = {node: value for (node, key), value in props.items()
              if node.startswith('/images/') and key == 'data'}
    require(images, 'FIT has no embedded images')
    for node, data in images.items():
        hashes = [child for (child, key) in props if key == 'algo' and child.rsplit('/', 1)[0] == node]
        require(hashes, f'{node}: no integrity hash')
        for child in hashes:
            algo = props[(child, 'algo')].rstrip(b'\0').decode()
            digest = (struct.pack('>I', zlib.crc32(data)) if algo == 'crc32'
                      else hashlib.new(algo, data).digest())
            require(digest == props[(child, 'value')], f'{node}: {algo} mismatch')
        if props.get((node, 'type')) == b'flat_dt\0':
            device_tree = fdt(data)
    require(device_tree is not None, 'FIT has no device tree')
    require(device_tree[('', 'compatible')].split(b'\0')[0] == b'licheepi,licheepi-zero-dock-nor',
            'FIT contains the wrong board device tree')
    expected = {'bootloader': (0, 0x100000), 'reserved': (0x100000, 0x20000),
                'boot': (0x120000, 0x600000), 'rootfs': (0x720000, 0x800000),
                'userdata': (0xF20000, 0x10E0000)}
    actual = {value.rstrip(b'\0').decode(): struct.unpack('>II', device_tree[(node, 'reg')])
              for (node, key), value in device_tree.items()
              if key == 'label' and '/partition@' in node}
    require(actual == expected, 'kernel partition table differs from factory layout')
    print('PASS: 32 MiB, SPL checksum, U-Boot CRCs, FAT16 volumes, FIT hashes, NOR DTB, partition layout, SquashFS')
    print('Hardware boot, USB enumeration/eject and NOR electrical behaviour still require board tests.')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('usage: check-lichee-nor.py FACTORY.bin[.gz]')
    check(sys.argv[1])

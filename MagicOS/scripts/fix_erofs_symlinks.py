#!/usr/bin/env python3
"""Move EROFS symlink data rejected by the Sweet 4.14 backport into full blocks."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import stat
import struct

BLOCK_SIZE = 4096
SUPER_OFFSET = 1024
EROFS_MAGIC = 0xE0F5E1E2
PLAIN, INLINE = 0, 2
LAYOUT_MASK = 0b1110
DIR_ENTRY = struct.Struct("<QHBB")


@dataclass(frozen=True)
class Inode:
    offset: int
    format: int
    mode: int
    size: int
    block: int
    inode_size: int
    xattr_size: int

    @property
    def layout(self):
        return (self.format & LAYOUT_MASK) >> 1

    @property
    def inline_offset(self):
        return self.offset + self.inode_size + self.xattr_size

    def rejected_symlink(self):
        if not stat.S_ISLNK(self.mode) or self.layout != INLINE or self.size >= BLOCK_SIZE:
            return False
        page_offset = self.offset % BLOCK_SIZE + self.inode_size
        if page_offset > BLOCK_SIZE:
            page_offset -= BLOCK_SIZE
        return page_offset + self.xattr_size + self.size > BLOCK_SIZE


def crc32c(data):
    checksum = 0xFFFFFFFF
    for byte in data:
        checksum ^= byte
        for _ in range(8):
            checksum = (checksum >> 1) ^ (0x82F63B78 if checksum & 1 else 0)
    return checksum


class Image:
    def __init__(self, stream):
        self.stream = stream
        header = self.read(SUPER_OFFSET, 128)
        magic, _, self.features, block_bits, slots, self.root, self.count = (
            struct.unpack_from("<IIIBBHQ", header)
        )
        if magic != EROFS_MAGIC or block_bits != 12 or slots:
            raise ValueError("Expected a 4 KiB EROFS image with a legacy superblock")
        self.blocks, self.metadata_block = struct.unpack_from("<II", header, 36)
        if self.blocks * BLOCK_SIZE != stream.seek(0, 2):
            raise ValueError("EROFS block count differs from the image length")
        if self.features & 1:
            superblock = bytearray(self.read(SUPER_OFFSET, BLOCK_SIZE - SUPER_OFFSET))
            stored, = struct.unpack_from("<I", superblock, 4)
            struct.pack_into("<I", superblock, 4, 0)
            if crc32c(superblock) != stored:
                raise ValueError("Invalid EROFS superblock checksum")

    def read(self, offset, size):
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise ValueError(f"Truncated EROFS data at byte {offset}")
        return data

    def write(self, offset, data):
        self.stream.seek(offset)
        self.stream.write(data)

    def inode(self, number):
        offset = self.metadata_block * BLOCK_SIZE + number * 32
        header = self.read(offset, 32)
        format, count, mode = struct.unpack_from("<HHH", header)
        extended = format & 1
        size, = struct.unpack_from("<Q" if extended else "<I", header, 8)
        block, = struct.unpack_from("<I", header, 16)
        xattrs = 12 + (count - 1) * 4 if count else 0
        return Inode(offset, format, mode, size, block, 64 if extended else 32, xattrs)

    def children(self, inode):
        if inode.layout not in (PLAIN, INLINE):
            raise ValueError(f"Unsupported directory layout {inode.layout}")
        for offset in range(0, inode.size, BLOCK_SIZE):
            length = min(inode.size - offset, BLOCK_SIZE)
            address = inode.block * BLOCK_SIZE + offset
            if inode.layout == INLINE and length < BLOCK_SIZE:
                address = inode.inline_offset
            data = self.read(address, length)
            _, end, _, _ = DIR_ENTRY.unpack_from(data)
            if end % DIR_ENTRY.size or not DIR_ENTRY.size <= end <= length:
                raise ValueError(f"Invalid EROFS directory at byte {address}")
            entries = list(DIR_ENTRY.iter_unpack(data[:end]))
            for index, (number, start, _, _) in enumerate(entries):
                next_start = entries[index + 1][1] if index + 1 < len(entries) else length
                if not end <= start < next_start <= length:
                    raise ValueError(f"Invalid EROFS directory name at byte {address}")
                name = data[start:next_start].rstrip(b"\0")
                if name not in (b".", b".."):
                    yield name.decode(errors="surrogateescape"), number

    def fix(self, incremental=False):
        pending = [("", self.root)]
        seen = set()
        rejected = []
        while pending:
            path, number = pending.pop()
            if number in seen:
                continue
            seen.add(number)
            inode = self.inode(number)
            if stat.S_ISDIR(inode.mode):
                pending.extend((f"{path}/{name}", child) for name, child in self.children(inode))
            elif inode.rejected_symlink():
                target = self.read(inode.inline_offset, inode.size)
                rejected.append((path, inode, target))
        # Incremental EROFS builds retain old, unreachable inodes in the total.
        if len(seen) > self.count or (not incremental and len(seen) != self.count):
            raise ValueError(f"Inspected {len(seen)} inodes, expected {self.count}")
        if not rejected:
            return 0

        for path, inode, target in rejected:
            print(f"Moving {path} symlink target to block {self.blocks}", flush=True)
            self.store_flat(inode, target)
        self.update_superblock()
        return len(rejected)

    def store_flat(self, inode, data):
        address = self.blocks
        padding = (-len(data)) % BLOCK_SIZE
        self.write(address * BLOCK_SIZE, data + bytes(padding))
        self.write(inode.offset, struct.pack("<H", inode.format & ~LAYOUT_MASK))
        size_format = "<Q" if inode.format & 1 else "<I"
        self.write(inode.offset + 8, struct.pack(size_format, len(data)))
        self.write(inode.offset + 16, struct.pack("<I", address))
        self.blocks += (len(data) + padding) // BLOCK_SIZE

    def update_superblock(self):
        self.write(SUPER_OFFSET + 36, struct.pack("<I", self.blocks))
        if self.features & 1:
            self.write(SUPER_OFFSET + 4, bytes(4))
            checksum = crc32c(self.read(SUPER_OFFSET, BLOCK_SIZE - SUPER_OFFSET))
            self.write(SUPER_OFFSET + 4, struct.pack("<I", checksum))

    def replace_regular_file(self, path, data):
        inode = self.inode(self.root)
        for component in path.strip("/").split("/"):
            if not stat.S_ISDIR(inode.mode):
                raise ValueError(f"{path} crosses a non-directory")
            matches = [number for name, number in self.children(inode) if name == component]
            if len(matches) != 1:
                raise ValueError(f"Could not locate {path}")
            inode = self.inode(matches[0])
        if not stat.S_ISREG(inode.mode) or not data:
            raise ValueError(f"Expected a nonempty regular file replacement for {path}")
        self.store_flat(inode, data)
        self.update_superblock()


def fix_legacy_symlinks(path, incremental=False):
    with path.open("r+b") as stream:
        count = Image(stream).fix(incremental=incremental)
    print(f"Moved {count} EROFS symlinks for the Sweet kernel.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Writable staging image to repair in place")
    fix_legacy_symlinks(parser.parse_args().image)

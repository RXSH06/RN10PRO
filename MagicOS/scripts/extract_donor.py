#!/usr/bin/env python3
"""Extract the MagicOS system image with ZIP CRC and length verification."""

import argparse
from pathlib import Path
import os
import tempfile
from zipfile import ZipFile

BLOCK_SIZE = 1024 * 1024
ZERO_BLOCK = bytes(BLOCK_SIZE)


class RecoveredArchive:
    """Supply a replacement range while leaving the downloaded ZIP intact."""

    def __init__(self, archive, replacement, start, size):
        self.archive = archive
        self.replacement = replacement
        self.start = start
        self.end = start + size

    def tell(self):
        return self.archive.tell()

    def seek(self, offset, whence=os.SEEK_SET):
        return self.archive.seek(offset, whence)

    def seekable(self):
        return True

    def read(self, size=-1):
        offset = self.tell()
        if offset >= self.end or 0 <= size <= self.start - offset:
            return self.archive.read(size)
        before = self.archive.read(max(0, self.start - offset))
        offset += len(before)
        count = self.end - offset
        if size >= 0:
            count = min(count, size - len(before))
        self.replacement.seek(offset - self.start)
        data = self.replacement.read(count)
        if len(data) != count:
            raise OSError("The reference range ended early")
        self.archive.seek(count, os.SEEK_CUR)
        after = self.archive.read(-1 if size < 0 else size - len(before) - count)
        return before + data + after


def extract(archive, output):
    with ZipFile(archive) as donor, tempfile.NamedTemporaryFile(
        prefix=".system-", dir=output.parent, delete=False
    ) as image:
        temporary = Path(image.name)
        try:
            size = donor.getinfo("system.img").file_size
            position = 0
            with donor.open("system.img") as source:
                while block := source.read(BLOCK_SIZE):
                    if block == ZERO_BLOCK:
                        image.seek(BLOCK_SIZE, os.SEEK_CUR)
                    else:
                        image.write(block)
                    position += len(block)
                    if position % (1024 * BLOCK_SIZE) == 0:
                        print(f"{position // (1024 * BLOCK_SIZE)} GiB extracted", flush=True)
            if position != size:
                raise ValueError(f"Expected {size:,} bytes, got {position:,}")
            image.truncate(size)
            image.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"ZIP CRC passed. Extracted {size:,} bytes to {output}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replacement-range", type=Path)
    parser.add_argument("--offset", type=int)
    args = parser.parse_args()
    if args.archive.resolve() == args.output.resolve():
        parser.error("choose an output path distinct from the archive")
    if (args.replacement_range is None) != (args.offset is None):
        parser.error("--replacement-range and --offset are used together")
    with args.archive.open("rb") as original:
        if args.replacement_range:
            size = args.replacement_range.stat().st_size
            if args.offset < 0 or size == 0 or args.offset + size > args.archive.stat().st_size:
                parser.error("replacement range must be inside the ZIP")
            with args.replacement_range.open("rb") as reference:
                extract(RecoveredArchive(original, reference, args.offset, size), args.output)
        else:
            extract(original, args.output)


if __name__ == "__main__":
    main()

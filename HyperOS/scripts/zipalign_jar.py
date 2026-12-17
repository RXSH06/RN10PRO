#!/usr/bin/env python3
"""
zipalign for jars/apks without the SDK: rewrite a zip so every STORED entry's
data starts on a 4-byte boundary (ART can then mmap classes*.dex directly
instead of copying them into anonymous RAM in every process).

Padding uses the Android alignment extra field (0xD935), same as zipalign -p.
Entry order, names, timestamps, compression and bytes are preserved.

usage: zipalign_jar.py IN.jar OUT.jar      (IN and OUT may be the same file)
       zipalign_jar.py --check FILE.jar
"""
import os
import struct
import sys
import tempfile
import zipfile

ALIGN = 4
EXTRA_ID = 0xD935


def strip_align_extra(extra: bytes) -> bytes:
    out, i = b"", 0
    while i + 4 <= len(extra):
        hid, size = struct.unpack_from("<HH", extra, i)
        if hid != EXTRA_ID:
            out += extra[i:i + 4 + size]
        i += 4 + size
    return out


def data_offsets(path):
    """Yield (name, compress_type, data_offset) from the actual local headers."""
    with zipfile.ZipFile(path) as zf, open(path, "rb") as f:
        for zi in zf.infolist():
            f.seek(zi.header_offset)
            hdr = f.read(30)
            n, e = struct.unpack_from("<HH", hdr, 26)
            yield zi.filename, zi.compress_type, zi.header_offset + 30 + n + e


def check(path):
    bad = [(n, off) for n, ct, off in data_offsets(path)
           if ct == zipfile.ZIP_STORED and off % ALIGN]
    return bad


def align(src, dst):
    with zipfile.ZipFile(src) as zin:
        entries = [(zi, zin.read(zi)) for zi in zin.infolist()]
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dst)), suffix=".tmp")
    os.close(fd)
    with zipfile.ZipFile(tmp, "w") as zout:
        for zi, data in entries:
            ni = zipfile.ZipInfo(zi.filename, date_time=zi.date_time)
            ni.compress_type = zi.compress_type
            ni.external_attr = zi.external_attr
            ni.create_system = zi.create_system
            ni.comment = zi.comment
            base_extra = strip_align_extra(zi.extra)
            if ni.compress_type == zipfile.ZIP_STORED:
                pos = zout.fp.tell()
                fixed = 30 + len(ni.filename.encode("utf-8")) + len(base_extra) + 6
                pad = (-(pos + fixed)) % ALIGN
                ni.extra = base_extra + struct.pack("<HHH", EXTRA_ID, 2 + pad, ALIGN) + b"\0" * pad
            else:
                ni.extra = base_extra
            zout.writestr(ni, data)
    # verify before replacing
    with zipfile.ZipFile(tmp) as zt:
        if zt.testzip() is not None:
            os.unlink(tmp)
            sys.exit("CRC error after align")
        for zi, data in entries:
            if zt.read(zi.filename) != data:
                os.unlink(tmp)
                sys.exit(f"content mismatch: {zi.filename}")
    bad = check(tmp)
    if bad:
        os.unlink(tmp)
        sys.exit(f"still unaligned: {bad[:5]}")
    os.replace(tmp, dst)
    os.chmod(dst, 0o644)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        b = check(sys.argv[2])
        print("aligned" if not b else f"UNALIGNED ({len(b)}): " + ", ".join(n for n, _ in b[:8]))
        sys.exit(1 if b else 0)
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    align(sys.argv[1], sys.argv[2])
    print(f"aligned -> {sys.argv[2]}")

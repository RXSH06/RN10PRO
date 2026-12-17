#!/usr/bin/env python3
"""Repack a system APK with replaced/added entries while keeping its original
APK Signing Block (v2/v3).

Android does not check content digests for APKs on system partitions
(ParsingPackageUtils: "systemDir APKs are already trusted, save time by not
verifying" -> unsafeGetCertsWithoutVerification), so a platform-signed app can
be modified this way and keep its identity/permissions. Only use it for APKs
that live on /system, /system_ext, /product, /odm, /vendor (or a Magisk overlay
of those paths). The result would NOT install via `pm install`.

usage: repack_apk_keep_sig.py IN.apk OUT.apk [--set NAME=FILE ...]
  --set replaces entry NAME (keeping its compression method) or adds it
  (deflated) when it does not exist.
"""
import struct
import sys
import zlib


def deflate(data):
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    sets = {}
    args = sys.argv[3:]
    while args:
        if args[0] != "--set" or len(args) < 2 or "=" not in args[1]:
            sys.exit(__doc__)
        name, path = args[1].split("=", 1)
        sets[name] = open(path, "rb").read()
        args = args[2:]

    d = open(src, "rb").read()
    e = d.rfind(b"PK\x05\x06")
    n_total, cd_size, cd_off = struct.unpack("<HII", d[e + 10:e + 20])
    if d[cd_off - 16:cd_off] != b"APK Sig Block 42":
        sys.exit("no APK Signing Block found before central directory")
    sb_size = struct.unpack("<Q", d[cd_off - 24:cd_off - 16])[0]
    sig_block = d[cd_off - sb_size - 8:cd_off]
    assert struct.unpack("<Q", sig_block[:8])[0] == sb_size

    # parse central directory
    entries = []
    p = cd_off
    for _ in range(n_total):
        assert d[p:p + 4] == b"PK\x01\x02"
        nlen, elen, clen = struct.unpack("<HHH", d[p + 28:p + 34])
        hdr = bytearray(d[p:p + 46 + nlen + elen + clen])
        name = bytes(hdr[46:46 + nlen]).decode("utf-8")
        entries.append((name, hdr))
        p += len(hdr)

    out = bytearray()
    new_cd = bytearray()
    seen = set()

    def write_entry(name, cd, method, crc, csize, usize, data):
        flags = struct.unpack("<H", cd[8:10])[0] & ~0x8
        vneed = struct.unpack("<H", cd[6:8])[0]
        mtime, mdate = struct.unpack("<HH", cd[12:16])
        nb = name.encode("utf-8")
        extra = b""
        if method == 0:
            align = 4096 if name.endswith(".so") else 4
            pad = (-(len(out) + 30 + len(nb))) % align
            extra = b"\x00" * pad
        local_off = len(out)
        out.extend(struct.pack("<IHHHHHIIIHH", 0x04034B50, vneed, flags, method, mtime, mdate,
                               crc, csize, usize, len(nb), len(extra)))
        out.extend(nb + extra + data)
        cd = bytearray(cd)
        struct.pack_into("<H", cd, 8, flags)
        struct.pack_into("<H", cd, 10, method)
        struct.pack_into("<III", cd, 16, crc, csize, usize)
        struct.pack_into("<I", cd, 42, local_off)
        new_cd.extend(cd)

    for name, cd in entries:
        method = struct.unpack("<H", cd[10:12])[0]
        crc, csize, usize = struct.unpack("<III", cd[16:28])
        loff = struct.unpack("<I", cd[42:46])[0]
        lnlen, lelen = struct.unpack("<HH", d[loff + 26:loff + 30])
        ds = loff + 30 + lnlen + lelen
        data = d[ds:ds + csize]
        if name in sets:
            raw = sets[name]
            seen.add(name)
            crc, usize = zlib.crc32(raw) & 0xFFFFFFFF, len(raw)
            data = deflate(raw) if method == 8 else raw
            csize = len(data)
        write_entry(name, cd, method, crc, csize, usize, data)

    for name, raw in sets.items():
        if name in seen:
            continue
        nb = name.encode("utf-8")
        cd = bytearray(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0x800, 8, 0, 0x21,
                                   0, 0, 0, len(nb), 0, 0, 0, 0, 0, 0) + nb)
        data = deflate(raw)
        write_entry(name, cd, 8, zlib.crc32(raw) & 0xFFFFFFFF, len(data), len(raw), data)
        n_total += 1

    out.extend(sig_block)
    new_cd_off = len(out)
    out.extend(new_cd)
    eocd = bytearray(d[e:])
    struct.pack_into("<HHII", eocd, 8, n_total, n_total, len(new_cd), new_cd_off)
    out.extend(eocd)
    open(dst, "wb").write(out)
    print(f"{dst}: {n_total} entries, {len(out)} bytes, signing block kept ({sb_size + 8} bytes)")


if __name__ == "__main__":
    main()

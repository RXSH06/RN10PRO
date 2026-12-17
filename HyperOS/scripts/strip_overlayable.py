#!/usr/bin/env python3
"""Remove <overlayable> declarations (RES_TABLE_OVERLAYABLE_TYPE chunks) from a resources.arsc.

A target that declares any overlayable resources only lets non-same-signature overlays
change the resources listed there. Without the declaration, preinstalled (system-partition)
overlays may overlay any resource, which is what static translation overlays need.

usage: strip_overlayable.py IN.arsc OUT.arsc
"""
import struct
import sys

RES_TABLE_TYPE, RES_TABLE_PACKAGE_TYPE = 0x0002, 0x0200
RES_TABLE_OVERLAYABLE_TYPE = 0x0204


def main():
    d = bytearray(open(sys.argv[1], "rb").read())
    t, hs, size = struct.unpack_from("<HHI", d, 0)
    assert t == RES_TABLE_TYPE and size == len(d), "not a resources.arsc"
    out = bytearray(d[:hs])
    pos, removed = hs, 0
    while pos < size:
        ct, chs, csz = struct.unpack_from("<HHI", d, pos)
        chunk = d[pos:pos + csz]
        if ct == RES_TABLE_PACKAGE_TYPE:
            pkg = bytearray(chunk[:chs])
            p = chs
            while p < csz:
                st, shs, ssz = struct.unpack_from("<HHI", chunk, p)
                if st == RES_TABLE_OVERLAYABLE_TYPE:
                    removed += 1
                else:
                    pkg += chunk[p:p + ssz]
                p += ssz
            struct.pack_into("<I", pkg, 4, len(pkg))
            # typeStrings/keyStrings offsets are relative to the package start and come
            # before any overlayable chunk, so they stay valid.
            chunk = pkg
        out += chunk
        pos += csz
    struct.pack_into("<I", out, 4, len(out))
    open(sys.argv[2], "wb").write(out)
    print(f"removed {removed} overlayable chunk(s); {len(d)} -> {len(out)} bytes")


if __name__ == "__main__":
    main()

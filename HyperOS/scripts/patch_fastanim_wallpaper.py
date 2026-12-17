#!/usr/bin/env python3
"""
Keep HyperOS's wallpaper zoom animation when the launcher animation rate is
"fast" (system/miui_home_animation_rate=2).

In miui-services.jar, WallpaperControllerImpl.startWallpaperAnimation() does:

    if (mIsFastAnim) { Slog.w(TAG, "startWallpaperAnimation fail. because in FastAnim Mode"); return; }

so "fast" mode silently drops the wallpaper zoom that the launcher still
requests (with spring parameters matched to its fast profile). This patch turns
that branch into an unconditional jump past the early return:

    if-eqz v0, +9   (38 00 09 00)   ->   goto/16 +9   (29 00 09 00)

Only those 4 bytes change; dex adler32 checksum and SHA-1 signature are fixed.
The instruction is located by its unique neighbourhood (iget-boolean of the
field + the log string that follows), not by a hard-coded offset.

usage: patch_fastanim_wallpaper.py miui-services.jar OUT.jar
"""
import hashlib
import struct
import sys
import zipfile
import zlib

LOG = b"startWallpaperAnimation fail. because in FastAnim Mode"


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def string_index(dex, s):
    size, off = u32(dex, 0x38), u32(dex, 0x3C)
    for i in range(size):
        data_off = u32(dex, off + 4 * i)
        p = data_off
        while dex[p] & 0x80:      # skip uleb128 utf16 length
            p += 1
        p += 1
        end = dex.index(b"\0", p)
        if dex[p:end] == s:
            return i
    return None


def patch_dex(dex: bytearray) -> int:
    sidx = string_index(dex, LOG)
    if sidx is None:
        raise SystemExit("log string not found - unexpected miui-services build")
    # const-string/jumbo v0, string@sidx  ->  1b 00 <u32 sidx>
    jumbo = b"\x1b\x00" + struct.pack("<I", sidx)
    hits = []
    start = 0
    while True:
        p = dex.find(jumbo, start)
        if p < 0:
            break
        # expected layout:  55 ?? <field u16>  38 00 09 00  1b 00 <sidx>
        br = p - 4
        if dex[br:br + 4] == b"\x38\x00\x09\x00" and dex[br - 4] == 0x55:
            hits.append(br)
        elif dex[br:br + 4] == b"\x29\x00\x09\x00" and dex[br - 4] == 0x55:
            raise SystemExit("already patched")
        start = p + 1
    if len(hits) != 1:
        raise SystemExit(f"expected exactly 1 patch site, found {len(hits)}")
    off = hits[0]
    dex[off] = 0x29                      # goto/16, same +9 code-unit offset
    dex[12:32] = hashlib.sha1(dex[32:]).digest()
    struct.pack_into("<I", dex, 8, zlib.adler32(bytes(dex[12:])) & 0xFFFFFFFF)
    return off


def main(src, dst):
    with zipfile.ZipFile(src) as z:
        entries = [(zi, z.read(zi)) for zi in z.infolist()]
    patched = 0
    out = []
    for zi, data in entries:
        if zi.filename.startswith("classes") and zi.filename.endswith(".dex") and LOG in data:
            d = bytearray(data)
            off = patch_dex(d)
            print(f"patched {zi.filename} at file offset 0x{off:x}")
            data = bytes(d)
            patched += 1
        out.append((zi, data))
    if patched != 1:
        raise SystemExit(f"expected 1 dex to patch, patched {patched}")
    with zipfile.ZipFile(dst, "w") as z:
        for zi, data in out:
            ni = zipfile.ZipInfo(zi.filename, date_time=zi.date_time)
            ni.compress_type = zi.compress_type
            ni.external_attr = zi.external_attr
            z.writestr(ni, data)
    print(f"wrote {dst} (run zipalign_jar.py on it before use)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

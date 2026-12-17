#!/usr/bin/env python3
"""
Patch framework.jar classes3.dex to make Build.isBuildConsistent() permanently return true.
This eliminates "There's an internal problem with your device. Contact your manufacturer for details."
"""
import zipfile
import shutil
import hashlib
import zlib
import struct
from pathlib import Path

def patch_classes3_dex(dex_bytes: bytearray) -> bytearray:
    # 1. Target: Build.isBuildConsistent()
    already_patched = bytes([0x27, 0x00, 0x00, 0x00, 0x12, 0x10, 0x0f, 0x00, 0x12, 0x11, 0x38, 0x00, 0x03, 0x00, 0x0f, 0x01])
    pos = dex_bytes.find(already_patched)
    if pos != -1:
        print(f"Build.isBuildConsistent() is already patched at offset {pos + 4}")
    else:
        pattern = bytes([0x27, 0x00, 0x00, 0x00, 0x63, 0x00, 0x49, 0x59, 0x12, 0x11, 0x38, 0x00, 0x03, 0x00, 0x0f, 0x01])
        pos = dex_bytes.find(pattern)
        if pos != -1:
            target_offset = pos + 4
            dex_bytes[target_offset:target_offset+4] = bytes([0x12, 0x10, 0x0f, 0x00])
            print(f"Patched Build.isBuildConsistent() at offset {target_offset}")
        else:
            target_offset = 3684992
            expected_orig = bytes([0x63, 0x00, 0x49, 0x59])
            actual = dex_bytes[target_offset:target_offset+4]
            if actual == bytes([0x12, 0x10, 0x0f, 0x00]):
                print(f"Build.isBuildConsistent() already patched at direct offset {target_offset}")
            elif actual == expected_orig:
                dex_bytes[target_offset:target_offset+4] = bytes([0x12, 0x10, 0x0f, 0x00])
                print(f"Patched Build.isBuildConsistent() at direct offset {target_offset}")
            else:
                print("Warning: Could not locate Build.isBuildConsistent()")

    # Recompute SHA-1 signature (bytes 12..31, covers 32..EOF)
    new_sha1 = hashlib.sha1(dex_bytes[32:]).digest()
    dex_bytes[12:32] = new_sha1

    # Recompute Adler-32 checksum (bytes 8..11, covers 12..EOF)
    new_adler = zlib.adler32(dex_bytes[12:]) & 0xffffffff
    dex_bytes[8:12] = struct.pack('<I', new_adler)

    print(f"Patched classes3.dex: new SHA-1={new_sha1.hex()[:16]}..., new Adler32={hex(new_adler)}")
    return dex_bytes

def patch_framework_jar(input_jar: Path, output_jar: Path):
    print(f"Patching {input_jar} -> {output_jar}...")
    tmp_jar = output_jar.with_suffix(".tmp.jar")
    if tmp_jar.exists():
        tmp_jar.unlink()

    with zipfile.ZipFile(input_jar, "r") as zin, zipfile.ZipFile(tmp_jar, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            content = zin.read(item.filename)
            if item.filename == "classes3.dex":
                content = bytes(patch_classes3_dex(bytearray(content)))
            zout.writestr(item, content)

    shutil.move(tmp_jar, output_jar)
    print(f"Successfully created patched framework.jar ({output_jar.stat().st_size} bytes)")

if __name__ == "__main__":
    import sys
    in_jar = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/fw_work/framework.jar")
    out_jar = Path(sys.argv[2]) if len(sys.argv) > 2 else in_jar
    patch_framework_jar(in_jar, out_jar)


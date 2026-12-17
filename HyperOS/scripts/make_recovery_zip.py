#!/usr/bin/env python3
"""
Package the current 4_BUILT_ROM/ flash kit as a recovery-flashable zip
(TWRP / OrangeFox) and verify every image inside it against its source.

Usage: python3 scripts/make_recovery_zip.py [BUILD_TAG]   (default: super.img date, YYYYMMDD)
"""
import datetime
import hashlib
import sys
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BUILT_DIR = PROJECT_DIR / "4_BUILT_ROM"
BASE_ROM_ZIP = PROJECT_DIR / "1_INPUT_ROM" / "HOS4.0.0.9_CN_Sweet_A17-vFINAL.zip"
UPDATER_TEMPLATE = SCRIPT_DIR / "templates" / "updater-script"
IMAGES = ["boot.img", "dtbo.img", "cust.img", "vbmeta_disabled.img", "super.img"]
UPDATE_BINARY = "META-INF/com/google/android/update-binary"


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_member(zf, name):
    h = hashlib.md5()
    with zf.open(name) as f:
        for chunk in iter(lambda: f.read(16 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    for img in IMAGES:
        if not (BUILT_DIR / img).is_file():
            sys.exit(f"ERROR: {BUILT_DIR / img} missing")

    tag = sys.argv[1] if len(sys.argv) > 1 else datetime.date.fromtimestamp(
        (BUILT_DIR / "super.img").stat().st_mtime).strftime("%Y%m%d")
    out = BUILT_DIR / f"RXSH_OS_4.0_Sweet_{tag}.zip"
    tmp = out.with_suffix(".zip.part")

    with zipfile.ZipFile(BASE_ROM_ZIP) as base:
        update_binary = base.read(UPDATE_BINARY)
    updater_script = UPDATER_TEMPLATE.read_text().replace("__BUILD_TAG__", tag)

    print(f"Writing {out.name} ...")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
        zf.writestr(UPDATE_BINARY, update_binary)
        zf.writestr("META-INF/com/google/android/updater-script", updater_script)
        for img in IMAGES:
            print(f"  + images/{img}")
            zf.write(BUILT_DIR / img, f"images/{img}")

    print("Verifying ...")
    ok = True
    with zipfile.ZipFile(tmp) as zf:
        bad = zf.testzip()
        if bad:
            sys.exit(f"ERROR: CRC failure in {bad}")
        for img in IMAGES:
            same = md5_member(zf, f"images/{img}") == md5_file(BUILT_DIR / img)
            ok &= same
            print(f"  {'OK ' if same else 'BAD'} images/{img}")
    if not ok:
        tmp.unlink()
        sys.exit("ERROR: verification failed, zip discarded")

    tmp.replace(out)
    print(f"Done: {out} ({out.stat().st_size / 1024**3:.2f} GiB)")


if __name__ == "__main__":
    main()

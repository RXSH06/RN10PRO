#!/usr/bin/env python3
"""Adapt Honor preload and backlight handling to Sweet vendor."""

import argparse
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_SMALI = Path.home() / "lineage/prebuilts/extract-tools/common/smali"
RUNNABLES = (
    "ActualPreloadAppManager$LoadAllPreloadAppListRunnable",
    "FilteredPreloadAppManager$LoadFilteredPreloadRunnable",
)
REMOTE_HANDLER = re.compile(
    r"^(    \.catch )Landroid/os/RemoteException;( \{[^\n]+)$", re.MULTILINE
)


def add_missing_service_handler(path):
    source = path.read_text()
    start = source.index(".method public run()V")
    end = source.index(".end method", start)
    body = source[start:end]
    if "IHwFactoryInterface;->getService(" not in body:
        raise ValueError(f"Expected factory HIDL service lookup in {path.name}")

    def add_handler(match):
        return match[0] + "\n" + match[1] + "Ljava/util/NoSuchElementException;" + match[2]

    body, count = REMOTE_HANDLER.subn(add_handler, body)
    if count != 1:
        raise ValueError(f"Expected one RemoteException handler in {path.name}")
    path.write_text(source[:start] + body + source[end:])


def add_sweet_backlight_mapping(path):
    source = path.read_text()
    signature = ".method protected mapIntoRealBacklightLevel(FZ)F\n    .registers 6\n"
    if source.count(signature) != 1 or "0x431c0000    # 156.0f" not in source:
        raise ValueError("Unexpected Honor backlight implementation")
    # The Qualcomm HAL accepts standard ARGB in the low-precision path.
    # Honor's Xnit mapper instead assumes that those values span 0..10000.
    guard = """
    iget-boolean v0, p0, Lcom/android/server/lights/LightsService;->mIsHighPrecision:Z
    if-nez v0, :magicos_high_precision
    return p1

    :magicos_high_precision
"""
    return source.replace(signature, signature + guard)


def add_sweet_refresh_mode(source):
    start = source.index(".method public onBootPhase(I)V")
    end = source.index(".end method", start)
    boot_phase = source[start:end]
    marker = "    if-ne p1, v0, :cond_1d\n"
    if boot_phase.count(marker) != 1:
        raise ValueError("Unexpected Honor lights boot-phase handler")
    hook = "    invoke-direct {p0}, Lcom/android/server/lights/HwLightsService;->applySweetRefreshMode()V\n"
    boot_phase = boot_phase.replace(marker, marker + "\n" + hook)
    method = """

.method private applySweetRefreshMode()V
    .locals 7

    iget-object v0, p0, Lcom/android/server/lights/HwLightsService;->mContext:Landroid/content/Context;
    invoke-virtual {v0}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v0
    const-string v1, "peak_refresh_rate"
    const/high16 v2, 0x42f00000    # 120.0f
    invoke-static {v0, v1, v2}, Landroid/provider/Settings$System;->getFloat(Landroid/content/ContentResolver;Ljava/lang/String;F)F
    move-result v0
    cmpg-float v0, v0, v2
    if-ltz v0, :done

    const-string v0, "SurfaceFlinger"
    invoke-static {v0}, Landroid/os/ServiceManager;->checkService(Ljava/lang/String;)Landroid/os/IBinder;
    move-result-object v0
    if-eqz v0, :done

    invoke-static {}, Landroid/os/Parcel;->obtain()Landroid/os/Parcel;
    move-result-object v1
    invoke-static {}, Landroid/os/Parcel;->obtain()Landroid/os/Parcel;
    move-result-object v2

    :try_start
    const-string v3, "android.ui.ISurfaceComposer"
    invoke-virtual {v1, v3}, Landroid/os/Parcel;->writeInterfaceToken(Ljava/lang/String;)V
    const/4 v3, 0x0
    invoke-virtual {v1, v3}, Landroid/os/Parcel;->writeInt(I)V
    const/16 v4, 0x40b
    invoke-interface {v0, v4, v1, v2, v3}, Landroid/os/IBinder;->transact(ILandroid/os/Parcel;Landroid/os/Parcel;I)Z
    :try_end
    .catch Landroid/os/RemoteException; {:try_start .. :try_end} :catch_mode
    .catch Ljava/lang/RuntimeException; {:try_start .. :try_end} :catch_mode
    goto :recycle

    :catch_mode
    move-exception v5
    const-string v4, "HwLightsService"
    const-string v6, "Could not select Sweet 120 Hz mode"
    invoke-static {v4, v6, v5}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    :recycle
    invoke-virtual {v2}, Landroid/os/Parcel;->recycle()V
    invoke-virtual {v1}, Landroid/os/Parcel;->recycle()V

    :done
    return-void
.end method
"""
    end += len(".end method")
    return source[:start] + boot_phase + ".end method" + method + source[end:]


def patch(source_path, output, smali_dir, display_only=False):
    with TemporaryDirectory(prefix="magicos-preload-") as staging:
        stage = Path(staging)
        original = stage / "classes.dex"
        rebuilt = stage / "classes-patched.dex"
        tree = stage / "smali"
        archive = stage / "services-magic.jar"
        with ZipFile(source_path) as source:
            original.write_bytes(source.read(original.name))
            subprocess.run(["java", "-jar", smali_dir / "baksmali.jar", "disassemble",
                            original, "-o", tree], check=True)
            if not display_only:
                for name in RUNNABLES:
                    path = tree / "com/android/server/pm" / f"{name}.smali"
                    add_missing_service_handler(path)
            lights = tree / "com/android/server/lights/HwLightsService.smali"
            lights.write_text(add_sweet_refresh_mode(add_sweet_backlight_mapping(lights)))
            subprocess.run(["java", "-jar", smali_dir / "smali.jar", "assemble",
                            "-a", "28", "-o", rebuilt, tree], check=True)
            patched = rebuilt.read_bytes()
            if patched[:8] != b"dex\n039\0":
                raise ValueError("Expected DEX version 039 after assembly")
            with ZipFile(archive, "w") as result:
                for entry in source.infolist():
                    data = patched if entry.filename == original.name else source.read(entry)
                    result.writestr(entry, data)
        subprocess.run(["python3", PROJECT / "HyperOS/scripts/zipalign_jar.py", archive, output],
                       check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smali-dir", type=Path, default=DEFAULT_SMALI)
    parser.add_argument("--display-only", action="store_true",
                        help="The source JAR already contains the preload fix")
    args = parser.parse_args()
    patch(args.source, args.output, args.smali_dir, args.display_only)

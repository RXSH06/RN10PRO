#!/usr/bin/env python3
"""Apply the Sweet release files to a writable MagicOS system staging image."""

import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
PATCHES = PROJECT / "3_BUILD_WORKSPACE/patches"
HYPEROS = PROJECT.parent / "HyperOS/3_BUILD_WORKSPACE/patches/google_apps/product_priv_app"
TOOLS = PROJECT / "tools"
GOOGLE = PATCHES / "google/global_gms"
RELEASE = PATCHES / "release"
CAMERA = PROJECT / "4_BUILT_ROM/camera-test/MagicOS-HyperOS-Camera-Camera2.apk"
PLAY_STORE = "system/priv-app/GooglePlayServicesUpdater/GooglePlayServicesUpdater.apk"
SCRIPTS = "system/etc/magicos-sweet"
GEMINI_SHA256 = "0bc7d4e3650ae8e592d1bfdc68a8be4eb6a6939c191142338e56dfc34eaf2ceb"
GEMINI_DONOR = PROJECT.parent / "HyperOS/1_INPUT_ROM/reference_partitions/product.img"


def file_digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify_inputs(files):
    for path, digest in files.values():
        if file_digest(path) != digest:
            raise ValueError(f"Unexpected release input SHA-256 for {path}")


def release_files(directory):
    gemini = directory / "Gemini.apk"
    subprocess.run([
        "debugfs", "-R", f"dump /app/Gemini_arm64/Gemini_arm64.apk {gemini}", GEMINI_DONOR,
    ], check=True, capture_output=True)
    files = {
        PLAY_STORE: (
            HYPEROS / "Phonesky/Phonesky.apk",
            "259bdd44ebaed8a0378b9773d5b838e9cb45383ae084458b3ec44e06a88c1039",
        ),
        "system/app/Google/Google.apk": (
            HYPEROS / "Velvet/Velvet.apk",
            "59895254da4ac8cb7cf0bc379a226b8c78e1aa1fdc64d5b5ea5337916ac78440",
        ),
        "system/app/Gemini/Gemini.apk": (gemini, GEMINI_SHA256),
        "system/app/KernelSUNext/KernelSUNext.apk": (
            RELEASE / "KernelSU-Next-v3.3.0.apk",
            "fd0b12385c98fe9d5f4f1257b5f184e55c74c1376637507df0718305f5d7a924",
        ),
        "system/app/HyperOSCamera/HyperOSCamera.apk": (
            CAMERA, "16dbfea7756aa714c3662515a94f206a0cbcb33d3e860653c2def8f1344ec8cf",
        ),
    }
    verify_inputs(files)
    return {destination: path for destination, (path, _) in files.items()}


def tar_entry(path, label="system_file", mode=0o644, size=0):
    entry = tarfile.TarInfo(path)
    entry.mode = mode
    entry.size = size
    entry.pax_headers["SCHILY.xattr.security.selinux"] = f"u:object_r:{label}:s0\0"
    return entry


def apply_boot_policy(image):
    from fix_erofs_symlinks import Image

    path = "/system/etc/selinux/plat_sepolicy.cil"
    original = subprocess.check_output([TOOLS / "dump.erofs", "--cat", f"--path={path}", image])
    if b"\n(type su)\n" not in original:
        raise ValueError("Missing the MagicOS root service domain")
    rules = (
        b"; MagicOS Sweet first-boot scripts started explicitly by init\n"
        b"(allow init su (process (transition)))\n"
        b"(allow su shell_exec (file (entrypoint)))\n"
    )
    if not original.endswith(rules):
        with image.open("r+b") as stream:
            Image(stream).replace_regular_file(path, original + b"\n" + rules)
    packed = subprocess.check_output([TOOLS / "dump.erofs", "--cat", f"--path={path}", image])
    if not packed.endswith(rules):
        raise ValueError("Could not verify the Sweet first-boot SELinux rules")


def append_release(image, camera_binary):
    with TemporaryDirectory(prefix="magicos-release-") as temporary:
        apps = release_files(Path(temporary))
        policy_zip = PATCHES / "google/MagicOS-Global-Google-Services.zip"
        with ZipFile(policy_zip) as module:
            helper = module.read("gms-policy-helper.jar")
        permissions = "system/etc/permissions"
        sources = {
            **apps,
            f"{permissions}/cn.google.services.xml": GOOGLE / "google-features.xml",
            f"{permissions}/privapp-permissions-magicos-play-store.xml":
                RELEASE / "privapp-permissions-magicos-play-store.xml",
            "system/etc/init/magicos-sweet.rc": RELEASE / "magicos-sweet.rc",
            f"{SCRIPTS}/setup.sh": RELEASE / "setup.sh",
            f"{SCRIPTS}/google-policy.sh": GOOGLE / "service.sh",
        }
        payloads = {
            f"{SCRIPTS}/gms-policy-helper.jar": (helper, "system_file"),
            "system/lib64/libcamera_algoup_jni.xiaomi.so": (camera_binary, "system_lib_file"),
            "system/etc/public.libraries-xiaomi.txt": (b"libcamera_algoup_jni.xiaomi.so\n", "system_file"),
        }
        directories = [str(Path(path).parent) for path in apps if path != PLAY_STORE]
        directories.append(SCRIPTS)
        command = [
            TOOLS / "mkfs.erofs", "--incremental=data", "--tar=f", "-b4096", "-C4096",
            "-Elegacy-compress", "-zlz4hc,level=12", image, "/dev/stdin",
        ]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
            with tarfile.open(fileobj=process.stdin, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                for path in directories:
                    entry = tar_entry(path, mode=0o755)
                    entry.type = tarfile.DIRTYPE
                    archive.addfile(entry)
                for path, source in sources.items():
                    with source.open("rb") as content:
                        archive.addfile(tar_entry(path, size=source.stat().st_size), content)
                for path, (data, label) in payloads.items():
                    archive.addfile(tar_entry(path, label, size=len(data)), io.BytesIO(data))
            process.stdin.close()
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, command)

        expected = {path: file_digest(source) for path, source in sources.items()}
        expected.update({path: hashlib.sha256(data).hexdigest() for path, (data, _) in payloads.items()})
        for path, digest in expected.items():
            with subprocess.Popen([
                TOOLS / "dump.erofs", "--cat", f"--path=/{path}", image,
            ], stdout=subprocess.PIPE) as check:
                actual = hashlib.file_digest(check.stdout, "sha256").hexdigest()
                if check.wait() or actual != digest:
                    raise ValueError(f"Packed release file failed verification: /{path}")
        print(f"Verified {len(expected)} MagicOS release files", flush=True)
    apply_boot_policy(image)


def main():
    from fix_erofs_symlinks import fix_legacy_symlinks
    from gsi_to_erofs import camera_compatible_binary

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging_image", type=Path, help="Writable EROFS staging image to update in place")
    args = parser.parse_args()
    image = args.staging_image.resolve(strict=True)
    append_release(image, camera_compatible_binary(PATCHES / "camera/libcamera_algoup_jni.xiaomi.so"))
    fix_legacy_symlinks(image, incremental=True)
    subprocess.run([TOOLS / "fsck.erofs", "--extract", image], check=True)


if __name__ == "__main__":
    main()

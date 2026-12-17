#!/usr/bin/env python3
"""Combine a monolithic MagicOS GSI with the Sweet boot and hardware images."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

PROJECT = Path(__file__).resolve().parents[1]
TOOLS = PROJECT / "tools"
HARDWARE = PROJECT / "1_INPUT_ROM" / "sweet_hardware"
DEFAULT_OUTPUT = PROJECT / "4_BUILT_ROM"
SUPER_SIZE = 9_126_805_504
BLOCK_SIZE = 4096
MAGISKBOOT = TOOLS / "magisk_patcher" / "magiskboot"
POLICY_DIR = "/etc/selinux"
VENDOR_POLICY = f"{POLICY_DIR}/vendor_sepolicy.cil"
# The donor's rw-system.sh preserves vendor overlays whose names contain "utout".
DISPLAY_OVERLAY = PROJECT / "3_BUILD_WORKSPACE/patches/display/MagicOSSweetCutout.apk"
TYPE_DECLARATION = re.compile(r"^\((?:type|typealias|typeattribute) ([^)\s]+)\)", re.M)
ACCESS_RULE = re.compile(r"^\((?:allow|auditallow|dontaudit|neverallow|allowx|dontauditx) (\S+) (\S+) ")


def run(*command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def adapt_fstab(original, filesystem):
    seen = set()
    lines = []
    for line in original.splitlines(keepends=True):
        fields = line.split()
        if not fields or fields[0].startswith("#") or len(fields) < 5:
            lines.append(line)
            continue
        mountpoint = fields[1]
        if mountpoint in ("/system_ext", "/product"):
            # MagicOS supplies these via /system instead of separate partitions.
            seen.add(mountpoint)
            continue
        if mountpoint == "/system":
            seen.add(mountpoint)
            fields[2] = filesystem
            if filesystem == "erofs":
                fields[3] = "ro"
            line = "\t".join(fields) + "\n"
        lines.append(line)
    if seen != {"/system", "/system_ext", "/product"}:
        raise ValueError(f"Unexpected Sweet first-stage mounts in fstab: {seen}")
    return "".join(lines)


def make_boot(output, filesystem):
    source = HARDWARE / "boot.img"
    with TemporaryDirectory(prefix="magicos-boot-") as staging:
        run(MAGISKBOOT, "unpack", "-n", source, cwd=staging)
        run(MAGISKBOOT, "cpio", "ramdisk.cpio", "extract fstab.default fstab.default", cwd=staging)
        fstab = Path(staging) / "fstab.default"
        expected = adapt_fstab(fstab.read_text(), filesystem)
        fstab.write_text(expected)
        run(MAGISKBOOT, "cpio", "ramdisk.cpio", "add 0644 fstab.default fstab.default", cwd=staging)
        run(MAGISKBOOT, "repack", "-n", source, output, cwd=staging)

        verify = Path(staging) / "verify"
        verify.mkdir()
        run(MAGISKBOOT, "unpack", "-n", output, cwd=verify)
        run(MAGISKBOOT, "cpio", "ramdisk.cpio", "extract fstab.default fstab.default", cwd=verify)
        if (verify / fstab.name).read_text() != expected:
            raise ValueError("Packed boot ramdisk has unexpected mount configuration")
        for name in ("kernel", "kernel_dtb", "dtb"):
            original = Path(staging) / name
            rebuilt = verify / name
            if original.exists() != rebuilt.exists() or (
                original.exists() and original.read_bytes() != rebuilt.read_bytes()
            ):
                raise ValueError(f"Repacking boot changed {name}")


def read_ext4(image, path):
    data = run("debugfs", "-R", f"cat {path}", image, capture_output=True).stdout
    if not data:
        raise ValueError(f"Missing {path} in {image}")
    return data


def make_vendor(system, output, secilc):
    source = HARDWARE / "vendor.img"
    version = read_ext4(source, f"{POLICY_DIR}/plat_sepolicy_vers.txt").decode().strip()
    if version != "30.0":
        raise ValueError(f"Expected Sweet vendor policy 30.0, found {version}")
    system_cil = (
        f"/system{POLICY_DIR}/plat_sepolicy.cil",
        f"/system{POLICY_DIR}/mapping/{version}.cil",
        f"/system{POLICY_DIR}/mapping/{version}.compat.cil",
        f"/system/system_ext{POLICY_DIR}/system_ext_sepolicy.cil",
        f"/system/product{POLICY_DIR}/product_sepolicy.cil",
    )

    with TemporaryDirectory(prefix="magicos-vendor-") as temporary:
        staging = Path(temporary)
        policies = []
        for path in system_cil:
            policy = staging / Path(path).name
            data = run(TOOLS / "dump.erofs", "--cat", f"--path={path}", system,
                       capture_output=True).stdout
            if not data:
                raise ValueError(f"Missing {path} in the MagicOS image")
            policy.write_bytes(data)
            policies.append(policy)
        public = staging / "plat_pub_versioned.cil"
        public.write_bytes(read_ext4(source, f"{POLICY_DIR}/{public.name}"))
        policies.append(public)

        original = read_ext4(source, VENDOR_POLICY).decode()
        declared = set(TYPE_DECLARATION.findall(original)) | {"self"}
        for policy in policies:
            declared.update(TYPE_DECLARATION.findall(policy.read_text()))
        compatible_lines = []
        removed = 0
        for line in original.splitlines(keepends=True):
            access = ACCESS_RULE.match(line)
            if access and not set(access.groups()) <= declared:
                removed += 1
            else:
                compatible_lines.append(line)
        modified = staging / "vendor_sepolicy.cil"
        modified.write_text("".join(compatible_lines))
        run(secilc, "-m", "-M", "true", "-G", "-N", "-c", "30", *policies, modified,
            "-o", staging / "sepolicy", "-f", staging / "file_contexts")
        print(f"SELinux policy compiled. Removed {removed} vendor rules for undefined types.",
              flush=True)

        label = staging / "vendor.ctx"
        run("debugfs", "-R", f"ea_get -f {label} {VENDOR_POLICY} security.selinux", source)
        if not label.is_file() or not label.stat().st_size:
            raise ValueError("Missing SELinux label for the Sweet vendor policy")
        display_overlay = staging / DISPLAY_OVERLAY.name
        shutil.copyfile(DISPLAY_OVERLAY, display_overlay)
        overlay_path = f"/overlay/{display_overlay.name}"
        overlay_label = staging / "overlay.ctx"
        run("debugfs", "-R",
            f"ea_get -f {overlay_label} /overlay/FrameworksResTarget.apk security.selinux", source)
        if not overlay_label.is_file() or not overlay_label.stat().st_size:
            raise ValueError("Missing SELinux label for the Sweet vendor overlay")
        run("cp", "--sparse=always", source, output)
        edits = staging / "debugfs.commands"
        edits.write_text(
            f"rm {VENDOR_POLICY}\n"
            f"write {modified} {VENDOR_POLICY}\n"
            f"sif {VENDOR_POLICY} mode 0100644\n"
            f"sif {VENDOR_POLICY} uid 0\n"
            f"sif {VENDOR_POLICY} gid 0\n"
            f"ea_set -f {label} {VENDOR_POLICY} security.selinux\n"
            f"write {display_overlay} {overlay_path}\n"
            f"sif {overlay_path} mode 0100644\n"
            f"sif {overlay_path} uid 0\n"
            f"sif {overlay_path} gid 0\n"
            f"ea_set -f {overlay_label} {overlay_path} security.selinux\n"
        )
        run("debugfs", "-w", "-f", edits, output)
        if read_ext4(output, VENDOR_POLICY) != modified.read_bytes():
            raise ValueError("Patched vendor policy differs from the compiled input")
        actual_label = staging / "patched.ctx"
        run("debugfs", "-R", f"ea_get -f {actual_label} {VENDOR_POLICY} security.selinux", output)
        if actual_label.read_bytes() != label.read_bytes():
            raise ValueError("Patched vendor policy lost its SELinux label")
        if read_ext4(output, overlay_path) != display_overlay.read_bytes():
            raise ValueError("Packed vendor display overlay differs from the signed APK")
        run("e2fsck", "-f", "-n", output)


def make_super(system, vendor, output):
    images = {
        "system": system,
        "vendor": vendor,
        "odm": HARDWARE / "odm.img",
    }
    sizes = {
        name: (image.stat().st_size + BLOCK_SIZE - 1) // BLOCK_SIZE * BLOCK_SIZE
        for name, image in images.items()
    }
    if any(not size for size in sizes.values()):
        raise ValueError("A logical partition image is empty")
    total = sum(sizes.values())
    margin = SUPER_SIZE - total
    print(f"Logical partitions: {total:,} bytes. Super capacity margin: {margin:,} bytes.",
          flush=True)
    if margin <= 0:
        raise ValueError("Logical partition payload exceeds the Sweet super capacity")

    command = [
        TOOLS / "lpmake", "--metadata-size", "65536", "--metadata-slots", "2",
        "--super-name", "super", "--device", f"super:{SUPER_SIZE}",
        "--group", f"qti_dynamic_partitions:{SUPER_SIZE}", "--sparse", "--output", output,
    ]
    for name, image in images.items():
        command.extend([
            "--partition", f"{name}:none:{sizes[name]}:qti_dynamic_partitions",
            "--image", f"{name}={image}",
        ])
    run(*command)


def make_checksums(staging, names):
    with (staging / "SHA256SUMS.txt").open("w") as sums:
        for name in names:
            with (staging / name).open("rb") as image:
                digest = hashlib.file_digest(image, "sha256").hexdigest()
            sums.write(f"{digest}  {name}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system", type=Path)
    parser.add_argument("--secilc", default="secilc", help="Host SELinux policy compiler")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    system = args.system.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    names = ("boot.img", "dtbo.img", "vbmeta_disabled.img", "super.img")

    with TemporaryDirectory(prefix=".build-", dir=output) as temporary:
        staging = Path(temporary)
        make_boot(staging / "boot.img", "erofs")
        vendor = staging / "vendor.img"
        make_vendor(system, vendor, args.secilc)
        make_super(system, vendor, staging / "super.img")
        for name in ("dtbo.img", "vbmeta_disabled.img"):
            shutil.copy2(HARDWARE / name, staging / name)
        make_checksums(staging, names)
        for name in (*names, "SHA256SUMS.txt"):
            (staging / name).replace(output / name)


if __name__ == "__main__":
    main()

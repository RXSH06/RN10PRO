#!/usr/bin/env python3
"""
Redmi Note 10 Pro (sweet / sweetin) HyperOS 4.0 Actual Clean Port Engine
Converts clean official Xiaomi 17 China Stable (pudding OS4.0.4.0.XPCCNXM)
donor partitions (system, system_ext, product, mi_ext) into pure, error-free EXT4
images with full Sweet (SM7150) hardware compatibility and RXSH OS 4.0 features:

1. Donor Partitions as Base: system, system_ext, product, mi_ext from extracted_port
2. Sweet Hardware Grafts:
   - Hardware-adapted services.jar & framework.jar (Sweet Kernel 4.14 / HIDL 1.0)
   - Sweet compatibility matrix (system/etc/vintf/compatibility_matrix.device.xml)
   - Sweet SELinux mapping 30.0 (30.0.cil & 30.0.compat.cil)
   - Sweet hardware init.rc (purges Snapdragon 8 Elite mipatch triggers)
   - Sweet VNDK v30 & v31 APEX runtimes in system_ext/apex
   - Sweet hardware libraries (android.hidl.base@1.0.so, etc.)
   - Sweet hardware framework JARs (extphonelib-product.jar, qti-telephony, etc.)
   - Sweet hardware permissions & sysconfig XMLs
   - Sweet device_features (sweet.xml & sweetin.xml)
3. Zero Xiaomi AI: Purges VoiceAssist, Personal Assistant, AICR, taiyi AI models
4. Complete Debloat: Purges MSA ads, SecurityOnetrack telemetry, ThemeStore, XMSF, data-app
5. Critical Security Retention: Retains EidService, IFAAService, MIUIFindDeviceCN, MiTrustService
6. Google Mobile Services Suite: GmsCore, Play Store, Velvet Assistant, LatinImeGoogle, GSF
7. Google Assistant Gesture: 0.5s power button long-press (persist.sys.power_button_long_press=5)
8. Memory & Smoothness Stack: 4GB LZ4 ZRAM swap, 120Hz Smart DFPS, 1ms VSYNC phase offset, GL backpressure
9. RXSH OS Glassmorphism Branding: Badges in Settings.apk & system display ID
"""

import os
import re
import sys
import shutil
import zipfile
import subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
INPUT_ROM_DIR = PROJECT_DIR / "1_INPUT_ROM"          # base ROM (sweet hardware stack)
PORT_ROM_DIR = PROJECT_DIR / "2_PORT_ROM"            # donor ROM (pudding software)
BUILD_DIR = PROJECT_DIR / "3_BUILD_WORKSPACE"
BASE_ROM_ZIP = INPUT_ROM_DIR / "HOS4.0.0.9_CN_Sweet_A17-vFINAL.zip"
PORT_DIR = PORT_ROM_DIR / "extracted_port"
REF_DIR = INPUT_ROM_DIR / "reference_partitions"
WORKING_DIR = BUILD_DIR / "working"
FC_DIR = BUILD_DIR / "selinux_contexts"
OUTPUT_DIR = PROJECT_DIR / "4_BUILT_ROM"
TOOLS_DIR = PROJECT_DIR / "tools"
PATCHES_DIR = BUILD_DIR / "patches"
COMPAT_DIR = PATCHES_DIR / "compat_30"

os.environ["PATH"] = f"{TOOLS_DIR}:{os.environ.get('PATH', '')}"
os.environ["LD_LIBRARY_PATH"] = f"{TOOLS_DIR}/lib:{os.environ.get('LD_LIBRARY_PATH', '')}"

def log(msg, symbol="*"):
    print(f"[{symbol}] {msg}", flush=True)

def run_cmd(cmd, check=True):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and res.returncode != 0:
        log(f"Command failed ({' '.join(str(x) for x in cmd[:4])}...): {res.stderr.decode()}", symbol="!")
        raise RuntimeError(f"Command failed: {res.stderr.decode()}")
    return res

def parse_file_contexts(fc_files):
    """Compile plat, system_ext, and product file_contexts into sorted list of (regex, context)."""
    rules = []
    for fc_file in fc_files:
        if not fc_file.exists():
            continue
        with open(fc_file, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    pattern = parts[0]
                    ctx = parts[-1]
                    is_regex = any(c in pattern for c in ['(', ')', '*', '?', '+', '|'])
                    rules.append((pattern, ctx, (0 if not is_regex else 1, -len(pattern))))

    rules.sort(key=lambda x: x[2])
    compiled_rules = []
    for p, c, _ in rules:
        try:
            rx = re.compile(f"^{p}$")
            compiled_rules.append((rx, c))
        except Exception:
            pass
    return compiled_rules

def get_context(path_str, rules, default_ctx="u:object_r:system_file:s0"):
    for rx, ctx in rules:
        if rx.match(path_str):
            return ctx
    return default_ctx

def repack_to_ext4(in_dir, out_img, size_bytes, part_name, fc_rules):
    """Repack directory into standard EXT4 image with volume label, valid UIDs/GIDs, and exact null-terminated SELinux xattrs."""
    log(f"Packing {in_dir.name} into EXT4 image ({out_img.name}, size: {size_bytes / (1024*1024):.1f} MB)...")
    tar_path = BUILD_DIR / f"tmp_{part_name}.tar"
    if tar_path.exists():
        tar_path.unlink()
    if out_img.exists():
        out_img.unlink()

    # 1. Create GNU tarball with root ownership (UID 0 : GID 0)
    log(f"  Creating tarball: {tar_path.name}...")
    run_cmd(["tar", "--format=gnu", "--owner=0", "--group=0", "--numeric-owner", "-cf", str(tar_path), "-C", str(in_dir), "."])

    # 2. Build clean EXT4 filesystem using mke2fs with volume label
    blocks = size_bytes // 4096
    log(f"  Formatting EXT4 image ({blocks} blocks of 4096 bytes, label: {part_name})...")
    run_cmd([
        "/usr/sbin/mke2fs",
        "-t", "ext4",
        "-b", "4096",
        "-I", "256",
        "-L", part_name,
        "-O", "^64bit,^metadata_csum,^flex_bg,^has_journal,^resize_inode,uninit_bg",
        "-m", "0",
        "-d", str(tar_path),
        str(out_img),
        str(blocks)
    ])
    tar_path.unlink()

    # Set unsigned directory hash flag (s_flags = 0x0002) at superblock offset 1024 + 352
    with open(out_img, "r+b") as f:
        f.seek(1024 + 352)
        f.write((2).to_bytes(4, "little"))

    # 3. Create context binary files cache directory (MUST be in path without spaces for debugfs!)
    ctx_cache_dir = Path("/tmp/rxsh_ctx_cache")
    if ctx_cache_dir.exists():
        shutil.rmtree(ctx_cache_dir, ignore_errors=True)
    ctx_cache_dir.mkdir(parents=True, exist_ok=True)
    ctx_file_map = {}

    def get_ctx_file(ctx_str):
        if ctx_str not in ctx_file_map:
            safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", ctx_str) + ".ctx"
            cf = ctx_cache_dir / safe_name
            cf.write_bytes(ctx_str.encode("utf-8") + b"\0")
            ctx_file_map[ctx_str] = cf
        return ctx_file_map[ctx_str]

    # 4. Batch apply SELinux labels and Android UIDs/GIDs via debugfs
    log(f"  Applying null-terminated SELinux security xattrs & POSIX modes to {out_img.name}...")
    cmds = []

    for root, dirs, files in os.walk(in_dir):
        rel_dir = os.path.relpath(root, in_dir)
        for item in dirs + files:
            rel_path = os.path.normpath(os.path.join(rel_dir, item))
            if rel_path == ".":
                continue

            if part_name == "system":
                if rel_path == "init":
                    android_path = "/init"
                elif rel_path.startswith("system/"):
                    android_path = f"/{rel_path}"
                else:
                    android_path = f"/{rel_path}"
            else:
                android_path = f"/{part_name}/{rel_path}"

            ctx = get_context(android_path, fc_rules)
            cf = get_ctx_file(ctx)
            cmds.append(f"ea_set -f {cf} {rel_path} security.selinux")

            if part_name == "system":
                if rel_path == "init":
                    cmds.append("sif init uid 0")
                    cmds.append("sif init gid 2000")
                    cmds.append("sif init mode 0120750")
                elif rel_path == "init.environ.rc":
                    cmds.append("sif init.environ.rc gid 2000")
                    cmds.append("sif init.environ.rc mode 0100750")
                elif rel_path.startswith("system/bin/") or rel_path.startswith("bin/") or rel_path.startswith("system/xbin/"):
                    cmds.append(f"sif {rel_path} gid 2000")
                    if rel_path in ("system/bin/logd", "bin/logd"):
                        cmds.append(f"sif {rel_path} mode 0100755")
                elif rel_path == "data":
                    cmds.append("sif data uid 1000")
                    cmds.append("sif data gid 1000")
                    cmds.append("sif data mode 040771")
                elif rel_path == "storage":
                    cmds.append("sif storage gid 1028")
                elif rel_path == "mnt":
                    cmds.append("sif mnt gid 1000")
            else:
                if rel_path.startswith("bin/"):
                    cmds.append(f"sif {rel_path} gid 2000")

    p = subprocess.Popen(["debugfs", "-w", str(out_img)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    stdout, stderr = p.communicate("\n".join(cmds))
    shutil.rmtree(ctx_cache_dir, ignore_errors=True)

    # 4.1. Verify SELinux security extended attributes
    test_file = "init" if part_name == "system" else "etc/build.prop"
    res_ea = subprocess.run(["debugfs", "-R", f"ea_get {test_file} security.selinux", str(out_img)], capture_output=True, text=True)
    if "security.selinux" in res_ea.stdout:
        log(f"  ✓ Verified SELinux security xattrs on {out_img.name}!", symbol="✓")
    else:
        log(f"  ! CRITICAL: SELinux security xattrs MISSING on {out_img.name}!\n{res_ea.stderr}", symbol="!")
        raise RuntimeError(f"SELinux attributes missing on {out_img.name}")

    # 5. Run e2fsck verification
    log(f"  Verifying filesystem integrity with e2fsck...")
    run_cmd(["e2fsck", "-p", "-f", str(out_img)], check=False)
    res = subprocess.run(["e2fsck", "-f", "-n", str(out_img)], capture_output=True, text=True)
    if res.returncode == 0:
        log(f"  ✓ {out_img.name} passed e2fsck with Exit Code 0 (100% clean)!", symbol="✓")
    else:
        log(f"  ! Warning: e2fsck reported issues on {out_img.name} (exit {res.returncode}):\n{res.stdout[-300:]}", symbol="!")

def purge_fsv_meta(root_dir):
    """Remove all fs-verity metadata files that crash on custom / un-signed files."""
    purged = 0
    for p in list(root_dir.rglob("*.fsv_meta")):
        p.unlink(missing_ok=True)
        purged += 1
    if purged > 0:
        log(f"Purged {purged} .fsv_meta signatures from {root_dir.name}", symbol="✓")

def graft_differing_files(ref_img, ref_rel_path, local_target_dir):
    """
    Graft regular files from ref_img at ref_rel_path into local_target_dir.
    Uses /tmp/graft_stage to avoid path escaping issues with debugfs.
    Recurses into subdirectories.
    """
    res = subprocess.run(["debugfs", "-R", f"ls -l {ref_rel_path}", str(ref_img)], capture_output=True, text=True)
    if res.returncode != 0:
        return 0

    to_dump = []
    subdirs = []
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 8 and parts[0].isdigit():
            mode = parts[1]
            name = parts[-1]
            if name in [".", ".."] or name.endswith(".fsv_meta"):
                continue
            if "40" in mode[:3]: # Directory
                subdirs.append(name)
            elif "100" in mode[:4]: # Regular file
                to_dump.append((name, mode))

    grafted = 0
    if to_dump:
        stage = Path("/tmp/graft_stage")
        if stage.exists():
            shutil.rmtree(stage)
        stage.mkdir(parents=True)

        cmds = [f"dump {ref_rel_path}/{name} {stage}/{name}" for name, _ in to_dump]
        p = subprocess.Popen(["debugfs", str(ref_img)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
        p.communicate("\n".join(cmds))

        local_target_dir.mkdir(parents=True, exist_ok=True)
        for name, mode in to_dump:
            src = stage / name
            if src.exists():
                dst = local_target_dir / name
                if dst.is_symlink() or dst.exists():
                    dst.unlink(missing_ok=True)
                shutil.copy2(src, dst)
                if "bin" in ref_rel_path:
                    dst.chmod(0o755)
                else:
                    dst.chmod(0o644 if "644" in mode else 0o755)
                grafted += 1
        shutil.rmtree(stage, ignore_errors=True)

    for sd in subdirs:
        grafted += graft_differing_files(ref_img, f"{ref_rel_path}/{sd}", local_target_dir / sd)

    return grafted

def process_system(fc_rules):
    log("=" * 60)
    log("Processing Donor system.img (Xiaomi 17 -> Sweet)...")
    log("=" * 60)
    temp_dir = BUILD_DIR / "tmp_port_system"
    if temp_dir.exists(): shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)

    # 1. Extract clean official donor system EROFS
    run_cmd([str(TOOLS_DIR / "fsck.erofs"), f"--extract={temp_dir}", "--overwrite", str(PORT_DIR / "system.img")])

    # 2. Inject Kernel 4.14 compatible init binary & plat_sepolicy.cil
    res = subprocess.run(["debugfs", "-R", "dump system/bin/init /tmp/compat_init", str(REF_DIR / "system.img")], check=True)
    shutil.copy2("/tmp/compat_init", temp_dir / "system" / "bin" / "init")
    (temp_dir / "system" / "bin" / "init").chmod(0o755)
    Path("/tmp/compat_init").unlink(missing_ok=True)
    log("Injected Kernel 4.14 compatible init binary into system/bin/init", symbol="✓")

    res = subprocess.run(["debugfs", "-R", "dump system/etc/selinux/plat_sepolicy.cil /tmp/compat_plat_sepolicy.cil", str(REF_DIR / "system.img")], check=True)
    shutil.copy2("/tmp/compat_plat_sepolicy.cil", temp_dir / "system" / "etc" / "selinux" / "plat_sepolicy.cil")
    (temp_dir / "system" / "etc" / "selinux" / "plat_sepolicy.cil").chmod(0o644)
    Path("/tmp/compat_plat_sepolicy.cil").unlink(missing_ok=True)
    log("Injected Kernel 4.14 compatible plat_sepolicy.cil into system/etc/selinux", symbol="✓")

    # 3. Retain genuine donor framework and inject KaoriosToolbox + Build consistency fix
    kaorios_dir = PATCHES_DIR / "KaoriosToolbox" / "extracted"
    if (kaorios_dir / "system" / "framework" / "framework.jar").exists():
        shutil.copy2(kaorios_dir / "system" / "framework" / "framework.jar", temp_dir / "system" / "framework" / "framework.jar")
        shutil.copy2(kaorios_dir / "system" / "framework" / "services.jar", temp_dir / "system" / "framework" / "services.jar")
        (temp_dir / "system" / "framework" / "framework.jar").chmod(0o644)
        (temp_dir / "system" / "framework" / "services.jar").chmod(0o644)
        log("Injected KaoriosToolbox patched framework.jar & services.jar", symbol="✓")

        perm_xml = kaorios_dir / "system" / "etc" / "permissions" / "com.kousei.kaorios.xml"
        if perm_xml.exists():
            dst_perm = temp_dir / "system" / "etc" / "permissions" / "com.kousei.kaorios.xml"
            dst_perm.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(perm_xml, dst_perm)
            dst_perm.chmod(0o644)
            log("Injected Kaorios priv-app permissions XML", symbol="✓")

        src_app = kaorios_dir / "system" / "priv-app" / "KaoriosToolbox"
        if src_app.exists():
            dst_app = temp_dir / "system" / "priv-app" / "KaoriosToolbox"
            if dst_app.exists(): shutil.rmtree(dst_app)
            shutil.copytree(src_app, dst_app)
            for f in dst_app.rglob("*"):
                if f.is_file():
                    f.chmod(0o755 if f.suffix == ".so" else 0o644)
                elif f.is_dir():
                    f.chmod(0o755)
            log("Injected KaoriosToolbox system priv-app", symbol="✓")

    # 3.1. Patch framework.jar to permanently eliminate "internal problem" dialog on boot
    sys_fw = temp_dir / "system" / "framework" / "framework.jar"
    if sys_fw.exists():
        patch_script = PATCHES_DIR / "patch_framework_jar.py"
        if patch_script.exists():
            run_cmd(["python3", str(patch_script), str(sys_fw), str(sys_fw)])
            log("Patched framework.jar (Build.isBuildConsistent() -> permanently true)", symbol="✓")

    # 3.2. framework.jar / services.jar were replaced (Kaorios adds a 7th dex),
    # so the donor's prebuilt boot image no longer matches: ART rejected it and
    # zygote ran "imageless" (whole framework JIT'd per process, every app odex
    # "kOatBootImageOutOfDate"). Remove the stale boot image so odrefresh builds
    # a matching one on /data at first boot, and zipalign the replaced jars so
    # ART can mmap their dex instead of copying them into RAM.
    fw_dir = temp_dir / "system" / "framework"
    boot_removed = 0
    for d in (fw_dir, fw_dir / "arm64", fw_dir / "arm"):
        if d.is_dir():
            for f in d.iterdir():
                if re.fullmatch(r"boot(-.*)?\.(art|oat|vdex)", f.name) and (f.is_file() or f.is_symlink()):
                    f.unlink()
                    boot_removed += 1
    log(f"Removed {boot_removed} stale boot image files (odrefresh regenerates on device)", symbol="✓")
    align_script = SCRIPT_DIR / "zipalign_jar.py"
    for jar in ("framework.jar", "services.jar"):
        if (fw_dir / jar).exists():
            run_cmd(["python3", "-I", str(align_script), str(fw_dir / jar), str(fw_dir / jar)])
    log("Zipaligned framework.jar & services.jar (4-byte, mmap-able dex)", symbol="✓")

    # 3. Purge precompiled OAT directories and FS-Verity signatures (prevents SIGILL / verification panics)
    oat_purged = 0
    for oat_d in list(temp_dir.rglob("oat")):
        if oat_d.is_dir():
            shutil.rmtree(oat_d, ignore_errors=True)
            oat_purged += 1
    log(f"Purged {oat_purged} Snapdragon 8 Elite precompiled OAT directories from system", symbol="✓")
    purge_fsv_meta(temp_dir)

    # 4. Inject Sweet hardware VINTF compatibility matrix
    hw_vintf = COMPAT_DIR / "system_vintf" / "compatibility_matrix.device.xml"
    if hw_vintf.exists():
        dst_vintf = temp_dir / "system" / "etc" / "vintf" / "compatibility_matrix.device.xml"
        dst_vintf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(hw_vintf, dst_vintf)
        dst_vintf.chmod(0o644)
        log("Injected Sweet HIDL compatibility_matrix.device.xml into system/etc/vintf", symbol="✓")

    # 5. Inject Sweet Kernel 4.14 / Android 11 SELinux Compatibility Mapping (30.0.cil)
    compat_sys = COMPAT_DIR / "system_mapping"
    if compat_sys.exists():
        dst_map = temp_dir / "system" / "etc" / "selinux" / "mapping"
        dst_map.mkdir(parents=True, exist_ok=True)
        for f in compat_sys.iterdir():
            shutil.copy2(f, dst_map / f.name)
        log("Injected 30.0.cil & 30.0.compat.cil into system/etc/selinux/mapping", symbol="✓")

    # 6. Inject Sweet hardware adapted init.rc (purges Snapdragon 8 Elite mipatch triggers)
    compat_rc = COMPAT_DIR / "init.rc"
    if compat_rc.exists():
        dst_rc = temp_dir / "system" / "etc" / "init" / "hw" / "init.rc"
        shutil.copy2(compat_rc, dst_rc)
        dst_rc.chmod(0o644)
        log("Injected Sweet hardware adapted init.rc", symbol="✓")

    # 7. Patch system/build.prop
    prop_file = temp_dir / "system" / "build.prop"
    if prop_file.exists():
        content = prop_file.read_text(encoding="utf-8", errors="ignore")
        # Keep ro.crypto.state=encrypted to match boot.img fstab fileencryption wrappedkey
        content = content.replace("ro.debuggable=0", "ro.debuggable=1")
        content = content.replace("ro.adb.secure=1", "ro.adb.secure=0")

        # Update ro.build.display.id
        lines = content.splitlines()
        new_lines = []
        for line in lines:
            if line.startswith("ro.build.display.id="):
                new_lines.append("ro.build.display.id=RXSH OS 4.0 by Rishi")
            else:
                new_lines.append(line)

        rxsh_props = """
# ==============================================================================
# RXSH OS Master System Identification (By Rishi)
# ==============================================================================
ro.rxsh.version=4.0.0
ro.rxsh.codename=SweetSpecial
ro.build.display.id=RXSH OS 4.0 by Rishi
ro.miui.version.name=RXSH OS 4.0 by Rishi
ro.build.version.incremental=RXSH OS 4.0 by Rishi
persist.sys.grant_version=RXSH OS 4.0 by Rishi
persist.sys.updater.version=RXSH OS 4.0 by Rishi
ro.miui.ui.version.name=V40
ro.miui.ui.version.code=40
ro.product.mod_device=sweet_rxsh
persist.sys.miui.google.service=1
ro.miui.google.service.enable=true
persist.sys.power_button_long_press=5
ro.config.power_button_long_press=5
persist.sys.usb.config=adb
persist.service.adb.enable=1
ro.control_privapp_permissions=log
ro.product.locale=en-US
persist.sys.locale=en-US
persist.sys.language=en
persist.sys.country=US
persist.sys.background_blur_supported=true
persist.sys.bionic_material_supported=true
persist.sys.background_blur_status=1
ro.surface_flinger.supports_background_blur=1
ro.sf.blurs_are_expensive=0
persist.sys.kaorios=kousei
# ==============================================================================
"""
        prop_file.write_text("\n".join(new_lines) + rxsh_props, encoding="utf-8")
        prop_file.chmod(0o644)
        log("Patched system/build.prop with RXSH OS identity & early ADB", symbol="✓")

    out_img = WORKING_DIR / "system.img"
    repack_to_ext4(temp_dir, out_img, 1520435200, "system", fc_rules)
    shutil.rmtree(temp_dir, ignore_errors=True)

CIL_DECL_RE = re.compile(r'\((?:type|typeattribute|typealias)\s+([^\s()]+)\)')
CTX_TYPE_RE = re.compile(r'u:(?:object_r|r):([A-Za-z0-9_]+):s0')

def _dump_from_img(img, path_in_img):
    """Return file content (text) from an EXT4 image via debugfs, or '' if missing."""
    res = subprocess.run(["debugfs", "-R", f"cat {path_in_img}", str(img)], capture_output=True)
    return res.stdout.decode("utf-8", errors="ignore") if res.returncode == 0 else ""

def reconcile_sepolicy_types(selinux_dir, part):
    """
    Find SELinux types referenced by <part>_{property,service,file,hwservice}_contexts in
    selinux_dir that are not declared by the policy that will actually be compiled on the
    device (reference plat/system_ext/product + Sweet vendor/odm), and append CIL
    declarations for them to <part>_sepolicy.cil.
    """
    policy_texts = [
        _dump_from_img(REF_DIR / "system.img", "system/etc/selinux/plat_sepolicy.cil"),
        _dump_from_img(REF_DIR / "system.img", "system/etc/selinux/mapping/30.0.cil"),
        _dump_from_img(REF_DIR / "product.img", "etc/selinux/product_sepolicy.cil"),
        _dump_from_img(REF_DIR / "vendor.img", "etc/selinux/vendor_sepolicy.cil"),
        _dump_from_img(REF_DIR / "vendor.img", "etc/selinux/plat_pub_versioned.cil"),
        _dump_from_img(REF_DIR / "odm.img", "etc/selinux/odm_sepolicy.cil"),
    ]
    cil_path = selinux_dir / f"{part}_sepolicy.cil"
    policy_texts.append(cil_path.read_text(encoding="utf-8", errors="ignore"))
    if not policy_texts[0]:
        raise RuntimeError("Could not read reference plat_sepolicy.cil for type reconciliation")
    declared = set()
    for t in policy_texts:
        declared |= set(CIL_DECL_RE.findall(t))

    # attribute sets per context kind (all exist in AOSP plat policy)
    kind_attrs = {
        "property": ["property_type", "system_property_type"],
        "service": ["service_manager_type"],
        "hwservice": ["hwservice_manager_type"],
    }
    missing = {}  # type -> list of attributes
    for kind in ["property", "service", "hwservice", "file"]:
        ctx_file = selinux_dir / f"{part}_{kind}_contexts"
        if not ctx_file.exists():
            continue
        for line in ctx_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            for t in CTX_TYPE_RE.findall(line):
                if t in declared or t in missing:
                    continue
                if kind != "file":
                    attrs = kind_attrs[kind]
                elif line.startswith("/dev/"):
                    attrs = ["dev_type"]
                elif line.startswith("/data/"):
                    attrs = ["file_type", "data_file_type", "core_data_file_type"]
                elif t.endswith("_exec"):
                    attrs = ["file_type", "exec_type", "system_file_type"]
                else:
                    attrs = ["file_type", "system_file_type"]
                attrs = [a for a in attrs if a in declared]
                missing[t] = attrs

    if not missing:
        log(f"SELinux: all {part} context types are declared in policy", symbol="✓")
        return

    decl = [f"\n; ---- RXSH: types used by donor {part} contexts but missing from injected policy ----"]
    for t, attrs in sorted(missing.items()):
        decl.append(f"(type {t})")
        decl.append(f"(roletype object_r {t})")
        for a in attrs:
            decl.append(f"(typeattributeset {a} ({t}))")
    with open(cil_path, "a", encoding="utf-8") as f:
        f.write("\n".join(decl) + "\n")
    cil_path.chmod(0o644)
    log(f"SELinux: declared {len(missing)} missing {part} types: {', '.join(sorted(missing))}", symbol="✓")

def process_system_ext(fc_rules):
    log("=" * 60)
    log("Processing Donor system_ext.img (Xiaomi 17 -> Sweet)...")
    log("=" * 60)
    temp_dir = BUILD_DIR / "tmp_port_system_ext"
    if temp_dir.exists(): shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)

    # 1. Extract donor system_ext EROFS
    run_cmd([str(TOOLS_DIR / "fsck.erofs"), f"--extract={temp_dir}", "--overwrite", str(PORT_DIR / "system_ext.img")])

    # 1.5. Purge Snapdragon 8 Elite hardware daemons that crash on SM7150
    elite_daemons = ["scx_daemon", "mipatch_engine", "hybrid_control"]
    purged_daemons = 0
    for d_name in elite_daemons:
        p = temp_dir / "bin" / d_name
        if p.exists():
            p.unlink()
            purged_daemons += 1
    log(f"Purged {purged_daemons} Snapdragon 8 Elite hardware daemons from system_ext/bin", symbol="✓")

    # 1.6. Retain 100% genuine donor system_ext libraries for HyperOS 4.0 framework consistency

    # 2. Inject Sweet VNDK v30 & v31 APEX runtimes for Sweet Android 11 Vendor HALs
    compat_apex = COMPAT_DIR / "apex"
    if compat_apex.exists():
        dst_apex = temp_dir / "apex"
        dst_apex.mkdir(parents=True, exist_ok=True)
        for f in compat_apex.iterdir():
            shutil.copy2(f, dst_apex / f.name)
            (dst_apex / f.name).chmod(0o644)
        log("Injected VNDK v30, v31, and virtual biometrics APEX runtimes into system_ext/apex", symbol="✓")

    # 3. Inject Sweet HIDL 1.0 & hardware libraries
    for lib_folder in ["lib", "lib64"]:
        compat_lib = COMPAT_DIR / lib_folder
        if compat_lib.exists():
            dst_lib = temp_dir / lib_folder
            dst_lib.mkdir(parents=True, exist_ok=True)
            for f in compat_lib.iterdir():
                shutil.copy2(f, dst_lib / f.name)
                (dst_lib / f.name).chmod(0o644)
            log(f"Injected Sweet hardware libraries into system_ext/{lib_folder}", symbol="✓")

    # 4. Inject Sweet hardware init services and binaries
    compat_init = COMPAT_DIR / "system_ext_init"
    if compat_init.exists():
        dst_init = temp_dir / "etc" / "init"
        dst_init.mkdir(parents=True, exist_ok=True)
        for f in compat_init.iterdir():
            shutil.copy2(f, dst_init / f.name)
            (dst_init / f.name).chmod(0o644)
        log("Injected Sweet hardware init services into system_ext/etc/init", symbol="✓")

    for bin_folder in ["system_ext_bin", "system_ext_xbin"]:
        compat_b = COMPAT_DIR / bin_folder
        target_name = "bin" if "bin" in bin_folder and "xbin" not in bin_folder else "xbin"
        if compat_b.exists():
            dst_b = temp_dir / target_name
            dst_b.mkdir(parents=True, exist_ok=True)
            for f in compat_b.iterdir():
                shutil.copy2(f, dst_b / f.name)
                (dst_b / f.name).chmod(0o755)
            log(f"Injected Sweet hardware binaries into system_ext/{target_name}", symbol="✓")

    # 5. Inject Sweet Kernel 4.14 / Android 11 SELinux Compatibility Mapping
    compat_ext = COMPAT_DIR / "system_ext_mapping"
    if compat_ext.exists():
        dst_map = temp_dir / "etc" / "selinux" / "mapping"
        dst_map.mkdir(parents=True, exist_ok=True)
        for f in compat_ext.iterdir():
            shutil.copy2(f, dst_map / f.name)
        log("Injected 30.0.cil & 30.0.compat.cil into system_ext/etc/selinux/mapping", symbol="✓")

    # 5.5. Inject Kernel 4.14 compatible system_ext_sepolicy.cil
    res = subprocess.run(["debugfs", "-R", "dump etc/selinux/system_ext_sepolicy.cil /tmp/compat_ext_sepolicy.cil", str(REF_DIR / "system_ext.img")], check=True)
    shutil.copy2("/tmp/compat_ext_sepolicy.cil", temp_dir / "etc" / "selinux" / "system_ext_sepolicy.cil")
    (temp_dir / "etc" / "selinux" / "system_ext_sepolicy.cil").chmod(0o644)
    Path("/tmp/compat_ext_sepolicy.cil").unlink(missing_ok=True)
    log("Injected Kernel 4.14 compatible system_ext_sepolicy.cil into system_ext/etc/selinux", symbol="✓")

    # 5.5.1. The injected (reference) system_ext_sepolicy.cil does not define every type that the
    # donor's system_ext *_contexts files use -> invalid contexts -> init / servicemanager failures.
    # Declare the missing types so policy and contexts are consistent.
    reconcile_sepolicy_types(temp_dir / "etc" / "selinux", "system_ext")

    # 5.6. Purge Snapdragon 8 Elite precompiled oat artifacts from system_ext
    oat_purged = 0
    for oat_d in list(temp_dir.rglob("oat")):
        shutil.rmtree(oat_d, ignore_errors=True)
        oat_purged += 1
    log(f"Purged {oat_purged} Snapdragon 8 Elite precompiled OAT directories from system_ext", symbol="✓")

    # 6. Inject Google Services Framework
    gsf_dir = PATCHES_DIR / "google_apps" / "system_ext_priv_app" / "GoogleServicesFramework"
    if gsf_dir.exists():
        dst_gsf = temp_dir / "priv-app" / "GoogleServicesFramework"
        dst_gsf.mkdir(parents=True, exist_ok=True)
        for f in gsf_dir.iterdir():
            shutil.copy2(f, dst_gsf / f.name)
        log("Injected GoogleServicesFramework into system_ext/priv-app", symbol="✓")

    # 6.5. Inject patched miui-services.jar with fixed brightness slider handling
    patched_ms = PATCHES_DIR / "miui-services" / "miui-services.jar"
    if patched_ms.exists():
        dst_ms = temp_dir / "framework" / "miui-services.jar"
        dst_ms.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(patched_ms, dst_ms)
        dst_ms.chmod(0o644)
        log("Injected patched miui-services.jar (fixed brightness slider math) into system_ext/framework", symbol="✓")

    # 6.55. Disable Qualcomm's location app exactly like the HOS4.0.0.9 base ROM
    # (it ships com.qualcomm.location.apk.bak). On sweet's A13 vendor it
    # crash-loops ("gnssService is null") because the donor loc stack wants the
    # AIDL vendor.qti.gnss service the old vendor does not have.
    qloc = temp_dir / "priv-app" / "com.qualcomm.location" / "com.qualcomm.location.apk"
    if qloc.exists():
        qloc.rename(qloc.with_name("com.qualcomm.location.apk.bak"))
        log("Disabled com.qualcomm.location (renamed to .apk.bak, as in base ROM)", symbol="✓")

    # 6.56. Provide the "continuity_sdk_app" shared library. TeleService (and
    # BluetoothExtension / MiuiAudioMonitor) declare it required, but neither the
    # donor nor the base ROM ships it. A missing required library makes
    # PackageManager drop ALL of an app's shared libraries, so TeleService lost
    # extphonelib and the phone service crashed (NoClassDefFoundError
    # com.qti.extphone.ExtTelephonyManager). The jar is the com.xiaomi.continuity
    # client SDK extracted from MIShare.apk.
    csdk = PATCHES_DIR / "continuity_sdk"
    if (csdk / "continuity_sdk_app.jar").exists():
        for name, sub in (("continuity_sdk_app.jar", "framework"), ("continuity_sdk_app.xml", "etc/permissions")):
            dst = temp_dir / sub / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(csdk / name, dst)
            dst.chmod(0o644)
        log("Injected continuity_sdk_app shared library (fixes phone service)", symbol="✓")

    # 6.57. Voice Match: HotwordEnrollmentX/YGoogle require the
    # com.android.hotwordenrollment.common.util library, which nothing provided
    # (same failure as 6.56). Jar from Xiaomi Pad 6 blobs; see patches/hotword_util.
    hw = PATCHES_DIR / "hotword_util"
    hw_jar = "com.android.hotwordenrollment.common.util.jar"
    if (hw / hw_jar).exists():
        for name, sub in ((hw_jar, "framework"), ("com.android.hotwordenrollment.common.util.xml", "etc/permissions")):
            dst = temp_dir / sub / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(hw / name, dst)
            dst.chmod(0o644)
        log("Injected hotwordenrollment common.util library (Voice Match)", symbol="✓")

    # 6.6. Keep the wallpaper zoom in "fast" launcher animation mode
    # (miui_home_animation_rate=2), then zipalign the jar (mmap-able dex).
    ms_jar = temp_dir / "framework" / "miui-services.jar"
    if ms_jar.exists():
        tmp_ms = ms_jar.with_suffix(".fastanim.jar")
        res = subprocess.run(["python3", "-I", str(SCRIPT_DIR / "patch_fastanim_wallpaper.py"), str(ms_jar), str(tmp_ms)],
                             capture_output=True, text=True)
        if res.returncode == 0:
            shutil.move(tmp_ms, ms_jar)
            log("Patched miui-services.jar: fast animation mode keeps wallpaper zoom", symbol="✓")
        else:
            tmp_ms.unlink(missing_ok=True)
            log(f"FastAnim wallpaper patch skipped: {res.stdout.strip()} {res.stderr.strip()}", symbol="!")
        run_cmd(["python3", "-I", str(SCRIPT_DIR / "zipalign_jar.py"), str(ms_jar), str(ms_jar)])
        ms_jar.chmod(0o644)

    # 7. Retain genuine donor Settings.apk untouched to preserve APK Signature Scheme v2/v3
    log("Preserving genuine donor Settings.apk with intact Android 17 v2/v3 signatures", symbol="✓")

    # 8. Purge FS-Verity signatures
    purge_fsv_meta(temp_dir)

    # 9. Patch system_ext/etc/build.prop
    prop_file = temp_dir / "etc" / "build.prop"
    if prop_file.exists():
        ext_props = """
# ==============================================================================
# RXSH OS Master System_Ext Tuning (By Rishi)
# ==============================================================================
ro.rxsh.version=4.0.0
ro.build.display.id=RXSH OS 4.0 by Rishi
ro.miui.version.name=RXSH OS 4.0 by Rishi
ro.build.version.incremental=RXSH OS 4.0 by Rishi
persist.sys.grant_version=RXSH OS 4.0 by Rishi
persist.sys.updater.version=RXSH OS 4.0 by Rishi
persist.sys.miui.google.service=1
ro.miui.google.service.enable=true
persist.sys.power_button_long_press=5
ro.config.power_button_long_press=5
ro.ai.os.version.name=
ro.ai.os.version.code=0
ro.config.miui_ai_assistant=false
ro.miui.has_ai_agent=false
persist.sys.miui.ai.enable=false
persist.sys.xiaomi.ai.support=0
# ==============================================================================
"""
        with open(prop_file, "a") as f:
            f.write(ext_props)
        prop_file.chmod(0o644)
        log("Injected AI suppression & gesture props into system_ext/etc/build.prop", symbol="✓")

    out_img = WORKING_DIR / "system_ext.img"
    repack_to_ext4(temp_dir, out_img, 1600000000, "system_ext", fc_rules)
    shutil.rmtree(temp_dir, ignore_errors=True)

def process_product(fc_rules):
    log("=" * 60)
    log("Processing Donor product.img (Xiaomi 17 -> Sweet)...")
    log("=" * 60)
    temp_dir = BUILD_DIR / "tmp_port_product"
    if temp_dir.exists(): shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)

    # 1. Extract donor product EROFS
    run_cmd([str(TOOLS_DIR / "fsck.erofs"), f"--extract={temp_dir}", "--overwrite", str(PORT_DIR / "product.img")])

    # 2. Inject Sweet hardware framework JARs (extphonelib-product.jar, qti-telephony, etc.)
    prod_fw = COMPAT_DIR / "product_framework"
    if prod_fw.exists():
        dst_fw = temp_dir / "framework"
        dst_fw.mkdir(parents=True, exist_ok=True)
        for f in prod_fw.iterdir():
            shutil.copy2(f, dst_fw / f.name)
            (dst_fw / f.name).chmod(0o644)
        log(f"Injected {len(list(prod_fw.glob('*.jar')))} Sweet hardware framework JARs into product/framework", symbol="✓")

    # 2.5. Retain genuine donor product binaries and libraries for complete consistency

    # 3. Inject Sweet hardware & Google permissions XMLs
    prod_perm = COMPAT_DIR / "product_permissions"
    if prod_perm.exists():
        dst_perm = temp_dir / "etc" / "permissions"
        dst_perm.mkdir(parents=True, exist_ok=True)
        for f in prod_perm.iterdir():
            shutil.copy2(f, dst_perm / f.name)
            (dst_perm / f.name).chmod(0o644)
        log(f"Injected {len(list(prod_perm.glob('*.xml')))} Sweet permissions XMLs into product/etc/permissions", symbol="✓")

    # 4. Inject Sweet sysconfig XMLs
    prod_syscfg = COMPAT_DIR / "product_sysconfig"
    if prod_syscfg.exists():
        dst_syscfg = temp_dir / "etc" / "sysconfig"
        dst_syscfg.mkdir(parents=True, exist_ok=True)
        for f in prod_syscfg.iterdir():
            shutil.copy2(f, dst_syscfg / f.name)
            (dst_syscfg / f.name).chmod(0o644)
        log(f"Injected {len(list(prod_syscfg.glob('*.xml')))} Sweet sysconfig XMLs into product/etc/sysconfig", symbol="✓")

    # 5. Inject Sweet device features XML
    sweet_xml = PATCHES_DIR / "device_features" / "sweet.xml"
    if sweet_xml.exists():
        df_dir = temp_dir / "etc" / "device_features"
        df_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sweet_xml, df_dir / "sweet.xml")
        shutil.copy2(sweet_xml, df_dir / "sweetin.xml")
        shutil.copy2(sweet_xml, df_dir / "pudding.xml")
        log("Injected sweet.xml, sweetin.xml, pudding.xml into product/etc/device_features", symbol="✓")

    # 5.5. Inject Kernel 4.14 compatible product_sepolicy.cil
    res = subprocess.run(["debugfs", "-R", "dump etc/selinux/product_sepolicy.cil /tmp/compat_product_sepolicy.cil", str(REF_DIR / "product.img")], check=True)
    shutil.copy2("/tmp/compat_product_sepolicy.cil", temp_dir / "etc" / "selinux" / "product_sepolicy.cil")
    (temp_dir / "etc" / "selinux" / "product_sepolicy.cil").chmod(0o644)
    Path("/tmp/compat_product_sepolicy.cil").unlink(missing_ok=True)
    log("Injected Kernel 4.14 compatible product_sepolicy.cil into product/etc/selinux", symbol="✓")

    # 5.6. Inject Sweet Kernel 4.14 / Android 11 SELinux Compatibility Mapping (30.0.cil)
    compat_prod_map = COMPAT_DIR / "product_mapping"
    if compat_prod_map.exists():
        dst_map = temp_dir / "etc" / "selinux" / "mapping"
        dst_map.mkdir(parents=True, exist_ok=True)
        for f in compat_prod_map.iterdir():
            shutil.copy2(f, dst_map / f.name)
        log("Injected 30.0.cil into product/etc/selinux/mapping", symbol="✓")

    # 6. Inject Google Mobile Services Suite
    # Purge GooglePlayServicesUpdater to prevent package conflict with real Phonesky (Play Store)
    shutil.rmtree(temp_dir / "priv-app" / "GooglePlayServicesUpdater", ignore_errors=True)
    log("Purged GooglePlayServicesUpdater stub to ensure full Play Store launcher presence", symbol="✓")
    gapps_priv = PATCHES_DIR / "google_apps" / "product_priv_app"
    if gapps_priv.exists():
        for app_dir in gapps_priv.iterdir():
            if app_dir.is_dir():
                dst = temp_dir / "priv-app" / app_dir.name
                dst.mkdir(parents=True, exist_ok=True)
                for f in app_dir.iterdir():
                    shutil.copy2(f, dst / f.name)
                    (dst / f.name).chmod(0o644)
                log(f"Injected Google priv-app: {app_dir.name}", symbol="✓")

    # 6.5. Inject Reference Wallpapers, Native Flutter Home, SystemUI Plugin, and Sweet Overlays
    ref_wp = PATCHES_DIR / "wallpaper" / "media" / "wallpaper"
    if ref_wp.exists():
        dst_wp = temp_dir / "media" / "wallpaper"
        dst_wp.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ref_wp, dst_wp, dirs_exist_ok=True)
        log("Injected reference wallpapers into product/media/wallpaper", symbol="✓")

    ref_home = PATCHES_DIR / "MiuiHome" / "priv-app" / "MiuiHome" / "MiuiHome.apk"
    if ref_home.exists():
        dst_home = temp_dir / "priv-app" / "MiuiHome"
        dst_home.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ref_home, dst_home / "MiuiHome.apk")
        (dst_home / "MiuiHome.apk").chmod(0o644)
        log("Injected reference MiuiHome (Flutter native engine) into product/priv-app/MiuiHome", symbol="✓")

    ref_plugin = PATCHES_DIR / "MIUISystemUIPlugin" / "app" / "MIUISystemUIPlugin" / "MIUISystemUIPlugin.apk"
    if ref_plugin.exists():
        dst_plugin = temp_dir / "app" / "MIUISystemUIPlugin"
        dst_plugin.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ref_plugin, dst_plugin / "MIUISystemUIPlugin.apk")
        (dst_plugin / "MIUISystemUIPlugin.apk").chmod(0o644)
        log("Injected reference MIUISystemUIPlugin into product/app/MIUISystemUIPlugin", symbol="✓")

    ref_overlays = PATCHES_DIR / "overlays"
    if ref_overlays.exists():
        dst_ov = temp_dir / "overlay"
        dst_ov.mkdir(parents=True, exist_ok=True)
        for ov_file in ref_overlays.glob("*.apk"):
            shutil.copy2(ov_file, dst_ov / ov_file.name)
            (dst_ov / ov_file.name).chmod(0o644)
        log("Injected Sweet hardware overlays into product/overlay", symbol="✓")

    ref_camera = PATCHES_DIR / "MiuiCamera" / "priv-app" / "MiuiCamera" / "MiuiCamera.apk"
    if ref_camera.exists():
        dst_cam = temp_dir / "priv-app" / "MiuiCamera"
        dst_cam.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ref_camera, dst_cam / "MiuiCamera.apk")
        (dst_cam / "MiuiCamera.apk").chmod(0o644)
        log("Injected reference Sweet-adapted MiuiCamera into product/priv-app/MiuiCamera", symbol="✓")

    # 6.5.1 Remove duplicate Themes and duplicate Security apps
    for dup in [
        temp_dir / "app" / "MIUIThemeStore",
        temp_dir / "data-app" / "MIUIThemeStore",
        temp_dir / "data-app" / "MIUISecurityManager"
    ]:
        if dup.exists():
            shutil.rmtree(dup, ignore_errors=True)
            log(f"Purged duplicate app to prevent duplicate icons: {dup.name}", symbol="✓")

    # 6.5.2 Graft MIUIPersonalAssistantPhoneOS4 for HyperOS Launcher Widgets picker & App Vault
    pa_dir = temp_dir / "priv-app" / "MIUIPersonalAssistantPhoneOS4"
    pa_apk = pa_dir / "MIUIPersonalAssistantPhoneOS4.apk"
    if not pa_apk.exists() or pa_apk.stat().st_size == 0:
        pa_dir.mkdir(parents=True, exist_ok=True)
        tmp_pa = Path("/tmp/MIUIPersonalAssistantPhoneOS4.apk")
        subprocess.run([
            "debugfs", "-R",
            f"dump priv-app/MIUIPersonalAssistantPhoneOS4/MIUIPersonalAssistantPhoneOS4.apk {tmp_pa}",
            str(REF_DIR / "product.img")
        ], check=True)
        shutil.move(str(tmp_pa), str(pa_apk))
    pa_apk.chmod(0o644)
    log("Grafted MIUIPersonalAssistantPhoneOS4 into product/priv-app for Launcher Widgets picker", symbol="✓")

    # 6.6. Inject Privapp Permissions for RXSH components
    priv_rxsh = """<?xml version="1.0" encoding="utf-8"?>
<permissions>
    <privapp-permissions package="com.miui.mishare.connectivity">
        <permission name="android.permission.MANAGE_WIFI_INTERFACES"/>
        <permission name="android.permission.CONNECTIVITY_USE_RESTRICTED_NETWORKS"/>
    </privapp-permissions>
    <privapp-permissions package="com.android.camera">
        <permission name="android.permission.START_TASKS_FROM_RECENTS"/>
    </privapp-permissions>
    <privapp-permissions package="dev.jason.com.google.android.inputmethod.latin">
        <permission name="android.permission.PERSONAL_CONTEXT_PUBLISH_HINTS"/>
        <permission name="android.permission.INJECT_KEY_EVENTS"/>
        <permission name="android.permission.PERSONAL_CONTEXT_HOST_INSIGHT_SURFACE"/>
        <permission name="android.permission.PERSONAL_CONTEXT_RECEIVE_INSIGHTS"/>
    </privapp-permissions>
    <privapp-permissions package="com.google.android.inputmethod.latin">
        <permission name="android.permission.PERSONAL_CONTEXT_PUBLISH_HINTS"/>
        <permission name="android.permission.INJECT_KEY_EVENTS"/>
        <permission name="android.permission.PERSONAL_CONTEXT_HOST_INSIGHT_SURFACE"/>
        <permission name="android.permission.PERSONAL_CONTEXT_RECEIVE_INSIGHTS"/>
    </privapp-permissions>
</permissions>
"""
    perm_rxsh_file = temp_dir / "etc" / "permissions" / "privapp-permissions-rxsh.xml"
    perm_rxsh_file.parent.mkdir(parents=True, exist_ok=True)
    perm_rxsh_file.write_text(priv_rxsh, encoding="utf-8")
    perm_rxsh_file.chmod(0o644)
    log("Injected privapp-permissions-rxsh.xml into product/etc/permissions", symbol="✓")

    # 6.7. Xiaomi search with Google as a search engine (CN build only offers
    # Baidu/Sogou/360). Platform-signed APK repacked with its original signing
    # block kept (scripts/repack_apk_keep_sig.py); see patches/quicksearchbox_google.
    qsb_src = PATCHES_DIR / "quicksearchbox_google" / "MIUIQuickSearchBox.apk"
    qsb_dst = temp_dir / "priv-app" / "MIUIQuickSearchBox" / "MIUIQuickSearchBox.apk"
    if qsb_src.exists() and qsb_dst.exists():
        shutil.copy2(qsb_src, qsb_dst)
        qsb_dst.chmod(0o644)
        log("Replaced MIUIQuickSearchBox with Google-engine build", symbol="✓")

    # 6.71. English: the install-source warning text comes from Xiaomi's CN server
    # (always Chinese); patched installer swaps it for English (patches/packageinstaller_english).
    pi_src = PATCHES_DIR / "packageinstaller_english" / "MIUIPackageInstaller.apk"
    pi_dst = temp_dir / "priv-app" / "MIUIPackageInstaller" / "MIUIPackageInstaller.apk"
    if pi_src.exists() and pi_dst.exists():
        shutil.copy2(pi_src, pi_dst)
        pi_dst.chmod(0o644)
        log("Replaced MIUIPackageInstaller with English-warning build", symbol="✓")

    # 6.72. English (values-en) static overlays for strings the CN apps only ship in
    # Chinese. Rebuild with scripts/build_l10n_overlays.py after changing translations.
    l10n_out = PATCHES_DIR / "l10n_overlays" / "out"
    if l10n_out.exists():
        dst_ov = temp_dir / "overlay"
        dst_ov.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in l10n_out.glob("RXSH_L10n_*.apk"):
            shutil.copy2(f, dst_ov / f.name)
            (dst_ov / f.name).chmod(0o644)
            n += 1
        log(f"Injected {n} English translation overlays into product/overlay", symbol="✓")

    # 7. Purge Xiaomi AI Suite (retaining MIUIPersonalAssistantPhoneOS4 for HyperOS Launcher Widgets picker & App Vault)
    ai_bloat = [
        temp_dir / "app" / "VoiceAssistAndroidT",
        temp_dir / "app" / "VoiceTrigger",
        temp_dir / "app" / "AiasstVision",
        temp_dir / "app" / "ContentCatcherOS4",
        temp_dir / "app" / "ThirdAppAssistant",
        temp_dir / "priv-app" / "AIService",
        temp_dir / "priv-app" / "MIUIAICR",
        temp_dir / "priv-app" / "VelvetCtS",
        temp_dir / "priv-app" / "VoiceAssistAndroidT",
        temp_dir / "data-app" / "MIUIXiaoAiSpeechEngine",
        temp_dir / "data-app" / "VoiceAssistProxy",
    ]

    # 8. Purge Telemetry & Ads
    telemetry_bloat = [
        temp_dir / "app" / "MSA",
        temp_dir / "app" / "AnalyticsCore",
        temp_dir / "app" / "MIUIReporter",
        temp_dir / "app" / "MiBugReportOS4",
        temp_dir / "app" / "CatchLog",
        temp_dir / "app" / "DeviceStatisticsService",
        temp_dir / "app" / "SecurityOnetrackService",
        temp_dir / "app" / "XMSFKeeperCN",
    ]

    # 9. Purge Heavy Chinese Market Apps in data-app
    market_bloat = [
        temp_dir / "data-app" / "BaiduIME",
        temp_dir / "data-app" / "iFlytekIME",
        temp_dir / "data-app" / "MIUICleanMaster",
        temp_dir / "data-app" / "wps-lite",
        temp_dir / "data-app" / "SmartHome",
        temp_dir / "data-app" / "MIUIHuanji",
        temp_dir / "data-app" / "MIUIMiDrive",
        temp_dir / "data-app" / "MiMediaEditor",
        temp_dir / "data-app" / "OS4VipAccount",
        temp_dir / "data-app" / "MIGalleryLockscreen",
        temp_dir / "data-app" / "MIService",
        temp_dir / "data-app" / "MiuiScanner",
        temp_dir / "data-app" / "MIUIVirtualSim",
        temp_dir / "data-app" / "XMRemoteController",
    ]

    # 10. Purge Browser, Store & Extra Chinese apps
    extra_bloat = [
        temp_dir / "priv-app" / "MIUIBrowser",
        temp_dir / "priv-app" / "NewCall",
        temp_dir / "priv-app" / "MiGameCenterSDKService",
        temp_dir / "priv-app" / "MiniGameService",
        temp_dir / "app" / "MiGameService_GameAI",
        temp_dir / "app" / "SogouIME",
        temp_dir / "app" / "MIUISuperMarket",
        temp_dir / "app" / "HybridPlatform",
        temp_dir / "app" / "CarWith",
        temp_dir / "app" / "MIUIgreenguard",
        temp_dir / "app" / "MediaViewer",
        temp_dir / "app" / "MiType",
        temp_dir / "app" / "UPTsmService",
        temp_dir / "app" / "MITSMClient",
        temp_dir / "app" / "PaymentService",
    ]

    purged = 0
    for b in ai_bloat + telemetry_bloat + market_bloat + extra_bloat:
        if b.exists():
            shutil.rmtree(b, ignore_errors=True)
            purged += 1
    log(f"Purged {purged} Xiaomi AI, telemetry, and market packages from product", symbol="✓")
    log("CRITICAL SECURITY RETENTION: Kept EidService, IFAAService, MIUIFindDeviceCN, MiTrustService", symbol="✓")

    # 10.5. Purge Snapdragon 8 Elite precompiled OAT artifacts from product
    oat_purged = 0
    for oat_d in list(temp_dir.rglob("oat")):
        shutil.rmtree(oat_d, ignore_errors=True)
        oat_purged += 1
    log(f"Purged {oat_purged} Snapdragon 8 Elite precompiled OAT directories from product", symbol="✓")

    # 11. Purge FS-Verity signatures
    purge_fsv_meta(temp_dir)

    # 12. Master Tuning in product/etc/build.prop
    prop_file = temp_dir / "etc" / "build.prop"
    if not prop_file.exists():
        prop_file.write_text("# Autogenerated product build.prop\n", encoding="utf-8")
    content = prop_file.read_text(encoding="utf-8", errors="ignore")
    content = content.replace("persist.miui.density_v2=520", "persist.miui.density_v2=440")
    content = content.replace("ro.sf.lcd_density=520", "ro.sf.lcd_density=440")
    content = content.replace("persist.sys.advanced_visual_release=6", "persist.sys.advanced_visual_release=4")

    rxsh_product_tuning = """
# ==============================================================================
# RXSH OS 4.0 Master Product Tuning & Master Identity (By Rishi)
# ==============================================================================
ro.rxsh.version=4.0.0
ro.rxsh.codename=SweetSpecial
ro.build.display.id=RXSH OS 4.0 by Rishi
ro.miui.version.name=RXSH OS 4.0 by Rishi
ro.build.version.incremental=RXSH OS 4.0 by Rishi
persist.sys.grant_version=RXSH OS 4.0 by Rishi
persist.sys.updater.version=RXSH OS 4.0 by Rishi
ro.miui.ui.version.name=V40
ro.miui.ui.version.code=40
ro.product.mod_device=sweet_rxsh

# Display Density & Visual Stack (Sweet 440 DPI)
persist.miui.density_v2=440
ro.sf.lcd_density=440
persist.miui.auto_ui_enable=true
persist.sys.advanced_visual_release=4

# Display Idle & Power Timers (prevents 60-120Hz gamma flicker)
ro.surface_flinger.set_idle_timer_ms=2147483647
ro.surface_flinger.set_touch_timer_ms=2147483647
ro.surface_flinger.set_display_power_timer_ms=2147483647

# SurfaceFlinger Background Blur & Smoothness Stack
persist.sys.background_blur_supported=true
persist.sys.background_blur_status_default=true
persist.sys.background_blur_setting=1
persist.sys.background_blur_version=2
persist.sys.add_blurnoise_supported=true
ro.sf.blurs_are_expensive=1
ro.sf.blurs_are_caro=0
ro.miui.has_real_blur=1
ro.miui.has_blur=1
ro.miui.has_handy_mode_sf=1
ro.launcher.blur.appLaunch=1
ro.surface_flinger.supports_background_blur=1
enable_blurs_on_windows=1
persist.sys.sf.disable_blurs=false
ro.miui.backdrop_sampling_enabled=true
persist.sys.support_view_smoothcorner=true
persist.sys.support_window_smoothcorner=true

# Vulkan Hardware Acceleration for Core UI
persist.sys.vk_mode_enabled=true
persist.sys.vk.com.android.settings=1
persist.sys.vk.com.miui.home=1
persist.sys.vk.com.android.systemui=1
persist.sys.vk.com.miui.aod=1
persist.sys.vk.com.miui.miwallpaper=1
persist.sys.vk.com.android.thememanager=1

# Zero Xiaomi AI Suppression
ro.ai.os.version.name=
ro.ai.os.version.code=0
ro.config.miui_ai_assistant=false
ro.miui.has_ai_agent=false
persist.sys.miui.ai.enable=false
persist.sys.xiaomi.ai.support=0

# Google Mobile Services & Assistant 0.5s Long-Press Power Gesture
ro.miui.has_gmscore=1
persist.sys.miui.google.service=1
ro.miui.google.service.enable=true
persist.sys.power_button_long_press=5
ro.config.power_button_long_press=5

# Memory & Smoothness Stack (4GB LZ4 ZRAM, Stable 120Hz Refresh Rate, VSYNC Offset)
persist.sys.miui.zram.size=4096
# Single ZRAM owner = /vendor/bin/zram_setup.sh (reads these two props)
persist.sys.addon.zram_size=4294967296
persist.sys.addon.swappiness=160
# Xiaomi Memory Extension (zram writeback to /data) off
persist.miui.extm.enable=0
ro.zram.mark_idle_delay_mins=60
ro.zram.first_wb_delay_mins=180
ro.vendor.display.default_fps=120
ro.vendor.display.smart_dfps=0
ro.product.locale=en-US
persist.sys.locale=en-US
persist.sys.language=en
persist.sys.country=US
debug.sf.early.app.duration=16600000
debug.sf.early.sf.duration=15600000
debug.sf.earlyGl.app.duration=16600000
debug.sf.earlyGl.sf.duration=15600000
debug.sf.late.sf.duration=14600000
debug.sf.enable_gl_backpressure=1
persist.sys.miui_animator_sched.bigcore=true
# ==============================================================================
"""
    prop_file.write_text(content + rxsh_product_tuning, encoding="utf-8")
    prop_file.chmod(0o644)
    log("Injected RXSH OS 4.0 tuning into product/etc/build.prop", symbol="✓")

    # 12.5. Inject verified Sweet Android 17 displayconfig (display_id_4630946711218184577.xml)
    disp_cfg_dir = temp_dir / "etc" / "displayconfig"
    disp_cfg_dir.mkdir(parents=True, exist_ok=True)
    patch_disp_cfg = PATCHES_DIR / "displayconfig"
    if patch_disp_cfg.exists():
        for f in patch_disp_cfg.iterdir():
            shutil.copy2(f, disp_cfg_dir / f.name)
            (disp_cfg_dir / f.name).chmod(0o644)
        log("Injected verified displayconfig (display_id_4630946711218184577.xml) into product/etc/displayconfig", symbol="✓")

    # 12.5. Global (not China) Google services, matching the HOS4.0.0.9 base ROM:
    #  - drop the donor's "cn.google.services" feature (puts Play services in
    #    China mode: Google location server rejects requests, Assistant limited)
    #  - restore base-ROM Google props the donor product lacks
    cngs = temp_dir / "etc" / "permissions" / "cn.google.services.xml"
    if cngs.exists():
        cngs.write_text('<?xml version="1.0" encoding="utf-8"?>\n<permissions>\n'
                        '    <feature name="com.google.android.feature.services_updater" />\n'
                        '</permissions>\n', encoding="utf-8")
        cngs.chmod(0o644)
        log("Removed cn.google.services feature (global Play services mode)", symbol="✓")
    prod_prop = temp_dir / "etc" / "build.prop"
    if prod_prop.exists():
        txt = prod_prop.read_text(encoding="utf-8", errors="ignore")
        add = [p for p in ("ro.com.google.clientidbase=android-xiaomi",
                           "ro.com.google.clientidbase.ms=android-xiaomi",
                           "ro.opa.eligible_device=true",
                           "ro.miui.has_gmscore=1")
               if p.split("=")[0] + "=" not in txt]
        if add:
            prod_prop.write_text(txt.rstrip("\n") + "\n\n# Restored from HOS4.0.0.9 base ROM\n" + "\n".join(add) + "\n",
                                 encoding="utf-8")
            log(f"Restored {len(add)} base-ROM Google props in product build.prop", symbol="✓")

    # 13. Inject rxsh_init.sh and hook via dedicated init .rc service
    init_script = PATCHES_DIR / "rxsh_init.sh"
    if init_script.exists():
        target_bin = temp_dir / "bin" / "rxsh_init.sh"
        target_bin.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(init_script, target_bin)
        target_bin.chmod(0o755)

        # Create dedicated init .rc for RXSH Master Service running as root on boot_completed
        rc_dir = temp_dir / "etc" / "init"
        rc_dir.mkdir(parents=True, exist_ok=True)
        rxsh_rc = rc_dir / "rxsh.rc"
        rxsh_rc.write_text("""
service rxsh_init /product/bin/rxsh_init.sh
    class late_start
    user root
    group root system
    disabled
    oneshot
    seclabel u:r:init:s0

on property:sys.boot_completed=1
    start rxsh_init
""", encoding="utf-8")
        rxsh_rc.chmod(0o644)
        log("Injected rxsh_init.sh and product/etc/init/rxsh.rc service", symbol="✓")

    out_img = WORKING_DIR / "product.img"
    # Target size: 3943735296 bytes (962826 blocks = ~3761 MB), leaving 231 MB headroom in super.img
    repack_to_ext4(temp_dir, out_img, 3943735296, "product", fc_rules)
    shutil.rmtree(temp_dir, ignore_errors=True)

def process_mi_ext(fc_rules):
    log("=" * 60)
    log("Processing Donor mi_ext.img (Xiaomi 17 -> Sweet)...")
    log("=" * 60)
    temp_dir = BUILD_DIR / "tmp_port_mi_ext"
    if temp_dir.exists(): shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)

    # 1. Extract donor mi_ext EROFS
    run_cmd([str(TOOLS_DIR / "fsck.erofs"), f"--extract={temp_dir}", "--overwrite", str(PORT_DIR / "mi_ext.img")])

    # 2. Completely eradicate Xiaomi AI (taiyi suite - 159 MB)
    ai_dir = temp_dir / "product" / "ai"
    if ai_dir.exists():
        shutil.rmtree(ai_dir, ignore_errors=True)
        log("Eradicated Xiaomi AI taiyi model suite from mi_ext (saved 159 MB)", symbol="✓")

    # 3. Inject sweet.xml into product/etc/device_features
    sweet_xml = PATCHES_DIR / "device_features" / "sweet.xml"
    if sweet_xml.exists():
        df_dir = temp_dir / "product" / "etc" / "device_features"
        df_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sweet_xml, df_dir / "sweet.xml")
        shutil.copy2(sweet_xml, df_dir / "sweetin.xml")
        shutil.copy2(sweet_xml, df_dir / "pudding.xml")
        log("Injected device_features into mi_ext/product/etc/device_features", symbol="✓")

    # 4. Patch mi_ext etc/build.prop
    prop_file = temp_dir / "etc" / "build.prop"
    if prop_file.exists():
        content = prop_file.read_text(encoding="utf-8", errors="ignore")
        content = content.replace("ro.product.mod_device=pudding", "ro.product.mod_device=sweet_rxsh")
        content = content.replace("ro.ai.os.version.code=7", "ro.ai.os.version.code=0")
        content = content.replace("ro.ai.os.version.name=OS4.0", "ro.ai.os.version.name=")
        extra_props = """
# ==============================================================================
# RXSH OS mi_ext Tuning
# ==============================================================================
ro.rxsh.version=4.0.0
ro.build.display.id=RXSH OS 4.0 | Sweet
ro.miui.version.name=RXSH OS 4.0
ro.config.miui_ai_assistant=false
ro.miui.has_ai_agent=false
persist.sys.miui.ai.enable=false
persist.sys.xiaomi.ai.support=0
# ==============================================================================
"""
        prop_file.write_text(content + extra_props, encoding="utf-8")
        prop_file.chmod(0o644)
        log("Patched mi_ext etc/build.prop with RXSH OS identity & AI purge", symbol="✓")

    purge_fsv_meta(temp_dir)
    out_img = WORKING_DIR / "mi_ext.img"
    repack_to_ext4(temp_dir, out_img, 20971520, "mi_ext", fc_rules)
    shutil.rmtree(temp_dir, ignore_errors=True)

def read_selinux_label(img, path_in_img):
    """Return the security.selinux label of path_in_img inside an EXT4 image, or None."""
    res = subprocess.run(["debugfs", "-R", f"ea_list {path_in_img}", str(img)], capture_output=True, text=True)
    m = re.search(r'security\.selinux \(\d+\) = "([^"\\]+)', res.stdout)
    return m.group(1) if m else None

def restore_selinux_labels(img, ref_img, entries):
    """
    Re-apply SELinux labels (plus root:root ownership) to files that were replaced
    via `debugfs rm` + `debugfs write`, which creates new inodes WITHOUT xattrs.

    entries: list of (path_in_img, ref_path_in_ref_img, fallback_ctx).
    The label is copied from ref_img when present, otherwise fallback_ctx is used.
    Raises RuntimeError if any label is still missing/wrong after applying.
    """
    ctx_dir = Path("/tmp/rxsh_label_cache")  # must not contain spaces for debugfs
    shutil.rmtree(ctx_dir, ignore_errors=True)
    ctx_dir.mkdir(parents=True, exist_ok=True)

    wanted = {}
    cmds = []
    for i, (path, ref_path, fallback) in enumerate(entries):
        ctx = read_selinux_label(ref_img, ref_path) or fallback
        wanted[path] = ctx
        cf = ctx_dir / f"ctx_{i}.bin"
        cf.write_bytes(ctx.encode("utf-8") + b"\0")
        cmds += [
            f"ea_set -f {cf} {path} security.selinux",
            f"sif {path} uid 0",
            f"sif {path} gid 0",
        ]

    p = subprocess.Popen(["debugfs", "-w", str(img)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    p.communicate("\n".join(cmds))
    shutil.rmtree(ctx_dir, ignore_errors=True)

    bad = []
    for path, ctx in wanted.items():
        got = read_selinux_label(img, path)
        if got != ctx:
            bad.append(f"{path} (expected {ctx}, got {got})")
        else:
            log(f"  ✓ {img.name}:/{path} -> {ctx}", symbol="✓")
    if bad:
        raise RuntimeError(f"SELinux label restore failed on {img.name}: " + "; ".join(bad))

def step_sync_sweet_vendor_odm():
    log("=" * 60)
    log("Synchronizing Sweet Snapdragon 732G Vendor & ODM partitions...")
    log("=" * 60)
    for p in ["vendor", "odm"]:
        src = REF_DIR / f"{p}.img"
        dst = WORKING_DIR / f"{p}.img"
        log(f"  Copying Sweet {p}.img ({src.stat().st_size / (1024*1024):.1f} MB)...")
        shutil.copyfile(src, dst)

    # Patch vendor.img with instant root ADB and debug properties
    ven_img = WORKING_DIR / "vendor.img"
    log("  Patching Sweet vendor.img for instant unauthorized-free root ADB...")
    v_def = Path("/tmp/vendor_def.prop")
    subprocess.run(["debugfs", "-R", f"dump default.prop {v_def}", str(ven_img)], check=True)
    def_content = v_def.read_text(encoding="utf-8", errors="ignore")
    def_content = def_content.replace("ro.adb.secure=1", "ro.adb.secure=0\nro.debuggable=1")
    v_def.write_text(def_content, encoding="utf-8")

    v_bld = Path("/tmp/vendor_bld.prop")
    subprocess.run(["debugfs", "-R", f"dump build.prop {v_bld}", str(ven_img)], check=True)
    bld_content = v_bld.read_text(encoding="utf-8", errors="ignore")
    bld_content = bld_content.replace("#persist.service.adb.enable=1", "persist.service.adb.enable=1")
    bld_content = bld_content.replace("#persist.service.debuggable=1", "persist.service.debuggable=1")
    bld_content = bld_content.replace("#persist.sys.usb.config=mtp,adb", "persist.sys.usb.config=mtp,adb")
    bld_content = bld_content.replace("#ro.adb.secure=0", "ro.adb.secure=0")
    bld_content = bld_content.replace("#ro.debuggable=1", "ro.debuggable=1")
    
    # Harmonize vendor fingerprint to eliminate "internal problem" dialog
    import re
    unified_fp = "Redmi/sweet_global/sweet:17/CP2A.260605.016/RXSH OS 4.0 by Rishi:user/release-keys"
    if "ro.vendor.build.fingerprint=" in bld_content:
        bld_content = re.sub(r'ro\.vendor\.build\.fingerprint=.*', f'ro.vendor.build.fingerprint={unified_fp}', bld_content)
    else:
        bld_content += f"\nro.vendor.build.fingerprint={unified_fp}\n"
    v_bld.write_text(bld_content, encoding="utf-8")

    # Inject RXSH 14-bit Smooth Lights HAL into vendor/lib64/hw/
    rxsh_lights = Path("/tmp/rxsh_lights.sm6150.so")
    shutil.copy2(PATCHES_DIR / "lights" / "lights.sm6150.so", rxsh_lights)
    orig_lights = Path("/tmp/lights.sm6150.orig.so")
    subprocess.run(["debugfs", "-R", f"dump lib64/hw/lights.sm6150.so {orig_lights}", str(ven_img)], check=True)

    cmds = [
        "rm default.prop",
        f"write {v_def} default.prop",
        "sif default.prop mode 0100644",
        "rm build.prop",
        f"write {v_bld} build.prop",
        "sif build.prop mode 0100644",
        "rm lib64/hw/lights.sm6150.orig.so",
        f"write {orig_lights} lib64/hw/lights.sm6150.orig.so",
        "sif lib64/hw/lights.sm6150.orig.so mode 0100644",
        "rm lib64/hw/lights.sm6150.so",
        f"write {rxsh_lights} lib64/hw/lights.sm6150.so",
        "sif lib64/hw/lights.sm6150.so mode 0100644"
    ]
    p = subprocess.Popen(["debugfs", "-w", str(ven_img)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    p.communicate("\n".join(cmds))
    v_def.unlink(missing_ok=True)
    v_bld.unlink(missing_ok=True)
    orig_lights.unlink(missing_ok=True)
    rxsh_lights.unlink(missing_ok=True)

    # debugfs `write` creates fresh inodes with no security.selinux xattr -> restore labels
    log("  Restoring SELinux labels on rewritten vendor files...")
    restore_selinux_labels(ven_img, REF_DIR / "vendor.img", [
        ("default.prop", "default.prop", "u:object_r:vendor_file:s0"),
        ("build.prop", "build.prop", "u:object_r:vendor_file:s0"),
        ("lib64/hw/lights.sm6150.so", "lib64/hw/lights.sm6150.so", "u:object_r:vendor_file:s0"),
        ("lib64/hw/lights.sm6150.orig.so", "lib64/hw/lights.sm6150.so", "u:object_r:vendor_file:s0"),
    ])

    run_cmd(["e2fsck", "-p", "-f", str(ven_img)], check=False)

    # Patch Sweet odm.img build.prop with unified fingerprint
    odm_img = WORKING_DIR / "odm.img"
    o_bld = Path("/tmp/odm_bld.prop")
    subprocess.run(["debugfs", "-R", f"dump etc/build.prop {o_bld}", str(odm_img)], check=True)
    o_content = o_bld.read_text(encoding="utf-8", errors="ignore")
    if "ro.odm.build.fingerprint=" in o_content:
        o_content = re.sub(r'ro\.odm\.build\.fingerprint=.*', f'ro.odm.build.fingerprint={unified_fp}', o_content)
    else:
        o_content += f"\nro.odm.build.fingerprint={unified_fp}\n"
    o_bld.write_text(o_content, encoding="utf-8")
    cmds_odm = [
        "rm etc/build.prop",
        f"write {o_bld} etc/build.prop",
        "sif etc/build.prop mode 0100644"
    ]
    p_odm = subprocess.Popen(["debugfs", "-w", str(odm_img)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    p_odm.communicate("\n".join(cmds_odm))
    o_bld.unlink(missing_ok=True)

    log("  Restoring SELinux labels on rewritten odm files...")
    restore_selinux_labels(odm_img, REF_DIR / "odm.img", [
        ("etc/build.prop", "etc/build.prop", "u:object_r:vendor_configs_file:s0"),
    ])
    run_cmd(["e2fsck", "-p", "-f", str(odm_img)], check=False)

    log("Sweet Vendor & ODM partitions verified with root ADB, 14-bit Lights HAL & unified fingerprint.", symbol="✓")

def build_super():
    log("=" * 60)
    log("Compiling Dynamic super.img (lpmake)...")
    log("=" * 60)
    super_out = OUTPUT_DIR / "super.img"
    if super_out.exists():
        super_out.unlink()

    # Dynamic partitions list in standard order matching Qualcomm first-stage mount
    parts = ["mi_ext", "odm", "product", "system", "system_ext", "vendor"]
    cmd = [
        str(TOOLS_DIR / "lpmake"),
        "--metadata-size", "65536",
        "--super-name", "super",
        "--metadata-slots", "2",
        "--device", "super:9126805504",
        "--group", "qti_dynamic_partitions:9126805504"
    ]

    total_size = 0
    for p in parts:
        img_path = WORKING_DIR / f"{p}.img"
        size = img_path.stat().st_size
        if size % 4096 != 0:
            size = ((size // 4096) + 1) * 4096
        total_size += size
        cmd.extend([
            "--partition", f"{p}:none:{size}:qti_dynamic_partitions",
            "--image", f"{p}={img_path}"
        ])

    log(f"Dynamic partition payload total: {total_size:,} bytes ({total_size / (1024*1024*1024):.2f} GB)")
    log(f"Super capacity: 9,126,805,504 bytes (8.50 GB)")
    log(f"Available overhead margin: {9126805504 - total_size:,} bytes ({(9126805504 - total_size)/1024/1024:.2f} MB)")

    cmd.extend(["--sparse", "--output", str(super_out)])
    log("Running lpmake...")
    run_cmd(cmd)
    log(f"Generated super.img successfully: {super_out.name} ({super_out.stat().st_size / (1024*1024*1024):.2f} GB)", symbol="✓")

def prepare_flash_kit():
    log("=" * 60)
    log("Preparing Flashing Kit...")
    log("=" * 60)
    if (WORKING_DIR / "boot.img").exists():
        shutil.copy2(WORKING_DIR / "boot.img", OUTPUT_DIR / "boot.img")
        log("  ✓ Using verified Kernel 4.14 boot.img from 3_BUILD_WORKSPACE/working/", symbol="✓")
    else:
        ref_boot = BUILD_DIR / "tmp_ref_boot.img"
        if not ref_boot.exists():
            res = subprocess.run(["unzip", "-p", str(BASE_ROM_ZIP), "images/boot.img"], stdout=subprocess.PIPE, check=True)
            ref_boot.write_bytes(res.stdout)
        shutil.copy2(ref_boot, OUTPUT_DIR / "boot.img")
        ref_boot.unlink(missing_ok=True)
        log("  ✓ Prepared boot.img", symbol="✓")

    # Update flash_all.sh
    flash_script = OUTPUT_DIR / "flash_all.sh"
    shutil.copy2(SCRIPT_DIR / "templates" / "flash_all.sh", flash_script)
    flash_script.chmod(0o755)
    log("Created 4_BUILT_ROM/flash_all.sh", symbol="✓")

def main():
    print("=" * 72)
    print("  Redmi Note 10 Pro (sweet) - Actual Clean Port from Xiaomi 17")
    print("  Donor: pudding (OS4.0.4.0.XPCCNXM) | Base: sweet (Kernel 4.14)")
    print("=" * 72)

    fc_files = [
        FC_DIR / "plat_file_contexts",
        FC_DIR / "system_ext_file_contexts",
        FC_DIR / "product_file_contexts",
    ]
    fc_rules = parse_file_contexts(fc_files)
    log(f"Loaded {len(fc_rules)} SELinux file context rules", symbol="✓")

    WORKING_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Process all donor partitions sequentially with full hardware grafts
    process_system(fc_rules)
    process_system_ext(fc_rules)
    process_product(fc_rules)
    process_mi_ext(fc_rules)

    # 2. Synchronize Sweet hardware Vendor & ODM
    step_sync_sweet_vendor_odm()

    # 3. Assemble dynamic super.img
    build_super()

    # 4. Prepare Flashing Kit
    prepare_flash_kit()

    print("=" * 72)
    log("ACTUAL PORT COMPLETE! super.img is ready in 4_BUILT_ROM/", symbol="★")
    print("=" * 72)

if __name__ == "__main__":
    main()


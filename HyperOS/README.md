# RXSH OS 4.0 for Redmi Note 10 Pro

Run the workflow from `HyperOS/`. The Sweet base provides the boot and hardware stack. The Xiaomi 17 donor supplies system, system_ext, product and mi_ext.

## Stage local inputs

| Path | Contents |
| --- | --- |
| `1_INPUT_ROM/` | `HOS4.0.0.9_CN_Sweet_A17-vFINAL.zip` by @maxmaxim59 and its unpacked partitions in `reference_partitions/` |
| `2_PORT_ROM/` | Xiaomi 17 China OS4.0.4.0.XPCCNXM archive and unpacked donor images in `extracted_port/` |
| `3_BUILD_WORKSPACE/` | SELinux contexts in `selinux_contexts/`, build intermediates in `working/` and patch inputs in `patches/` |
| `tools/` | Host EROFS utilities, Android partition tools including lpmake and simg2img, AVB tools and platform-tools |

Use Python 3 and e2fsprogs on Linux. Convert sparse super images with simg2img before unpacking. The local lpunpack.py sparse conversion previously corrupted ext4 block bitmaps.

Review [the builder](scripts/build_actual_port.py) for exact patch paths. Supply compiled inputs such as `patches/lights/lights.sm6150.so` under the workspace, patched framework archives, apps, overlays and wallpaper resources. The Magisk module directory contains selected source files only. Supply your own signing material for local overlays.

## Build and package

Once all prerequisites are staged, run each step after verifying the previous output.

```sh
python3 scripts/build_actual_port.py
python3 scripts/make_recovery_zip.py
```

Inspect the images under `4_BUILT_ROM/` and regenerate the recovery ZIP whenever super changes. Review the [fastboot template](scripts/templates/flash_all.sh) and [recovery script](scripts/templates/updater-script) before use. These scripts write multiple partitions and disable verified boot checks. A ROM change may require a data reset.

The [benchmark scripts](5_DEVICE_TUNING/) are for separate on-device testing. They are outside the build process.

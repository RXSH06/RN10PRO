# MagicOS 10 for Redmi Note 10 Pro

This experimental port combines the Honor BKQ-AN00 Android 16 MysticGSI with the Redmi Note 10 Pro and Pro Max (`sweet` / `sweetin`) hardware images from this workspace. The [MagicOS 10.0.0.110(SP1) donor](https://sourceforge.net/projects/mystic-gsi-updates/files/Honor/Magicos-BKQ-AN00-16-eng.root-AB-20260125-MysticGSI.zip/download) is a single ext4 system-as-root image. Its `/product` and `/system_ext` symlinks point into `/system`.

The build converts the donor to LZ4-compressed EROFS and preserves its Android file metadata. It drops the China-region VoiceEngine, VisionEngine and AI model directories to fit the 8.50 GiB Sweet super partition. The Sweet ramdisk mounts the monolithic system as EROFS. Sweet vendor and ODM provide the hardware stack. The vendor image in this build has the MagicOS-compatible SELinux policy compiled and checked on the host.

The packer moves EROFS symlinks that cross the kernel's inline-data boundary into full blocks. It sets the donor's screen defaults to 1080×2400 at 440 dpi and embeds the tested `3_BUILD_WORKSPACE/patches/services-magic.jar`. The JAR uses the Honor preload fallback when the factory HAL is unavailable, passes 8-bit brightness through to the Sweet Lights HAL, and selects the 120 Hz panel mode at startup when the configured peak permits it. Use `scripts/patch_honor_preload.py` with the donor JAR and the host smali tools to rebuild it.

`3_BUILD_WORKSPACE/patches/display/MagicOSSweetCutout.apk` is a static vendor overlay. Its source XML sets Sweet's central cutout, status-bar spacing, panel shape, and 120 Hz peak.

The packer replaces Honor's three power-profile XML files with the Sweet profile from the ColorOS reference port. Android reports a 5,020 mAh design capacity and the Snapdragon 732G's 6+2 CPU configuration with this profile. It supplies battery usage estimates.

## Local prerequisites

Stage boot.img, vendor.img, odm.img, dtbo.img and vbmeta_disabled.img in `1_INPUT_ROM/sweet_hardware/`. Supply the patched services JAR and compiled cutout overlay at the paths above. Put host binaries under `tools/` and create `2_PORT_ROM/` and `3_BUILD_WORKSPACE/working/` before extraction.

The release profile needs additional camera, Google and KernelSU binaries. Check [sweet_release.py](scripts/sweet_release.py) for paths and expected hashes. It reads the reference product image and Google apps from the adjacent [HyperOS](../HyperOS/README.md) workspace. These binaries and the ZIP repair data are excluded from Git.

## Rebuild

Run these commands from the `MagicOS/` directory with Python 3, libext2fs, e2fsprogs, host `secilc`, and the linked ROM tools. The extracted donor and the intermediate tar together require about 20 GiB of free disk space.

```sh
donor=2_PORT_ROM/Magicos-BKQ-AN00-16-eng.root-AB-20260125-MysticGSI.zip
raw=2_PORT_ROM/system.img
archive=3_BUILD_WORKSPACE/magicos-system.tar
system=3_BUILD_WORKSPACE/working/system.img

python3 scripts/extract_donor.py "$donor" "$raw"

python3 scripts/gsi_to_erofs.py export-tar "$raw" "$archive" \
  --exclude /lost+found \
  --exclude /product_h/region_comm/china/app/VoiceEngine \
  --exclude /product_h/region_comm/china/app/VisionEngine \
  --exclude /product_h/region_comm/china/aimodel
```

Use an intact donor ZIP. The historical build needed a repair range for a damaged local copy.

```sh
python3 scripts/gsi_to_erofs.py pack "$archive" "$system" --sweet-release
python3 scripts/build_sweet_images.py "$system" --output 4_BUILT_ROM/next
```

The image builder writes `boot.img`, `super.img`, `dtbo.img`, `vbmeta_disabled.img` and `SHA256SUMS.txt` to `4_BUILT_ROM/next`. The patched boot image and MagicOS super image belong to the same build. Allow about 10 GiB for the full super package and vendor staging in addition to the working system image.

## Sweet release profile

`--sweet-release` adds the verified HyperOS Camera build and its adapted JNI dependency. First boot selects the compatible capture path that produced front and rear JPEGs on the test phone. The profile includes the HyperOS Play Store, Google app and Gemini APK, plus the KernelSU Next Manager for the existing Sweet kernel driver.

The Play Store replaces the updater placeholder in its existing privileged directory. The system uses the global Google services declaration and applies Honor's per-app network allow rule for Play Services after boot and again after the first active network. These boot scripts run from the system image and use its existing tools. The Google app hosts the assistant role and the Gemini app handles its own Google account onboarding.

The profile keeps the display and brightness changes, the ColorOS Sweet battery profile and the existing vendor 3 GiB LZ4 zRAM setup. First boot disables the eleven optional packages verified on the Redmi and sets Always-On Display off. The phone keeps Honor Tips available for the updater.

The `3_BUILD_WORKSPACE/working/system.img` is a staging artifact. A full build also needs the matching Sweet vendor, ODM and boot files produced by `build_sweet_images.py`. The optional charging and HyperHold framework changes require device validation before use in the release profile.

## Historical device validation

On December 1, 2026, the repaired image booted on `sweetin` after a clean userdata reset. ADB reported `sys.boot_completed=1`, a stopped boot animation, and the Honor setup guide. The on-device framework JAR matched the build's SHA-256 and loaded from the flashed system image.

The display update booted with native 1080×2400 geometry at 440 dpi and a 107 px top cutout inset. SurfaceFlinger and the Qualcomm display driver reported 120 Hz. In manual mode, 20% and 65% brightness reached panel levels 409 and 1333 on the 0–2047 scale.

On the previous system, the fixed HyperOS Camera produced front and rear JPEGs. The Play Store reached the Google sign-in form, and Play Services reported connected after reboot and Wi-Fi reconnection. Media volume changed from 3 to 4 and back through Android's media volume control, and zRAM remained active. The new integrated image still needs a device boot, camera video, fingerprint and PIN regression checks, automatic Wi-Fi reconnection, Gemini onboarding, an unplugged standby measurement, and speaker and volume-button tests. The port has no verified face-unlock HAL. Keep a compatible rollback ZIP locally.

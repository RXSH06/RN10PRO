#!/usr/bin/env bash
set -e

echo "=========================================================="
echo "  Flashing RXSH OS (HyperOS 4.0) to Redmi Note 10 Pro     "
echo "  Target: sweet / sweetin | Android 17 | Final Build      "
echo "=========================================================="

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

FASTBOOT_BIN="fastboot"
if ! command -v fastboot &>/dev/null; then
    if [ -x "$SCRIPT_DIR/../tools/platform-tools/fastboot" ]; then
        FASTBOOT_BIN="$SCRIPT_DIR/../tools/platform-tools/fastboot"
    elif [ -x "$SCRIPT_DIR/tools/platform-tools/fastboot" ]; then
        FASTBOOT_BIN="$SCRIPT_DIR/tools/platform-tools/fastboot"
    else
        echo "ERROR: 'fastboot' command not found."
        exit 1
    fi
fi

for f in super.img boot.img vbmeta_disabled.img; do
    [ -f "$f" ] || { echo "ERROR: $f not found in $SCRIPT_DIR"; exit 1; }
done

echo "Waiting for a fastboot device (Power + Vol-Down)..."
until "$FASTBOOT_BIN" devices | grep -q fastboot; do sleep 1; done
"$FASTBOOT_BIN" devices

if ! "$FASTBOOT_BIN" getvar product 2>&1 | grep -qiE "product: *(sweet|sweetin)"; then
    echo "ERROR: connected device is not sweet/sweetin - aborting, nothing flashed."
    exit 1
fi

echo "[1/6] Flashing dtbo partition..."
if [ -f "dtbo.img" ]; then "$FASTBOOT_BIN" flash dtbo dtbo.img; fi

echo "[2/6] Flashing boot partition (Kernel 4.14 + AVB-patched ramdisk)..."
"$FASTBOOT_BIN" flash boot boot.img

echo "[3/6] Flashing cust partition..."
if [ -f "cust.img" ]; then "$FASTBOOT_BIN" flash cust cust.img; fi

echo "[4/6] Disabling AVB verification (vbmeta)..."
"$FASTBOOT_BIN" --disable-verity --disable-verification flash vbmeta vbmeta_disabled.img \
    || "$FASTBOOT_BIN" flash vbmeta vbmeta_disabled.img

echo "[5/6] Flashing dynamic super partition (RXSH OS System, Vendor, Product)..."
"$FASTBOOT_BIN" flash super super.img

echo "[6/6] Preserving userdata (No data wipe requested)..."
# Userdata is strictly preserved per instructions.
# Coming from a different ROM? Run: fastboot erase userdata && fastboot erase metadata

echo "=========================================================="
echo " Flashing complete! Rebooting Redmi Note 10 Pro..."
echo " Welcome to RXSH OS (HyperOS 4.0)!                       "
echo "=========================================================="
"$FASTBOOT_BIN" reboot

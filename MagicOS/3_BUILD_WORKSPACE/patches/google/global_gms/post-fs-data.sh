#!/system/bin/sh
set -eu
MODDIR=${0%/*}
source_file="$MODDIR/google-features.xml"
target=/system/etc/permissions/cn.google.services.xml
[ -f "$source_file" ] && [ -f "$target" ] || exit 0
/system/bin/chcon u:object_r:system_file:s0 "$source_file"
/system/bin/mount -o bind "$source_file" "$target"

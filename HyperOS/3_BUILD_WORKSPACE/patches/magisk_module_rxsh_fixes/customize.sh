#!/system/bin/sh
# Magisk module installer for rxsh_fixes
DEV="$(getprop ro.product.device)"
case "$DEV" in
  sweet|sweetin) ui_print "- Device: $DEV OK" ;;
  *) abort "! This module is only for Redmi Note 10 Pro (sweet/sweetin), found: $DEV" ;;
esac
[ -f /product/bin/rxsh_init.sh ] || abort "! /product/bin/rxsh_init.sh not found - RXSH OS required"
ui_print "- Overlaying /product/bin/rxsh_init.sh (rev 2026-11-27)"
set_perm_recursive "$MODPATH" 0 0 0755 0644
set_perm "$MODPATH/system/product/bin/rxsh_init.sh" 0 2000 0755 u:object_r:system_file:s0
ui_print "- Reboot to apply. ZRAM change applies on the boot after the first."

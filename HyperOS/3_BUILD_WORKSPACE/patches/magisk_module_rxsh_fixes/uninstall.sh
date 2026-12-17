#!/system/bin/sh
# Restore Xiaomi defaults that this module changed
setprop persist.miui.extm.enable 1
resetprop -p --delete persist.sys.addon.zram_size 2>/dev/null
resetprop -p --delete persist.sys.addon.swappiness 2>/dev/null
resetprop -p --delete persist.rxsh.aot_rev 2>/dev/null

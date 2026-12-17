#!/usr/bin/env bash
# Scroll-jank benchmark: opens Settings with a given HWUI renderer, flings the
# list N times, and prints gfxinfo frame stats.
#   usage: bench_scroll.sh <skiavk|skiagl|default> [flings]
set -e
ADB="$(dirname "$0")/../tools/platform-tools/adb"
R="${1:-default}"; N="${2:-24}"
PKG=com.android.settings

if [ "$R" = default ]; then "$ADB" shell setprop debug.hwui.renderer "''"; else "$ADB" shell setprop debug.hwui.renderer "$R"; fi
"$ADB" shell am force-stop $PKG
"$ADB" shell am start -W -n $PKG/.MainSettings >/dev/null 2>&1 || "$ADB" shell am start -W -a android.settings.SETTINGS >/dev/null
sleep 3
"$ADB" shell dumpsys gfxinfo $PKG reset >/dev/null
for i in $(seq 1 "$N"); do
    if [ $((i % 2)) -eq 1 ]; then "$ADB" shell input swipe 540 1900 540 500 120; else "$ADB" shell input swipe 540 500 540 1900 120; fi
    sleep 0.7
done
sleep 1
echo "== renderer=$R"
"$ADB" shell dumpsys gfxinfo $PKG | grep -E -m9 "Pipeline=|Total frames|Janky frames:|50th|90th|95th|99th|Missed Vsync|Slow UI|Slow issue draw"

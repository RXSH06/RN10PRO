#!/usr/bin/env bash
# App open/close animation benchmark for the HyperOS (Rust/Flutter) launcher.
# Measures, from the launcher's own transition logs:
#   open  = WindowManager onTransitionReady(t=OPEN) -> launcher _finishTransition toHome=false
#   close = launcher touchAnimationEnd(gestureClose) -> _finishTransition toHome=true
# and SurfaceFlinger janky frames over the whole run.
#
# usage: bench_app_anim.sh <animator> <transition> <window> <home_rate> [cycles] [icon_x icon_y]
set -e
ADB="$(dirname "$0")/../tools/platform-tools/adb"
AN=$1; TR=$2; WI=$3; RATE=$4; N=${5:-4}; X=${6:-412}; Y=${7:-1718}

"$ADB" shell "settings put global animator_duration_scale $AN; settings put global transition_animation_scale $TR; \
settings put global window_animation_scale $WI; settings put system miui_home_animation_rate $RATE; input keyevent KEYCODE_HOME"
sleep 2
# warm-up cycle (so the app is warm and caches are hot)
"$ADB" shell "input tap $X $Y; sleep 2; input swipe 540 2390 540 1500 120; sleep 2"
"$ADB" shell "dumpsys SurfaceFlinger --timestats -clear -enable" >/dev/null
"$ADB" logcat -c
for i in $(seq 1 "$N"); do
    "$ADB" shell "input tap $X $Y; sleep 2.2; input swipe 540 2390 540 1500 120; sleep 2.4"
done
LOG=$("$ADB" logcat -d -v epoch)
TS=$("$ADB" shell "dumpsys SurfaceFlinger --timestats -dump" 2>/dev/null)
"$ADB" shell "dumpsys SurfaceFlinger --timestats -disable" >/dev/null

python3 -I - "$AN" "$TR" "$WI" "$RATE" <<EOF
import re, statistics, sys
log = """$(printf '%s' "$LOG" | grep -E "onTransitionReady info=\{id=[0-9]+ t=OPEN|_finishTransition toHome|touchAnimationEnd action=TransitionAction.gestureClose" | sed 's/"//g')"""
ts = """$(printf '%s' "$TS" | grep -E "^(totalTimelineFrames|jankyFrames|totalFrames|missedFrames|clientCompositionFrames) =" | head -5)"""
opens, closes = [], []
t_ready = t_touch = None
for line in log.splitlines():
    t = float(line.split()[0])
    if "onTransitionReady" in line:
        t_ready = t
    elif "touchAnimationEnd" in line:
        t_touch = t                       # last touch-end before finish = release
    elif "toHome=false" in line and t_ready:
        opens.append((t - t_ready) * 1000); t_ready = None
    elif "toHome=true" in line and t_touch:
        closes.append((t - t_touch) * 1000); t_touch = None
med = lambda v: f"{statistics.median(v):5.0f} ms (n={len(v)})" if v else "  n/a"
an, tr, wi, rate = sys.argv[1:5]
print(f"animator={an} transition={tr} window={wi} rate={rate} | open {med(opens)} | close {med(closes)}")
print("   " + " | ".join(l.strip() for l in ts.splitlines()))
EOF

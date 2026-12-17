#!/system/bin/sh
# RXSH OS (By RXSH) - Master System Optimization Service  (rev 2026-11-27)
# Target: Redmi Note 10 Pro / Pro Max (sweet / sweetin)
#
# Runs as root from /product/etc/init/rxsh.rc on sys.boot_completed=1.
# The Magisk module "rxsh_fixes" overlays this same file systemlessly.
#
# Rev 2026-11-27 changes (diagnosed on device over adb):
#  - Power-key long press: "launch_voice_assistant" opens XiaoAI, which is
#    purged, so the key did nothing. Now "launch_google_search" (the value the
#    HyperOS miui-services.jar maps to Google Assistant).
#  - Google Assistant role: re-assigned on boot if no assistant is set (the
#    first-boot settings were lost because the role was never granted).
#  - RAM debloat: telemetry / China-only / no-hardware services disabled as
#    root (HyperOS refuses this from adb shell). Kept on purpose: metoknlp (it
#    is the network+fused location provider), htmlviewer (hosts Settings
#    search + About phone), personalassistant (widgets), xmsf/finddevice.
#  - AOT_REV 2: the ROM now ships without the stale framework boot image
#    (framework.jar has 7 dex, image expected 6 -> zygote ran imageless), so
#    odrefresh builds a matching one on /data; recompile apps against it.
#
# Rev 2026-11-04 changes (verified on device over adb):
#  - ZRAM: no longer resets/recreates zram here. That raced with
#    /vendor/bin/zram_setup.sh (both start on boot_completed), so the result
#    varied by boot (3G/-2/80 one boot, 4G/32767/160 the next).
#    zram_setup.sh is now the single owner, configured via
#    persist.sys.addon.zram_size / persist.sys.addon.swappiness.
#  - Xiaomi Memory Extension (4G zram writeback file on /data) disabled: it
#    was created by PerfInit and then destroyed by the zram reset every boot.
#  - FPS overlay (show_refresh_rate) OFF: it is a debug overlay that costs frames.
#  - SurfaceFlinger ro.* timers removed from here; resetprop after SF starts
#    has no effect. They are set once in build.prop / module system.prop.
#  - Brightness / 30-min timeout / IME / assistant defaults are applied only on
#    first boot, so user choices are no longer overwritten on every reboot.
#  - Removed no-op tweaks: /dev/stune (absent on this kernel), ro.hwui.* cache
#    props (removed in Android 9+), tap_duration_threshold/touch_blocking_period,
#    cpuset overrides (perf HAL rewrites them anyway).
#  - One-time AOT compile of UI-critical apps (launcher was "verify" only).

RESETPROP=resetprop
command -v resetprop >/dev/null 2>&1 || RESETPROP=/vendor/bin/resetprop
FIRSTBOOT_DONE="$(getprop persist.rxsh.firstboot_done)"

# ==============================================================================
# 0. IDENTITY (fingerprint harmonization)
# ==============================================================================
FP="Redmi/sweet_global/sweet:17/CP2A.260605.016/RXSH OS 4.0 by Rishi:user/release-keys"
for p in vendor odm bootimage system system_ext product; do
    $RESETPROP ro.$p.build.fingerprint "$FP"
done

# ==============================================================================
# 1. MEMORY: single ZRAM owner (vendor zram_setup.sh) + VM tuning
# ==============================================================================
# 4 GB lz4 zram, swappiness 160 (more apps kept compressed in RAM = better
# multitasking on 6 GB). Takes effect at next boot via zram_setup.sh.
[ "$(getprop persist.sys.addon.zram_size)" = "4294967296" ] || setprop persist.sys.addon.zram_size 4294967296
[ "$(getprop persist.sys.addon.swappiness)" = "160" ] || setprop persist.sys.addon.swappiness 160
# Disable Xiaomi Memory Extension (zram writeback to flash); slower than zram
# and was torn down every boot anyway.
[ "$(getprop persist.miui.extm.enable)" = "0" ] || setprop persist.miui.extm.enable 0

# Wait for vendor zram_setup.sh to finish before touching VM knobs it also sets.
i=0
while [ "$(getprop init.svc.zram_setup)" = "running" ] && [ $i -lt 30 ]; do
    sleep 1; i=$((i + 1))
done
sysctl -w vm.vfs_cache_pressure=80 >/dev/null 2>&1
sysctl -w vm.dirty_ratio=20 >/dev/null 2>&1
sysctl -w vm.dirty_background_ratio=5 >/dev/null 2>&1

# Wait for Settings Provider and PackageManager to be ready
sleep 4

# ==============================================================================
# 2. FIRST-BOOT DEFAULTS (applied once; user can change them afterwards)
# ==============================================================================
if [ "$FIRSTBOOT_DONE" != "1" ]; then
    # Prevent pitch-black screen on first boot
    settings put system screen_brightness_mode 0
    settings put system screen_brightness 200
    settings put system screen_off_timeout 120000

    # Gboard as default IME (use whichever Gboard package is installed)
    for IME in dev.jason.com.google.android.inputmethod.latin com.google.android.inputmethod.latin; do
        if pm path "$IME" >/dev/null 2>&1; then
            ime enable "$IME/com.android.inputmethod.latin.LatinIME" >/dev/null 2>&1
            ime set "$IME/com.android.inputmethod.latin.LatinIME" >/dev/null 2>&1
            break
        fi
    done

    # Google Assistant as default voice interaction service
    settings put secure assistant com.google.android.googlequicksearchbox/com.google.android.voiceinteraction.GsaVoiceInteractionService
    settings put secure voice_interaction_service com.google.android.googlequicksearchbox/com.google.android.voiceinteraction.GsaVoiceInteractionService
    settings put secure voice_assist_package com.google.android.googlequicksearchbox
fi

# Google Assistant must hold the ASSISTANT role, otherwise the settings above
# are ignored/cleared. Only assign when nobody holds it (respects user choice).
GSA=com.google.android.googlequicksearchbox
if pm path "$GSA" >/dev/null 2>&1 && [ -z "$(cmd role get-role-holders android.app.role.ASSISTANT 2>/dev/null)" ]; then
    cmd role add-role-holder android.app.role.ASSISTANT "$GSA" 0 >/dev/null 2>&1
fi
# On Android 13+ the Google app disables its own recognizer
# (bool/speech_services_enabled=false for v33+); speech recognition comes from
# "Speech Recognition & Synthesis" (com.google.android.tts). Without a
# recognizer VoiceInteractionManager refuses to activate ANY assistant.
TTS_REC=com.google.android.tts/com.google.android.apps.speech.tts.googletts.service.GoogleTTSRecognitionService
if pm path com.google.android.tts >/dev/null 2>&1; then
    case "$(settings get secure voice_recognition_service)" in
        ""|null) settings put secure voice_recognition_service "$TTS_REC" ;;
    esac
fi

# ==============================================================================
# 3. DISPLAY: 120Hz, no debug overlay
# ==============================================================================
settings put system min_refresh_rate 60.0
settings put system peak_refresh_rate 120.0
settings put system user_refresh_rate 120
settings put secure peak_refresh_rate 120.0
settings put secure user_refresh_rate 120
settings put secure miui_refresh_rate 120
settings put global user_refresh_rate 120
settings put global miui_refresh_rate 120

# FPS overlay OFF (debug overlay; costs GPU composition every frame)
settings put system show_refresh_rate 0
settings put secure show_refresh_rate 0
settings put global show_refresh_rate 0

# ==============================================================================
# 4. FLUID ANIMATIONS & RESPONSIVENESS
# ==============================================================================
# Four independent controls (measured on device, see 5_DEVICE_TUNING/README.md):
#   system/miui_home_animation_rate  launcher app open/close/recents/gesture springs
#                                    0=relaxed 1=balanced 2=fast. The launcher IGNORES
#                                    the three scales below for these. 2 = 627/827 ms
#                                    open/close vs 740/955 ms at 1. (miui-services.jar
#                                    is patched so "fast" no longer drops the wallpaper
#                                    zoom - full effect kept.)
#   global/animator_duration_scale   Folme physics (Control Center, notifications,
#                                    wallpaper zoom, MIUI app springs) + ValueAnimator
#   global/transition_animation_scale  activity-to-activity transitions inside apps
#   global/window_animation_scale    dialogs, popups, toasts, IME, non-app windows
# Scaling a spring keeps its whole trajectory (every frame of the motion), it
# only plays faster - unlike 0x / "off", nothing is cut.
# Applied ONCE per ANIM_REV, so changes made later in Developer options or in
# Home screen settings > Animation speed are kept across reboots.
ANIM_REV=1
if [ "$(getprop persist.rxsh.anim_rev)" != "$ANIM_REV" ]; then
    settings put system miui_home_animation_rate 2
    settings put global animator_duration_scale 0.75
    settings put global transition_animation_scale 0.7
    settings put global window_animation_scale 0.7
    setprop persist.rxsh.anim_rev "$ANIM_REV"
fi
settings put secure long_press_timeout 300

$RESETPROP persist.vendor.qti.inputopts.enable true
$RESETPROP persist.vendor.qti.inputopts.movetouchslop 0.6
$RESETPROP persist.sys.miui_animator_sched.bigcore_app true
$RESETPROP persist.sys.miui_animator_sched.dynamic_boost true
$RESETPROP persist.sys.miui.anim.opt 1

# Storage read-ahead for faster app launch (UFS)
for q in /sys/block/sd*/queue; do
    echo 0 > "$q/iostats" 2>/dev/null
    echo 512 > "$q/read_ahead_kb" 2>/dev/null
done

# ==============================================================================
# 5. GOOGLE SERVICES & POWER-KEY ASSISTANT
# ==============================================================================
$RESETPROP persist.sys.miui.google.service 1
# "launch_voice_assistant" = XiaoAI (purged); "launch_google_search" = Google Assistant
for ns in system secure; do
    settings put $ns miui_key_press_power_0_5s launch_google_search
    settings put $ns long_press_power_key launch_google_search
done

# ==============================================================================
# 6. XIAOMI AI PURGE
# ==============================================================================
settings put secure miui_ai_assistant_enable 0 >/dev/null 2>&1
settings put global xiaomi_ai_support 0 >/dev/null 2>&1
for pkg in com.miui.voiceassist com.xiaomi.aiasst.vision com.xiaomi.aiasst.service \
           com.miui.contentcatcher com.miui.analytics com.miui.msa.global com.miui.systemAdSolution \
           com.miui.voiceassistoverlay; do
    pm disable "$pkg" >/dev/null 2>&1
done

# RAM debloat: resident background services with no function on this device
#   misightservice / powerinsight : Xiaomi telemetry + power analytics
#   yellowpage                    : China caller-ID / yellow pages
#   aon                           : always-on attention (needs AON camera; sweet has none)
#   guardprovider                 : China antivirus engine + Xiaomi log upload
#   mi_connect_service            : Xiaomi device interconnect
#   gnss.polaris                  : Xiaomi GNSS helper, crash-loops on sweet's GNSS HAL
# Undo:  pm enable <package>   (or remove this block)
for pkg in com.miui.misightservice com.miui.powerinsight com.miui.yellowpage \
           com.xiaomi.aon com.miui.guardprovider com.xiaomi.mi_connect_service \
           com.xiaomi.gnss.polaris; do
    pm disable "$pkg" >/dev/null 2>&1 && am force-stop "$pkg" >/dev/null 2>&1
done

# ==============================================================================
# 7. BATTERY: doze & background scans
# ==============================================================================
# Wi-Fi / Bluetooth "scanning always available" are NOT forced off any more:
# Google Location Accuracy (Play services fused location, used by Maps) needs
# them - with both at 0 it never produced a fix (verified 2026-11-27: off ->
# last location null; on -> fix within seconds). Turned on once per LOC_REV;
# the user can still switch them off in Settings > Location.
LOC_REV=1
if [ "$(getprop persist.rxsh.loc_rev)" != "$LOC_REV" ]; then
    settings put global wifi_scan_always_enabled 1
    settings put global ble_scan_always_enabled 1
    setprop persist.rxsh.loc_rev "$LOC_REV"
fi
$RESETPROP persist.sys.greeze.scroff_bgctrl true

# ==============================================================================
# 8. BLUR & MATERIAL
# ==============================================================================
$RESETPROP persist.sys.background_blur_supported true
$RESETPROP persist.sys.background_blur_status 1
settings put global disable_window_blurs 0
settings put system background_blur_enable 1
settings put secure background_blur_enable 1
settings put system miui_home_recents_blur_mode 1

# ==============================================================================
# 9. BRANDING
# ==============================================================================
$RESETPROP ro.build.display.id "RXSH OS 4.0 by Rishi"
$RESETPROP ro.miui.version.name "RXSH OS 4.0 by Rishi"
$RESETPROP ro.build.version.incremental "RXSH OS 4.0 by Rishi"
$RESETPROP persist.sys.grant_version "RXSH OS 4.0 by Rishi"
$RESETPROP persist.sys.updater.version "RXSH OS 4.0 by Rishi"
$RESETPROP persist.sys.kaorios kousei
$RESETPROP ro.crypto.state encrypted

setprop persist.rxsh.firstboot_done 1

# ==============================================================================
# 10. ONE-TIME AOT COMPILE (bump AOT_REV to force a recompile)
# ==============================================================================
# Runs in the foreground on purpose: init SIGKILLs a oneshot service's whole
# process group when the script exits, so a backgrounded job would be killed.
AOT_REV=2
if [ "$(getprop persist.rxsh.aot_rev)" != "$AOT_REV" ]; then
    sleep 90
    for pkg in com.miui.home com.android.systemui com.android.settings \
               com.miui.securitycenter com.android.phone com.miui.gallery \
               com.google.android.gms com.android.vending \
               com.google.android.googlequicksearchbox com.miui.personalassistant \
               com.android.camera com.miui.mediaviewer; do
        pm path "$pkg" >/dev/null 2>&1 && cmd package compile -m speed -f "$pkg" >/dev/null 2>&1
    done
    # Everything else: let ART's background dexopt pick profiles
    cmd package bg-dexopt-job >/dev/null 2>&1
    setprop persist.rxsh.aot_rev "$AOT_REV"
fi

# ==============================================================================
# 11. ASSISTANT RE-ACTIVATION AFTER FIRST UNLOCK
# ==============================================================================
# The speech recognizer (com.google.android.tts) is installed in /data and is
# not direct-boot aware, so while the phone is still locked after a reboot
# VoiceInteractionManager finds "no auto selectable voice recognition services"
# and clears voice_interaction_service -> "No active implementation", power key
# shows "Activity ... GsaVoiceInteractionService does not exist". It does not
# re-check after unlock, so do it here once the user has unlocked (CE storage
# available). Foreground on purpose (see AOT note above). Gives up after 30 min.
GSA_VIS=com.google.android.googlequicksearchbox/com.google.android.voiceinteraction.GsaVoiceInteractionService
i=0
while [ "$(getprop sys.user.0.ce_available)" != "true" ] && [ $i -lt 360 ]; do
    sleep 5; i=$((i + 1))
done
sleep 8
if [ "$(cmd role get-role-holders android.app.role.ASSISTANT 2>/dev/null)" = "$GSA" ] \
   && pm path com.google.android.tts >/dev/null 2>&1; then
    case "$(settings get secure voice_interaction_service)" in
        ""|null)
            settings put secure voice_recognition_service "$TTS_REC"
            cmd role remove-role-holder android.app.role.ASSISTANT "$GSA" 0 >/dev/null 2>&1
            sleep 2
            cmd role add-role-holder android.app.role.ASSISTANT "$GSA" 0 >/dev/null 2>&1
            ;;
    esac
fi

exit 0

#!/system/bin/sh

tag=MagicOSSweetSetup
state=/data/system/magicos-sweet

configure_camera() {
    camera_data=/data/user/0/com.android.camera
    [ -d "$camera_data" ] || return 1
    prefs_dir="$camera_data/shared_prefs"
    prefs="$prefs_dir/camera_settings_global.xml"
    key=pref_camera_parallel_process_enable_key
    if [ -f "$prefs" ] && grep -q "name=\"$key\" value=\"false\"" "$prefs"; then
        return 0
    fi

    owner=$(stat -c '%u:%g' "$camera_data") || return 1
    context=$(ls -dZ "$camera_data" | awk 'NR == 1 {print $1}')
    case "$context" in
        u:object_r:app_data_file:s0*) ;;
        *) return 1 ;;
    esac
    if [ ! -d "$prefs_dir" ]; then
        mkdir -m 771 "$prefs_dir" && chown "$owner" "$prefs_dir" &&
            chcon "$context" "$prefs_dir" || return 1
    fi

    temporary=$(mktemp "$prefs_dir/.magicos-camera.XXXXXX") || return 1
    setting="<boolean name=\"$key\" value=\"false\" />"
    if [ ! -f "$prefs" ]; then
        printf '%s\n' '<?xml version="1.0" encoding="utf-8" standalone="yes" ?>' \
            '<map>' "    $setting" '</map>' > "$temporary"
    elif grep -q "name=\"$key\"" "$prefs"; then
        sed "s/\(name=\"$key\" value=\)\"true\"/\1\"false\"/" "$prefs" > "$temporary"
    else
        sed -e "/^[[:space:]]*<map>[[:space:]]*$/a\\
    $setting
" -e "s@<map />@<map>$setting</map>@" "$prefs" > "$temporary"
    fi
    if grep -q "name=\"$key\" value=\"false\"" "$temporary" &&
        chown "$owner" "$temporary" && chmod 660 "$temporary" &&
        chcon "$context" "$temporary" && mv -f "$temporary" "$prefs"; then
        return 0
    fi
    rm -f "$temporary"
    return 1
}

for attempt in $(seq 1 60); do
    [ "$(am get-started-user-state 0 2>/dev/null)" = RUNNING_UNLOCKED ] && break
    sleep 5
done
[ "$(am get-started-user-state 0 2>/dev/null)" = RUNNING_UNLOCKED ] || exit 1
mkdir -p -m 700 "$state" || exit 1

if [ ! -f "$state/defaults-v1" ]; then
    defaults_set=true
    for package in com.hihonor.gamecenter com.hihonor.quickgame com.honor.quickgamecenter \
        com.hihonor.popularapps cn.honor.qinxuan com.hihonor.youku.video \
        com.hihonor.cloudmusic com.hihonor.browserhomepage com.microsoft.appmanager \
        com.microsoftsdk.crossdeviceservicebroker com.hihonor.linktowindowsservice; do
        if pm path --user 0 "$package" | grep -q '^package:'; then
            pm disable-user --user 0 "$package" >/dev/null || defaults_set=false
        fi
    done
    settings --user 0 put secure aod_switch 0 || defaults_set=false
    if [ "$defaults_set" = true ]; then
        touch "$state/defaults-v1"
        log -t "$tag" 'Applied Sweet first-boot defaults'
    else
        log -p w -t "$tag" 'Some Sweet defaults could not be applied'
    fi
fi

if [ ! -f "$state/assistant-v1" ]; then
    if cmd role add-role-holder --user 0 android.app.role.ASSISTANT \
        com.google.android.googlequicksearchbox; then
        touch "$state/assistant-v1"
    else
        log -p w -t "$tag" 'Could not assign the Google assistant role'
    fi
fi

if [ ! -f "$state/camera-v1" ]; then
    if configure_camera; then
        touch "$state/camera-v1"
        log -t "$tag" 'Configured the compatible HyperOS photo capture path'
    else
        log -p w -t "$tag" 'Could not initialize the HyperOS Camera preference'
    fi
fi

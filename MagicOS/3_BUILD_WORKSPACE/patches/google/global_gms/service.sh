#!/system/bin/sh

module_dir=${0%/*}
busybox=/data/adb/ksu/bin/busybox
tag=MagicOSGmsPolicy

repair_play_services() {
    play_uid=$(pm list packages -U --user 0 com.google.android.gms |
        sed -n 's/^package:com\.google\.android\.gms uid:\([0-9][0-9]*\)$/\1/p')
    case "$play_uid" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$play_uid" -ge 10000 ] && [ "$play_uid" -lt 100000 ] || return 1
    [ "$(pm list packages --uid "$play_uid" | cut -d ' ' -f 1)" = 'package:com.google.android.gms' ] ||
        return 1

    # Mirror PowerGenie's allow operation in both the kernel and framework policies.
    firewall_reply=$(service call network_management 1111 i32 1 i32 1 i32 "$play_uid" i32 1 i32 1) ||
        return 1
    case "$firewall_reply" in
        *'00000000 00000001'*) ;;
        *) return 1 ;;
    esac
    [ "$(CLASSPATH="$helper" "$busybox" setuidgid 1000 \
        /system/bin/app_process /system/bin PlayNetworkPolicy "$play_uid" allow)" = true ] || return 1
    log -t "$tag" "Allowed Wi-Fi and mobile data for Google Play Services UID $play_uid"
}

helper="$module_dir/gms-policy-helper.jar"
if [ "$module_dir" = /system/etc/magicos-sweet ]; then
    busybox=/system/bin/busybox_phh
else
    work_dir=$(mktemp -d /data/local/tmp/magicos-gms-policy.XXXXXX) || exit 1
    trap 'rm -f "$work_dir/gms-policy-helper.jar"; rmdir "$work_dir"' EXIT
    cp "$helper" "$work_dir/gms-policy-helper.jar" || exit 1
    helper="$work_dir/gms-policy-helper.jar"
    chmod 755 "$work_dir" || exit 1
    chmod 644 "$helper" || exit 1
fi
[ -x "$busybox" ] && [ -r "$helper" ] || exit 1

if [ "$1" = --once ]; then
    repair_play_services
    exit $?
fi

# Apply again after Android validates its first network, when Honor initializes
# its Google app connectivity policy. All waits are bounded for offline boots.
for attempt in $(seq 1 60); do
    if [ "$(getprop sys.boot_completed)" = 1 ] && repair_play_services; then
        break
    fi
    sleep 5
done
for attempt in $(seq 1 60); do
    if dumpsys connectivity | awk '/^Active default network:/ { active = ($NF ~ /^[0-9]+$/ && $NF + 0 > 0) } END { exit !active }'; then
        sleep 20
        repair_play_services || log -p w -t "$tag" 'Could not update the Google Play Services network policy'
        break
    fi
    sleep 5
done

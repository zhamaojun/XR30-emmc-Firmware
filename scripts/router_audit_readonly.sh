#!/bin/sh
# RAX3000Z / XR30 eMMC: READ-ONLY inspection. No flash, format, env write, or repartition.
# Run as root over SSH, redirect stdout to a file on your own computer.
set -u
printf '%s\n' 'XR30_AUDIT_VERSION|2' 'XR30_READONLY|YES'
if command -v board_name >/dev/null 2>&1; then
  printf 'XR30_BOARD|%s\n' "$(board_name 2>/dev/null)"
elif [ -r /tmp/sysinfo/board_name ]; then
  printf 'XR30_BOARD|%s\n' "$(cat /tmp/sysinfo/board_name)"
else
  printf '%s\n' 'XR30_BOARD|UNKNOWN'
fi
if [ -r /proc/device-tree/model ]; then
  model=$(tr -d '\000' </proc/device-tree/model)
  printf 'XR30_MODEL|%s\n' "$model"
fi
if [ -r /proc/cmdline ]; then
  # Only report the root selectors. Never export the full command line.
  awk '{
    printf "XR30_BOOTARGS|"
    for (i=1; i<=NF; i++) {
      if ($i == "--") break
      if ($i ~ /^"?root(=|"|$)/) {
        printf "%s%s", sep, ($i == "root=PARTLABEL=rootfs" ? $i : "root=OTHER")
        sep=" "
      }
    }
    print ""
  }' /proc/cmdline
fi
printf '%s\n' 'XR30_PARTITIONS_BEGIN'
for path in /sys/class/block/mmcblk0p*; do
  [ -d "$path" ] || continue
  dev=${path##*/}
  # Linux reports start and size in 512-byte sectors, also on 4K devices.
  name=$(sed -n 's/^PARTNAME=//p' "$path/uevent" 2>/dev/null) || name=UNKNOWN
  start=$(cat "$path/start" 2>/dev/null) || start=UNKNOWN
  sectors=$(cat "$path/size" 2>/dev/null || echo 0)
  case "$sectors" in ''|*[!0-9]*) sectors=0;; esac
  bytes=$((sectors * 512))
  printf 'XR30_PART|%s|%s|%s|%s\n' "$name" "$dev" "$bytes" "$start"
done
printf '%s\n' 'XR30_PARTITIONS_END'
printf '%s\n' 'XR30_MMC_DEVICES_BEGIN'
for path in /sys/class/block/mmcblk0 /sys/class/block/mmcblk0boot0 /sys/class/block/mmcblk0boot1; do
  [ -d "$path" ] || continue
  dev=${path##*/}
  sectors=$(cat "$path/size" 2>/dev/null || echo 0)
  case "$sectors" in ''|*[!0-9]*) sectors=0;; esac
  printf 'XR30_MMC|%s|%s\n' "$dev" "$((sectors * 512))"
done
printf '%s\n' 'XR30_MMC_DEVICES_END'
if command -v fw_printenv >/dev/null 2>&1; then
  for key in dual_boot.current_slot bootconf boot_part; do
    line=$(fw_printenv "$key" 2>/dev/null) || continue
    case "$line" in
      dual_boot.current_slot=0|dual_boot.current_slot=1) value=${line#*=};;
      *) value=UNKNOWN;;
    esac
    printf 'XR30_BOOTENV|%s|%s\n' "$key" "$value"
  done
fi
if [ -r /proc/mounts ]; then
  awk '($2=="/" || $2=="/rom" || $2=="/overlay") {print "XR30_MOUNT|"$1"|"$2"|"$3}' /proc/mounts
fi
# Compare major:minor to catch direct mounts under any path or device alias.
# This says nothing about indirect use via loop devices or other namespaces.
p6=$(cat /sys/class/block/mmcblk0p6/dev 2>/dev/null) || p6=
mounted=$(awk -v dev="$p6" '$3==dev { seen=1 }
  END { print (!NR || dev !~ /^[0-9]+:[0-9]+$/) ? "UNKNOWN" : (seen ? "YES" : "NO") }' \
  /proc/self/mountinfo 2>/dev/null) || mounted=UNKNOWN
printf 'XR30_P6_MOUNT|%s\n' "$mounted"
if command -v sysupgrade >/dev/null 2>&1; then
  printf '%s\n' 'XR30_SYSUPGRADE|FOUND'
else
  printf '%s\n' 'XR30_SYSUPGRADE|MISSING'
fi
printf '%s\n' 'XR30_AUDIT_COMPLETE|YES'

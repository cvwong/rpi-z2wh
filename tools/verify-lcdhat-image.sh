#!/bin/bash
# Verify a PiZero LCD HAT image without root/loop mounts.
#
#   tools/verify-lcdhat-image.sh deploy/<image>.img(.xz)
#
# Uses sfdisk, dd, mtools and debugfs.  Exits non-zero on any failed check.

set -uo pipefail

IMG="${1:-}"
[ -n "$IMG" ] || { echo "usage: $0 <image.img|image.img.xz>" >&2; exit 2; }
[ -f "$IMG" ] || { echo "not a file: $IMG" >&2; exit 2; }

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT
FAILED=0
PASSED=0

pass() { PASSED=$((PASSED + 1)); printf '  ok   %s\n' "$1"; }
fail() { FAILED=$((FAILED + 1)); printf '  FAIL %s\n' "$1"; }
check() { # check <description> <shell text>
    if eval "$2" >/dev/null 2>&1; then pass "$1"; else fail "$1"; fi
}

if [[ "$IMG" == *.xz ]]; then
    echo "Decompressing $IMG..."
    xz -dc "$IMG" > "$TMPDIR/image.img" || { echo "xz failed" >&2; exit 2; }
    IMG="$TMPDIR/image.img"
fi

echo "Image: $IMG"
echo "Partition table..."
read -r BOOT_START BOOT_SIZE ROOT_START ROOT_SIZE DISKID < <(
    python3 - "$IMG" <<'PY'
import json, subprocess, sys
d = json.loads(subprocess.check_output(["sfdisk", "--json", sys.argv[1]]))
pt = d["partitiontable"]
parts = pt["partitions"]
if len(parts) < 2:
    raise SystemExit("image has fewer than two partitions")
diskid = pt.get("id", "0x0").lower().replace("0x", "")
print(parts[0]["start"], parts[0]["size"], parts[1]["start"], parts[1]["size"], diskid)
PY
) || { echo "could not parse partition table" >&2; exit 2; }

echo "  disk id: $DISKID"
echo "  boot: start=$((BOOT_START * 512)) size=$((BOOT_SIZE * 512))"
echo "  root: start=$((ROOT_START * 512)) size=$((ROOT_SIZE * 512))"
if python3 - "$IMG" <<'PY'
import json, subprocess, sys
d = json.loads(subprocess.check_output(["sfdisk", "--json", sys.argv[1]]))
p = d["partitiontable"]["partitions"]
fat = p[0]["type"].lower() in {"c", "b", "e", "6", "7"}
linux = p[1]["type"].lower() == "83"
raise SystemExit(0 if fat and linux else 1)
PY
then
    pass "partition 1 is FAT, partition 2 is Linux"
else
    fail "partition 1 is FAT, partition 2 is Linux"
fi

BOOT_FAT="$TMPDIR/boot.fat"
ROOT_FS="$TMPDIR/root.ext4"
dd if="$IMG" of="$BOOT_FAT" bs=4M iflag=skip_bytes,count_bytes \
    skip="$((BOOT_START * 512))" count="$((BOOT_SIZE * 512))" status=none || exit 2
dd if="$IMG" of="$ROOT_FS" bs=4M iflag=skip_bytes,count_bytes \
    skip="$((ROOT_START * 512))" count="$((ROOT_SIZE * 512))" status=none || exit 2

boot_has() { # boot_has <path>
    mcopy -i "$BOOT_FAT" "::/$1" - >/dev/null 2>&1
}
boot_read() { # boot_read <path> (stdout)
    mcopy -i "$BOOT_FAT" "::/$1" - 2>/dev/null
}
root_has() { # root_has <path>
    debugfs -R "stat $1" "$ROOT_FS" 2>/dev/null | grep -q '^Inode:'
}
root_cat() {
    debugfs -R "cat $1" "$ROOT_FS" 2>/dev/null
}
root_link() {
    debugfs -R "stat $1" "$ROOT_FS" 2>/dev/null \
        | sed -n 's/.*Fast link dest: "\(.*\)"/\1/p' | head -1
}
root_ls() {
    # debugfs ls -p format: /inode/mode/uid/gid/name/...
    debugfs -R "ls -p $1" "$ROOT_FS" 2>/dev/null | awk -F/ 'NF>=6 {print $6}'
}
root_empty_dir() {
    [ -z "$(root_ls "$1" | grep -v -x -e '.' -e '..')" ]
}

echo
echo "Boot partition"
check "start.elf" "boot_has start.elf"
check "kernel8.img" "boot_has kernel8.img"
check "initramfs8" "boot_has initramfs8"
check "Pi Zero 2 W device tree" "boot_has bcm2710-rpi-zero-2-w.dtb"
check "lcdhat-st7735r overlay" "boot_has overlays/lcdhat-st7735r.dtbo"

BOOT_CFG="$TMPDIR/config.txt"
BOOT_CMDLINE="$TMPDIR/cmdline.txt"
boot_read config.txt > "$BOOT_CFG"
boot_read cmdline.txt > "$BOOT_CMDLINE"

check "config.txt enables SPI" "grep -qx 'dtparam=spi=on' '$BOOT_CFG'"
check "config.txt enables I2C" "grep -qx 'dtparam=i2c_arm=on' '$BOOT_CFG'"
check "config.txt loads the custom fbtft overlay" \
    "grep -qx 'dtoverlay=lcdhat-st7735r,rotate=180' '$BOOT_CFG'"
check "config.txt still uses vc4 KMS" "grep -q '^dtoverlay=vc4-kms-v3d' '$BOOT_CFG'"
check "config.txt does not load the CardputerZero overlay" "! grep -q 'dtoverlay=cardputerzero' '$BOOT_CFG'"
check "config.txt does not load the unused DRM st7735r overlay" \
    "! grep -q '^dtoverlay=adafruit-st7735r' '$BOOT_CFG'"
check "cmdline.txt has resize" "grep -qE '(^| )resize( |$)' '$BOOT_CMDLINE'"
check "cmdline.txt root uses PARTUUID" "grep -q 'root=PARTUUID=${DISKID}-02' '$BOOT_CMDLINE'"
check "cmdline.txt is quiet" "grep -q 'quiet' '$BOOT_CMDLINE'"
check "cmdline.txt keeps serial console" "grep -q 'console=serial0,115200' '$BOOT_CMDLINE'"
check "cmdline.txt sets the WiFi regulatory domain" "grep -q 'cfg80211.ieee80211_regdom=' '$BOOT_CMDLINE'"

echo
echo "Root filesystem"
check "lcdhat-menu service file" "root_has /etc/systemd/system/lcdhat-menu.service"
check "lcdhat-menu service is enabled" \
    "root_has /etc/systemd/system/multi-user.target.wants/lcdhat-menu.service"
check "lcdhat-menu service starts the menu" \
    "root_cat /etc/systemd/system/lcdhat-menu.service | grep -qx 'ExecStart=/usr/local/bin/lcdhat-menu'"
check "getty@tty1 is masked" \
    "[ \"\$(root_link /etc/systemd/system/getty@tty1.service)\" = /dev/null ]"
check "serial getty is masked" \
    "[ \"\$(root_link /etc/systemd/system/serial-getty@.service)\" = /dev/null ]"
check "SSH is not enabled" \
    "! root_has /etc/systemd/system/multi-user.target.wants/ssh.service && ! root_has /etc/systemd/system/multi-user.target.wants/sshd.service"
check "cloud-init is disabled" "root_has /etc/cloud/cloud-init.disabled"
check "userconfig first-boot override" \
    "root_has /etc/systemd/system/userconfig.service.d/10-no-firstboot.conf"
check "old cz-firstboot service is absent" \
    "! root_has /etc/systemd/system/cz-firstboot.service"
check "menu entry point installed" "root_has /usr/local/bin/lcdhat-menu"
check "menu package installed" "root_has /usr/local/lib/lcdhat/app.py"
check "menu UI installed" "root_has /usr/local/lib/lcdhat/ui.py"
check "menu admin helpers installed" "root_has /usr/local/lib/lcdhat/admin.py"
check "menu build version installed" "root_has /usr/local/lib/lcdhat/VERSION"
check "menu docs installed" "root_has /usr/local/lib/lcdhat/README.md"
check "traceroute installed" "root_has /usr/bin/traceroute"
check "firmware-misc-nonfree installed" \
    "root_cat /var/lib/dpkg/status | grep -A3 '^Package: firmware-misc-nonfree$' | grep -q 'install ok installed'"
check "cz-eth installed" "root_has /usr/local/bin/cz-eth"
check "settings directory" "root_has /var/lib/lcdhat"
check "systemd journal persists" "root_has /etc/systemd/journald.conf.d/lcdhat.conf"
check "i2c-dev module loads" "root_cat /etc/modules-load.d/lcdhat.conf | grep -qx i2c-dev"
check "fbtft modules load" \
    "root_cat /etc/modules-load.d/lcdhat.conf | grep -qx fbtft && root_cat /etc/modules-load.d/lcdhat.conf | grep -qx fb_st7735r"
check "lldpd is receive-only" "root_cat /etc/default/lldpd | grep -q -- '-r -c'"
check "machine-id is first-boot clean" \
    "[ \"\$(root_cat /etc/machine-id | tr -d '\\r\\n')\" = uninitialized ]"
check "fstab uses the boot PARTUUID" \
    "root_cat /etc/fstab | grep -q 'PARTUUID=${DISKID}-01[[:space:]]\\+/boot/firmware'"
check "fstab uses the root PARTUUID" \
    "root_cat /etc/fstab | grep -q 'PARTUUID=${DISKID}-02[[:space:]]\\+/[[:space:]]'"
check "fstab has no build placeholders" \
    "! root_cat /etc/fstab | grep -qE 'ROOTDEV|BOOTDEV'"
check "rootfs /boot/firmware mountpoint exists" "root_has /boot/firmware"
check "rootfs /boot/firmware is an empty mountpoint" "root_empty_dir /boot/firmware"
check "build helper directory removed" "! root_has /opt/lcdhat-build"
check "build policy-rc.d removed" "! root_has /usr/sbin/policy-rc.d"
check "build apt snapshot override removed" "! root_has /etc/apt/apt.conf.d/99-lcdhat-build"
check "ld.so.preload absent" "! root_has /etc/ld.so.preload"
check "build hostname not left" "! root_cat /etc/hostname | grep -qx 'raspberrypi'"
check "configured hostname is pizero-lcdhat" "root_cat /etc/hostname | grep -qx 'pizero-lcdhat'"

echo
echo "Packages and firmware"
root_cat /var/lib/dpkg/status > "$TMPDIR/status"
awk 'BEGIN{RS=""; FS="\n"} {
    pkg=""; status=""; ver="";
    for (i=1;i<=NF;i++) {
        if ($i ~ /^Package: /) pkg=substr($i,10);
        else if ($i ~ /^Status: /) status=substr($i,9);
        else if ($i ~ /^Version: /) ver=substr($i,10);
    }
    if (status ~ /ok installed$/ && pkg != "") print pkg " " ver;
}' "$TMPDIR/status" > "$TMPDIR/packages"
pkg_installed() { grep -q "^$1 " "$TMPDIR/packages"; }
for pkg in python3-pil fonts-dejavu-core python3-gpiozero python3-rpi-lgpio \
           python3-smbus2 i2c-tools lldpd netcat-openbsd network-manager \
           wpasupplicant firmware-brcm80211 initramfs-tools linux-image-rpi-v8 \
           raspi-firmware; do
    check "package $pkg" "pkg_installed $pkg"
done
check "busybox-static build helper is absent" "! pkg_installed busybox-static"

KVER="$(root_ls /usr/lib/modules | grep -E '^[0-9].*rpt-rpi-v8$' | head -1)"
[ -n "$KVER" ] || KVER="$(root_ls /usr/lib/modules | grep -E '^[0-9].*rpt' | head -1)"
check "kernel module tree exists" "[ -n '$KVER' ] && root_has /usr/lib/modules/$KVER"
if [ -n "$KVER" ]; then
    python3 - "$ROOT_FS" "$KVER" <<'PY' > "$TMPDIR/modules.builtin" 2>/dev/null
import subprocess, sys
out = subprocess.run(["debugfs", "-R", f"cat /usr/lib/modules/{sys.argv[2]}/modules.builtin", sys.argv[1]],
                     capture_output=True, text=True).stdout
sys.stdout.write(out)
PY
    module_check() { # basename, relative dir
        local base="$1" dir="$2"
        if grep -qE "/${base}\\.ko\$" "$TMPDIR/modules.builtin" 2>/dev/null; then
            return 0
        fi
        root_ls "/usr/lib/modules/$KVER/kernel/$dir" | grep -q "^${base}\\.ko"
    }
    check "fbtft core is built-in or a module" "module_check fbtft drivers/staging/fbtft"
    check "ST7735S fbtft display driver is built-in or a module" \
        "module_check fb_st7735r drivers/staging/fbtft"
    check "RTL8152 Ethernet driver is built-in or a module" "module_check r8152 drivers/net/usb"
    check "i2c-dev is built-in or a module" "module_check i2c-dev drivers/i2c"
    check "brcmfmac is built-in or a module" "module_check brcmfmac drivers/net/wireless/broadcom/brcm80211/brcmfmac"
fi
check "Pi Zero 2 W WiFi firmware" \
    "root_ls /usr/lib/firmware/brcm | grep -q '^brcmfmac43436s-sdio\\.bin$'"
check "Pi Zero 2 W board-specific WiFi firmware link" \
    "root_ls /usr/lib/firmware/brcm | grep -q '^brcmfmac43436s-sdio\\.raspberrypi,model-zero-2-w\\.bin$'"

printf '\n%d passed, %d failed\n' "$PASSED" "$FAILED"
[ "$FAILED" -eq 0 ]

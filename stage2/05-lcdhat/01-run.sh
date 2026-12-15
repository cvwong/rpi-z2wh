#!/bin/bash -e
#
# Hardware and boot configuration for the Waveshare 1.44" LCD HAT on a
# Raspberry Pi Zero 2 W.  The HAT's ST7735S panel is driven by the legacy
# fbtft fb_st7735r driver, which the Raspberry Pi kernel builds as a module.
# (The newer DRM st7735r tiny driver is not enabled in this kernel, so the
# stock adafruit-st7735r overlay cannot be used.)
#
# Waveshare 1.44" LCD HAT wiring (BCM numbering):
#   LCD  SCLK GPIO11, MOSI GPIO10, CS GPIO8, DC GPIO25, RST GPIO27, BL GPIO24
#   JOY  UP GPIO6, DOWN GPIO19, LEFT GPIO5, RIGHT GPIO26, PRESS GPIO13
#   KEYS KEY1 GPIO21, KEY2 GPIO20, KEY3 GPIO16
#
# The stock adafruit18 fbtft overlay hard-codes 128x160.  The custom
# lcdhat-st7735r overlay instantiates the same fbtft driver at 128x128 with
# the adafruit18_green address-window offsets, rotate=180 and bgr.

CFG="${ROOTFS_DIR}/boot/firmware/config.txt"
if [ ! -f "$CFG" ]; then
    CFG="${ROOTFS_DIR}/boot/config.txt"
fi

if [ ! -f "$CFG" ]; then
    echo "ERROR: neither /boot/firmware/config.txt nor /boot/config.txt exists" >&2
    exit 1
fi

# Make the injected block idempotent across rebuilt/cached root filesystems.
sed -i '/^# PIZERO-LCDHAT BEGIN$/,/^# PIZERO-LCDHAT END$/d' "$CFG"
sed -i '/^dtoverlay=adafruit-st7735r,/d' "$CFG"
sed -i '/^dtoverlay=lcdhat-st7735r/d' "$CFG"

BOOT_DIR="$(dirname "$CFG")"
mkdir -p "${BOOT_DIR}/overlays"
install -m 0644 files/lcdhat-st7735r.dtbo \
    "${BOOT_DIR}/overlays/lcdhat-st7735r.dtbo"

cat >> "$CFG" <<'CONFIG'

# PIZERO-LCDHAT BEGIN
# Waveshare 1.44" 128x128 ST7735S LCD HAT via fbtft fb_st7735r.
# The driver is built as CONFIG_FB_TFT_ST7735R=m; the overlay sets the
# 128x128 geometry and the adafruit18_green +2/+1 address-window offsets.
dtparam=i2c_arm=on
dtparam=spi=on
dtoverlay=lcdhat-st7735r,rotate=180
disable_splash=1
# PIZERO-LCDHAT END
CONFIG

# Run the menu in a quiet frame.  The panel is not tty1; the kernel console
# stays on HDMI/serial so a failed menu can still be diagnosed.  Keep the
# stock resize token: it is what grows the root partition to the card size.
for CMD in "${ROOTFS_DIR}/boot/firmware/cmdline.txt" "${ROOTFS_DIR}/boot/cmdline.txt"; do
    [ -f "$CMD" ] || continue

    awk '{
        out = ""
        for (i = 1; i <= NF; i++) {
            t = $i
            if (t == "splash" || t == "plymouth.ignore-serial-consoles") continue
            if (t == "quiet" || t ~ /^loglevel=/ || t ~ /^consoleblank=/) continue
            if (t ~ /^cfg80211\.ieee80211_regdom=/) continue
            out = out (out == "" ? "" : " ") t
        }
        print out
    }' "$CMD" > "${CMD}.tmp"
    mv "${CMD}.tmp" "$CMD"

    for TOKEN in quiet loglevel=3 consoleblank=0; do
        grep -qF -- "$TOKEN" "$CMD" || sed -i "s|\$| ${TOKEN}|" "$CMD"
    done
    if [ -n "${WPA_COUNTRY:-}" ]; then
        sed -i "s|\$| cfg80211.ieee80211_regdom=${WPA_COUNTRY}|" "$CMD"
    fi

    # Keep the legacy /boot/cmdline.txt link/doc copy in step when present.
done

# userspace I2C for the PiSugar battery gauge (smbus2) and i2c-tools.
install -d "${ROOTFS_DIR}/etc/modules-load.d"
cat > "${ROOTFS_DIR}/etc/modules-load.d/lcdhat.conf" <<'MODULES'
i2c-dev
fbtft
fb_st7735r
MODULES

# Keep a useful journal across reboots; the panel itself has no console.
install -d "${ROOTFS_DIR}/etc/systemd/journald.conf.d" "${ROOTFS_DIR}/var/log/journal"
cat > "${ROOTFS_DIR}/etc/systemd/journald.conf.d/lcdhat.conf" <<'JOURNAL'
[Journal]
Storage=persistent
SystemMaxUse=30M
JOURNAL

# lldpd stays receive-only (the same choice as the CardputerZero image so
# plugging into a managed switch does not announce this device).
if [ -d "${ROOTFS_DIR}/etc/default" ]; then
    printf '%s\n' 'DAEMON_ARGS="-r -c"' > "${ROOTFS_DIR}/etc/default/lldpd"
fi

# No local login: hide the console login prompt behind the menu.  The
# export-image stage also masks tty1, so a package upgrade cannot bring it
# back unnoticed.
on_chroot <<'CHROOT'
systemctl mask getty@tty1.service || true
systemctl disable userconfig.service 2>/dev/null || true
CHROOT

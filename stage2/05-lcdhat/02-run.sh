#!/bin/bash -e
#
# Install the LCD HAT menu and its support tools.

install -d "${ROOTFS_DIR}/usr/local/lib"
rm -rf "${ROOTFS_DIR}/usr/local/lib/lcdhat"
cp -a files/lcdhat "${ROOTFS_DIR}/usr/local/lib/lcdhat"
find "${ROOTFS_DIR}/usr/local/lib/lcdhat" -type d -name __pycache__ -prune -exec rm -rf {} +
find "${ROOTFS_DIR}/usr/local/lib/lcdhat" -type f -name '*.pyc' -delete
chmod -R u=rwX,go=rX "${ROOTFS_DIR}/usr/local/lib/lcdhat"
# The on-LCD Software page compares this with the GitHub main commit.
printf '%s\n' "${GIT_HASH:-unknown}" > "${ROOTFS_DIR}/usr/local/lib/lcdhat/VERSION"
chmod 0644 "${ROOTFS_DIR}/usr/local/lib/lcdhat/VERSION"
install -D -m 0755 files/lcdhat-menu "${ROOTFS_DIR}/usr/local/bin/lcdhat-menu"
install -D -m 0644 files/lcdhat-menu.service \
  "${ROOTFS_DIR}/etc/systemd/system/lcdhat-menu.service"
install -d "${ROOTFS_DIR}/var/lib/lcdhat"

# Wired diagnostics are the same tested cz-eth that shipped with the
# CardputerZero image.  The menu runs it as a root child (it only reads).
install -D -m 0755 files/cz-eth "${ROOTFS_DIR}/usr/local/bin/cz-eth"

# NetworkManager must be ready for the Wi-Fi pages, but the menu starts with
# or without it and simply shows the current state.
on_chroot <<'CHROOT'
apt-get update -qq
# The cached image has a held package from the first build.  A normal install
# wants to change it; download/extract just the traceroute payload instead.
cd /tmp
apt-get download traceroute
dpkg-deb -x /tmp/traceroute_*.deb /
rm -f /tmp/traceroute_*.deb
apt-get clean
systemctl enable lcdhat-menu.service
systemctl enable lldpd.service
systemctl mask getty@tty1.service || true
systemctl disable userconfig.service 2>/dev/null || true
# ENABLE_CLOUD_INIT=0 in the build config only skips pi-gen's seed files; the
# Debian package still comes in.  This is an appliance, not a cloud instance.
# The supported off switch plus unit masks keeps cloud-init out of the boot.
install -d /etc/cloud
touch /etc/cloud/cloud-init.disabled
systemctl mask cloud-init.target cloud-init-main.service \
    cloud-init-network.service cloud-init-local.service \
    cloud-config.service cloud-final.service cloud-init-hotplugd.service \
    cloud-init-hotplugd.socket 2>/dev/null || true
CHROOT

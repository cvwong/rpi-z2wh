#!/bin/bash -e
# This image boots from power-on straight into /usr/local/bin/lcdhat-menu on
# the LCD HAT.  There is no tty1 login prompt and no first-boot account wizard:
# the account is created during the build, and the only local UI is the
# joystick menu.  SSH, if enabled in the build config, is still a normal
# remote login and is separate from the panel UI.
#
# Neutralise userconfig with an ExecStart override rather than a mask, so
# Wants=/After= dependencies stay satisfiable (the stock pi-gen approach).
install -d "${ROOTFS_DIR}/etc/systemd/system/userconfig.service.d"
printf '[Service]\nExecStart=\nExecStart=/bin/true\n' \
  > "${ROOTFS_DIR}/etc/systemd/system/userconfig.service.d/10-no-firstboot.conf"
chmod 644 "${ROOTFS_DIR}/etc/systemd/system/userconfig.service.d/10-no-firstboot.conf"

# Do not hand tty1 to agetty.  The panel is the UI; a getty would write over
# the framebuffer and, worse, wait for a username nobody can type.
on_chroot << 'CHROOT'
systemctl disable getty@tty1.service 2>/dev/null || true
systemctl mask getty@tty1.service
# The UART keeps printing the kernel command line, but it must not present a
# login prompt either.  Masking the template disables all serial-getty ports.
systemctl mask serial-getty@.service serial-getty@ttyAMA0.service \
    serial-getty@ttyS0.service 2>/dev/null || true
systemctl disable userconfig.service 2>/dev/null || true
CHROOT

# netplan warns on world-readable config files.
if [ -f "${ROOTFS_DIR}/lib/netplan/00-network-manager-all.yaml" ]; then
    chmod 600 "${ROOTFS_DIR}/lib/netplan/00-network-manager-all.yaml"
fi

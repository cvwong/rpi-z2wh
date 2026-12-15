# PiZero 2 W + Waveshare 1.44" LCD HAT image

This fork turns [cvwong/cardputerzero-pigen](https://github.com/cvwong/cardputerzero-pigen)
into an image for:

* Raspberry Pi Zero 2 W (arm64)
* Waveshare 1.44" LCD HAT, 128x128 ST7735S, SPI, 5-way joystick + 3 keys
* Waveshare Ethernet/USB HUB HAT (RTL8152B USB Ethernet + 3-port USB hub)
* Optional USB Wi-Fi dongle on the HUB HAT (the menu auto-detects it;
  `rtw88_8822bu` / Realtek RTL88x2BU is tested)
* PiSugar 2/3 battery (I2C battery telemetry)

It boots **straight into a joystick menu**. There is no tty1 login prompt and
no first-boot account wizard.  The menu is the only local UI.  SSH is disabled
in the example build configuration, but the **Remote** menu can enable or
disable it at runtime; the image still ships the default `pi`/`raspberry`
account, so change that password before opening SSH to a network.

![Main menu](docs/screenshots/main.png)
![Wi-Fi password keyboard](docs/screenshots/keyboard.png)
![Wi-Fi scan](docs/screenshots/scan.png)
![System menu](docs/screenshots/system.png)
![Remote access](docs/screenshots/remote.png)

## The hardware map

The Pi Zero 2 W Raspberry Pi kernel builds the legacy fbtft `fb_st7735r`
driver (`CONFIG_FB_TFT_ST7735R=m`) but not the newer DRM `st7735r` tiny driver.
The stock `adafruit18` overlay is hard-coded to 128x160, so this fork ships a
small custom overlay, `lcdhat-st7735r.dtbo`, that instantiates the same fbtft
driver at 128x128 with the `adafruit18_green` address-window offsets,
`rotate=180`, `bgr`, and the Waveshare GPIOs.  `stage2/05-lcdhat/01-run.sh`
installs the overlay and appends:

```ini
dtparam=i2c_arm=on
dtparam=spi=on
dtoverlay=lcdhat-st7735r,rotate=180
disable_splash=1
```

The committed `.dtbo` is built from
`stage2/05-lcdhat/files/lcdhat-st7735r.dts` with `dtc -@ -I dts -O dtb`; the
`.dts` is the source of truth for the GPIO and fbtft properties.

Those are the Waveshare pins:

| Function | BCM GPIO |
| --- | ---: |
| LCD SCLK / MOSI / CS | 11 / 10 / 8 |
| LCD DC / RST / BL | 25 / 27 / 24 |
| Joystick up / down / left / right / press | 6 / 19 / 5 / 26 / 13 |
| KEY1 / KEY2 / KEY3 | 21 / 20 / 16 |

The joystick and keys are read with `gpiozero` (`python3-gpiozero` +
`python3-rpi-lgpio`); the fbtft display is a 128x128, 16-bpp framebuffer
rendered with Pillow and written to `/dev/fbN`.  The menu runs as a systemd
service (`lcdhat-menu.service`) directly on the framebuffer.  It does not need
a desktop, X, Wayland, or an X11 terminal.  The fbtft backlight class device
has `max_brightness=0`, so the menu switches it through `bl_power` instead of
`brightness`.

The Waveshare Ethernet HAT uses the standard `r8152` kernel driver and
NetworkManager, so it appears as an ordinary USB Ethernet interface.  The
menu's Ethernet page runs the same `cz-eth` diagnostics that shipped with the
CardputerZero image (link, DHCP lease, LLDP/CDP switch, ping/DNS, ARP sweep,
TCP ports).

The menu enumerates **all** NetworkManager Wi-Fi interfaces and labels each as
`Built-in (wlan0)` or `USB (wlan1)`.  **Auto** prefers a USB dongle when one
is present (the built-in remains available), and **Wi-Fi → Wi-Fi device** lets
you pin a specific interface.  Connections created by the menu use a
per-interface profile name (`SSID (wlan1)`) so using the dongle does not
delete the built-in profile.  `firmware-misc-nonfree` is included for common
MediaTek/Ralink/Realtek USB dongles; dongles requiring an out-of-tree driver
still need that driver installed.

The PiSugar battery is read directly over I2C (`smbus2`) at 0x57 (PiSugar 3)
or 0x75 (PiSugar 2); a kernel `/sys/class/power_supply` battery is also
accepted.  There is no `pisugar-server` daemon dependency.

## Controls

| Control | Action |
| --- | --- |
| Joystick up / down | move the selection, or scroll text |
| Joystick left | back / previous page |
| Joystick press | select, or type the highlighted key |
| KEY1 (left key) | back / cancel |
| KEY2 (middle key) | return to the main menu |
| KEY3 (right key) | panel backlight off; any control wakes it |

The four joystick directions are rotated to match the display rotation, so
changing **Display → Rotation** also keeps the joystick aligned with the
screen.  The physical joystick remains on the right side of the Waveshare
board.

The on-screen keyboard's bottom row is `abc`/`ABC`/`123`/`#+=` (cycle the
character set), `<`/`>` (move the text cursor), `SPC`, `DEL`, `ESC`, `OK`.
It supports lowercase, uppercase, digits, and the punctuation needed for WPA
passphrases.  The password field is masked; SSIDs are shown as typed.  The
cursor can be moved into existing text, and typing/DEL insert or delete at
that position.

## Menu

* **Wi-Fi** — scan and join, hidden network, radio on/off, current connection
  details, **Wi-Fi device** (Auto = USB-first, or pin built-in/USB), IPv4
  settings (DHCP or a static address/gateway/DNS), forget the active
  connection.  WPA/WPA2, WPA3/SAE and WPA2/WPA3 mixed networks are attempted
  with NetworkManager.  Enterprise (802.1X) and WEP networks are not
  supported by the menu.
* **Ethernet** — `cz-eth status`, link, DHCP lease, switch LLDP/CDP, internet
  check, ARP sweep, TCP ports.
* **System** — Overview (hostname, OS, kernel, uptime, load, temperature,
  memory, disk, battery, Wi-Fi/Ethernet names and IPv4 addresses), Network
  tools (interfaces, routes, ping gateway/1.1.1.1, DNS lookup, traceroute,
  Wi-Fi details, static IPv4), Remote access, Time & clock (NTP status/sync,
  timezone, set date/time, RTC status), Maintenance (service status, menu/
  NetworkManager logs, warnings, restart NetworkManager) and Software
  (version, GitHub check, menu update).
* **Remote** — SSH server on/off (enables or disables `ssh.service` and
  `ssh.socket`), hostname/mDNS status, IPv4 addresses, and a default-password
  reminder.  Enabling SSH requires the current `pi`/`raspberry` password to
  be changed first on any network you do not fully trust.
* **Display** — screen timeout, screen rotation, turn screen off.  Choosing a
  rotation rewrites `config.txt` and offers to reboot immediately.
* **Power** — reboot or shutdown.

The top bar shows the page title, `W` Wi-Fi state (green connected, amber
radio on but not connected, grey radio off), `E` Ethernet link, battery
percentage and the clock.  Screen blanking defaults to 5 minutes and is
adjustable in **Display**.

## Boot/login behaviour

`lcdhat-menu.service` is enabled and `getty@tty1.service` is masked.  The
`userconfig.service` override from the CardputerZero image is kept disabled,
so the stock Raspberry Pi OS first-boot user wizard does not appear.

The build still creates the first user required by pi-gen (the example config
uses `pi` / `raspberry`).  `ENABLE_SSH=0` in `config.pizero-lcdhat` means SSH
is off at boot, and serial gettys are masked as well.  The **Remote** menu
can turn SSH on at runtime; change the default password (`passwd`) before
doing so.  The serial console still carries kernel/early-boot diagnostics
(`console=serial0,115200`) but does not present a login prompt.

## Build

### Normal pi-gen build (root)

```sh
sudo ./build.sh -c config.pizero-lcdhat
```

The image lands under `deploy/`.  The example config uses:

* arm64 (`ARCH=arm64`)
* only `stage0 stage1 stage2` (Lite — no desktop)
* `TIMEZONE_DEFAULT=Asia/Kuala_Lumpur`
* `WPA_COUNTRY=MY`
* hostname `pizero-lcdhat`
* SSH disabled, first-boot rename disabled

If your environment needs a different resolver during the build, pass
`BUILD_NAMESERVER=<ip>` on the command line (it is written only into the
build chroot, not the final image outside NetworkManager).

### Build without root

On a machine with no sudo, use the unprivileged builder:

```sh
./tools/build-unprivileged.sh -c config.pizero-lcdhat
```

It creates a user namespace, runs the arm64 userland under
`qemu-aarch64-static`, and uses a matching arm64 `libfakeroot` client with the
host's fakeroot daemon to preserve file ownership.  The actual image is
assembled with `mke2fs -d`, `mkfs.vfat`, mtools, parted and xz, without loop
mounts or root.  Requirements are listed at the top of the script.

The unprivileged helper skips `export-image/02-set-sources` (an extra apt
dist-upgrade) by default; set `LCDHAT_EXPORT_UPGRADE=1` to include it.  Both
build paths install the same pi-gen stages and run the same finalisation
cleanup.  Each stage/sub-stage is a fakeroot checkpoint in
`work/<name>-unpriv/steps/`; delete a `.done` marker to rerun that step.
The unprivileged build cannot mount sysfs, which `MODULES=dep` needs, so it
generates the shipped initramfs with `MODULES=most` and leaves the stock
`MODULES=dep` setting in the image for later kernel updates.  A normal root
build produces the standard, smaller `MODULES=dep` initramfs.

## Tests

```sh
tests/run-lcdhat-tests.sh
tools/verify-lcdhat-image.sh deploy/<image>.img.xz
```

The 85 host tests cover the keyboard state machine including the text cursor,
nmcli terse parsing and argument construction, multi-Wi-Fi device selection,
SSH/timezone/update helpers, PiSugar register decoding, framebuffer pixel
encoding, Pillow rendering, the status header, and the screenblank/event
loop.  No GPIO, SPI, or Raspberry Pi is required.
`tools/lcdhat-screenshots.py` regenerates the documentation PNGs.

`verify-lcdhat-image.sh` reads the partitions with `sfdisk`, `mcopy` and
`debugfs` (no root or loop mounts) and checks the custom ST7735S overlay, the fbtft driver,
forced boot settings, the no-login systemd units, the menu service and app,
the PiZero/PiSugar packages, the kernel, and the Waveshare Ethernet driver.

The CardputerZero-specific stages, tests, `tools/verify-image.sh` and the old
GitHub Actions workflow are retained in the tree as upstream reference; the
PiZero port uses `config.pizero-lcdhat`, `stage2/05-lcdhat` and the commands
above.

## Flash

After a build:

```sh
xz -dc deploy/<image>.img.xz | sudo dd of=/dev/sdX bs=4M status=progress conv=fsync
```

or use Raspberry Pi Imager / balenaEtcher and flash the `.img.xz` **without**
Imager's OS customisation.  The image brings its own Wi-Fi menu; Imager's
first-run files are not needed and would bypass the menu's account story.

The image grows its root partition on first boot using the standard
Raspberry Pi OS `resize` initramfs path.

## Known limits

* Enterprise Wi-Fi (802.1X), WEP, and WPA-PSK with unusual non-ASCII
  passphrases are not supported by the menu.
* USB Wi-Fi support depends on the kernel driver and firmware.  The menu
  detects any interface NetworkManager exposes, but a dongle whose driver is
  not in the Raspberry Pi kernel needs an external driver package.  The
  tested RTL88x2BU uses the in-kernel `rtw88_8822bu` driver and works.
* There is no terminal on the LCD.  SSH is off at boot; the Remote menu can
  enable it.  The menu is the appliance UI.
* The Time page uses systemd's NTP/timezone support.  The PiSugar 3's own I2C
  RTC is not integrated, so "RTC time" is only shown when a kernel RTC exists.
* Static IPv4 changes are applied immediately and can drop the current Wi-Fi
  link.  The menu is local, so you can still change it back from the panel;
  use DHCP if the address is unreachable.
* `Software → Update menu` downloads the current GitHub `main` menu package
  into `/usr/local/lib/lcdhat`, backs up the old package under
  `/var/lib/lcdhat/backups/`, and restarts the service.  It needs outbound
  HTTPS; only update from a commit you trust.  The image's build commit is
  stored in `/usr/local/lib/lcdhat/VERSION`.
* The menu's Shutdown runs `systemctl poweroff`; it does not send the PiSugar
  battery's I2C force-shutdown command.  Use the PiSugar power button if your
  model needs the battery output cut explicitly.
* Screen rotation is written to `/boot/firmware/config.txt`; the menu offers
  to reboot immediately because the kernel overlay only reads it at boot.
* The CardputerZero hardware stages (`stage2/05-cardputerzero` and
  `stage2/06-cpz-features`) are disabled with `SKIP`; the useful networking
  tools (`cz-eth`) are carried into `stage2/05-lcdhat`.

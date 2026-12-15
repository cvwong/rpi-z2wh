# PiZero LCD HAT menu

This device boots directly into a joystick menu on the Waveshare 1.44" 128x128
LCD HAT.  There is no tty1 login prompt and no first-boot account wizard.

## Controls

* Joystick up/down: move the selection or scroll.
* Joystick press: select / type the highlighted key.
* Joystick left: back (in menus and text pages).
* Joystick directions follow the screen rotation chosen in Display.
* KEY1: back / cancel.
* KEY2: return to the main menu.
* KEY3: switch the panel backlight off; any control wakes it.

The on-screen keyboard's bottom row is:

* `abc` / `ABC` / `123` / `#+=`: cycle the character set.
* `<` / `>`: move the text cursor within the field.
* `SPC`: space.
* `DEL`: delete the character before the cursor.
* `ESC`: cancel.
* `OK`: accept.

## Wi-Fi

The Wi-Fi page scans with NetworkManager, lists the strongest access points,
and prompts for a password with the on-screen keyboard.  Hidden networks are
supported; open hidden networks use a blank password.  Enterprise (802.1X)
networks are not supported by the menu.

The radio can be switched off to save battery.  The `W` in the header is green
when connected, amber when the radio is on without a connection, and grey
when the radio is off.  `E` is the USB Ethernet HAT.

`Wi-Fi device` lists every NetworkManager Wi-Fi interface as `Built-in
(wlan0)` or `USB (wlan1)`.  **Auto** prefers a USB dongle when present; the
built-in remains available from the same page.  The selected device is used
for scans, connections, details and the header's `W` indicator.  Menu-created
profiles are named per interface (`SSID (wlan1)`) so the built-in profile is
not removed when the dongle is used.

`IPv4 settings` on the Wi-Fi page shows the current method and can switch the
active connection between DHCP and a static address, gateway and DNS.  Static
changes apply immediately and can interrupt the current link.

## Ethernet and battery

`Ethernet` runs the same `cz-eth` diagnostics as the CardputerZero image
(link, DHCP lease, LLDP/CDP switch, ping/DNS, ARP sweep, TCP ports).
The `Waveshare Ethernet/USB HUB HAT` is a USB RTL8152B device and is handled
by NetworkManager.

The battery percentage comes from the PiSugar 2/3 I2C gauge (or a
`/sys/class/power_supply` battery if one is exposed by the kernel).

## Remote, time and maintenance

* **Remote**: SSH server on/off.  The toggle enables/disables `ssh.service`
  and `ssh.socket`; the default `pi`/`raspberry` password is still present in
  the image, so change it before enabling SSH on an untrusted network.
  Hostname, `.local` mDNS state, IPv4 addresses and a password reminder are
  also shown.
* **System → Network tools**: interfaces, routes, ping, DNS lookup,
  traceroute, Wi-Fi details and IPv4 settings.
* **System → Time & clock**: NTP status and sync, timezone menu, manual date/
  time (turns NTP off) and RTC status from systemd.  The PiSugar 3's I2C RTC
  is not integrated.
* **System → Maintenance**: service states, menu/NetworkManager logs,
  warnings, and NetworkManager restart.
* **System → Software**: build version, GitHub `main` check, and an in-place
  menu update from GitHub.  The update backs up the old package under
  `/var/lib/lcdhat/backups/` and restarts `lcdhat-menu.service`.

## Files

* `/usr/local/lib/lcdhat/` — menu source.
* `/usr/local/lib/lcdhat/VERSION` — image build commit (for the Software page).
* `/var/lib/lcdhat/backups/` — previous menu package before an update.
* `/var/lib/lcdhat/settings.json` — screen timeout.
* `/boot/firmware/config.txt` — the `lcdhat-st7735r` overlay line.
* `journalctl -u lcdhat-menu` — menu logs.

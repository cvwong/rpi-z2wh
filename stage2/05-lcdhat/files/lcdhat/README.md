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
* `SPC`: space.
* `DEL`: backspace.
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

## Ethernet and battery

`Ethernet` runs the same `cz-eth` diagnostics as the CardputerZero image
(link, DHCP lease, LLDP/CDP switch, ping/DNS, ARP sweep, TCP ports).
The `Waveshare Ethernet/USB HUB HAT` is a USB RTL8152B device and is handled
by NetworkManager.

The battery percentage comes from the PiSugar 2/3 I2C gauge (or a
`/sys/class/power_supply` battery if one is exposed by the kernel).

## Files

* `/usr/local/lib/lcdhat/` — menu source.
* `/var/lib/lcdhat/settings.json` — screen timeout.
* `/boot/firmware/config.txt` — the `lcdhat-st7735r` overlay line.
* `journalctl -u lcdhat-menu` — menu logs.

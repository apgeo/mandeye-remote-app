# Installation on the scanner

Everything the scanner needs, for installation without internet. **Not yet tried on a real scanner** (plan, Part D);
make a copy of the SD card first.

1. On a PC: `installer/bundle.sh CONTROLLER_BUILD_DIR` writes `dist/mandeye-remote-<version>/`. Copy that folder to a USB stick.
2. On the scanner, with the stick plugged in: `sudo sh /media/usb/mandeye-remote-<version>/setup.sh --country XX`
   (two letters of the country you are in; radio rules depend on it).
3. Scan the QR code it prints with the app, or open the link it prints in a browser that is joined to the scanner's WiFi.
   `sudo mandeye-remote qr` prints both again. The link contains the access code, so treat it like a password.

| Command | Effect |
|---|---|
| `setup.sh --check` | Only looks: system, controller, disk, WiFi adapter. Changes nothing |
| `setup.sh --country XX` | Installs gateway, fixed controller program and access point |
| `... --keep-controller` | Leaves the controller as it is; the app then shows only the state |
| `... --no-wifi` | No access point |
| `sudo mandeye-remote uninstall` | Puts everything back as it was, including the controller program |

What it changes:

- **Controller:** only `/opt/mandeye/control_program` and `/opt/mandeye/liblivox2_lib.so` are replaced, and only when
  version 0.82 is installed. The originals are kept in `/var/lib/mandeye-remote/original/`. The hardware profile is read
  from the installed package.
- **Gateway:** `/opt/mandeye-gateway`, `/etc/mandeye-gateway.toml` and a service that runs as the user of the controller.
- **Live view and map:** a second service from the same folder, which receives copies of the lidar's network packets. It works only while
  a phone shows the view, and for the map until two hours after that, with at most 60 % of one processor core. `mandeye-remote live off` switches it off for good.
- **WiFi:** `hostapd` and `dnsmasq` with their own settings, for the USB adapter only: 5 GHz, WPA2, a random password,
  addresses 10.55.0.x. NetworkManager is told to leave the adapter alone.
- **Firewall:** on the WiFi side only address assignment, name lookup and the gateway are open. The controller's own ports
  8003 and 5556, SSH and forwarding to the lidar's network are blocked. Other network connections are not touched.

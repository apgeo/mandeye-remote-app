# Installation on the scanner

Everything the scanner needs, for installation without internet. Tried on one real scanner so far (with `--keep-wifi`);
make a backup of the scanner first.

1. On a PC: `installer/bundle.sh CONTROLLER_BUILD_DIR` writes `dist/mandeye-remote-<version>/`. Copy that folder to a USB stick.
2. On the scanner, with the stick plugged in: `sudo sh /media/usb/mandeye-remote-<version>/setup.sh --country XX`
   (two letters of the country you are in; radio rules depend on it). If the scanner already offers its own WiFi, setup stops and
   lets you choose, see below.
3. Scan the QR code it prints with the app, or open the link it prints in a browser that is joined to the scanner's WiFi.
   `sudo mandeye-remote qr` prints both again. The link contains the access code, so treat it like a password.

| Command | Effect |
|---|---|
| `setup.sh --check` | Only looks: system, controller, disk, WiFi adapter. Changes nothing |
| `setup.sh --country XX` | Installs gateway, fixed controller program and access point |
| `... --keep-controller` | Leaves the controller as it is; the app then shows only the state |
| `... --replace-wifi` | The scanner already is an access point: switch that one off and start ours |
| `... --keep-wifi` | Leave the existing access point as it is; the gateway listens there, `--country` is not needed |
| `... --ssh-on-wifi` | Allow SSH over the new access point. Useful when WiFi is the only way to reach the scanner |
| `... --no-wifi` | No access point |
| `sudo mandeye-remote poweroff off` | The app may no longer switch the scanner off; `on` allows it again |
| `sudo mandeye-remote rest 10` | The lidar goes to rest after 10 minutes without a recording (5 after the installation); `rest off`: never |
| `sudo mandeye-remote extras` | Lists the optional services of the recorder (cameras, GNSS receiver, display); `extras camera0 off` or `on` switches one. Useful when one fails again and again because its hardware is not there |
| `sudo mandeye-remote usb2 off` | A USB 3 stick is no longer changed to USB 2 when the scanner starts; `on` does it again |
| `sudo mandeye-remote statistics off` | No phone may read statistics, whatever is chosen in the app; `on` allows it again |
| `sudo mandeye-remote logs off` | The same for the logs of the scanner |
| `sudo mandeye-remote telemetry off` | No phone may switch on the telemetry of recordings; `on` allows it again (it stays off until somebody chooses it in the app) |
| `sudo mandeye-remote uninstall` | Puts everything back as it was, including the controller program |

What it changes:

- **Controller:** only `/opt/mandeye/control_program` and `/opt/mandeye/liblivox2_lib.so` are replaced, and only when
  version 0.82 is installed. Version and hardware profile are read from the program itself, so it does not matter whether it came
  from a Debian package or was built on the scanner. The originals are kept in `/var/lib/mandeye-remote/original/`. A program that
  somebody puts in later is not touched by `uninstall`.
- **Gateway:** `/opt/mandeye-gateway`, `/etc/mandeye-gateway.toml` and a service that runs as the user of the controller. It is in the
  group `systemd-journal`, to read the scanner's log when the app asks for it. `/var/lib/mandeye-gateway` remembers what was switched off in the app, as
  empty files. Logs and statistics themselves are never stored.
- **Live view and map:** a second service from the same folder, which receives copies of the lidar's network packets. It works only while
  a phone shows the view. The map also goes on while the app follows a recording (setting "Map from the start of the recording"), and after the
  phone has gone for at most two hours, or about 15 minutes if nothing is recorded. At most 60 % of one processor core. `mandeye-remote live off` switches it off for good.
- **Switching off from the app:** a small service of its own, `mandeye-poweroff`, that can do nothing else. The gateway has no rights for it and
  only asks, after everything is written to the stick and never while something is being recorded.
- **WiFi:** `hostapd` and `dnsmasq` with their own settings, for the USB adapter only: 5 GHz, WPA2, a random password,
  addresses 10.55.0.x. NetworkManager is told to leave the adapter alone. If 5 GHz does not start, 2.4 GHz is used. It starts whenever
  the adapter is plugged in.
- **USB stick:** when the scanner starts, a stick that runs as USB 3 is changed to USB 2. USB 3 disturbs WiFi at 2.4 GHz beside it: on a real
  scanner the network was invisible in 4 of 4 starts with the adapter next to such a stick. USB 2 is still far faster than a recording. If the
  stick does not come back that way, USB 3 is switched on again. `mandeye-usb-wifi status` shows what happened.
- **Adapter plugged in again:** Debian's `hostapd` does not notice that and stays silent, therefore it is started again. If the adapter's driver
  crashes when it is pulled out (seen with kernel 6.6.31), only a restart of the scanner helps: do not unplug it while the scanner runs.
- **An access point that was there before** (Debian's `hostapd` and `dnsmasq`, address from `dhcpcd`): with `--replace-wifi` its services
  are switched off and one marked entry in `/etc/dhcpcd.conf` keeps the adapter free. Its settings stay. It comes back with
  `uninstall`, and by itself when the new access point does not start. The switch is the last step and goes on when the
  connection over the old WiFi breaks; the QR code is printed before it.
- **Firewall:** on the WiFi side only address assignment, name lookup and the gateway are open. The controller's own ports
  8003 and 5556, SSH (unless `--ssh-on-wifi`) and forwarding to the lidar's network are blocked. Other network connections are not touched.
  With `--keep-wifi` there is no firewall: everybody with that WiFi's password reaches all of the scanner.

Trials without a scanner: `trial.sh` (containers, Bookworm and Trixie) and `trial-system.sh` (a whole virtual scanner with simulated
WiFi: replacing and keeping an access point, restart, pulling the adapter, a radio that does not start, uninstalling).

# Installation on the scanner

Everything the scanner needs, for installation without internet. Tried on one real scanner so far (with `--keep-wifi`);
make a backup of the scanner first.

## From a PC with a network cable

Unpack `mandeye-scanner-<version>-from-pc.zip`, connect scanner and PC with a network cable, switch the scanner on and wait a minute. Then

- Windows: double-click `install-on-scanner.cmd`
- Linux: `sh install-on-scanner.sh`

If the lidar is on the scanner's only network port, plug a USB network adapter into the scanner for the PC.

It looks for the scanner, copies the package, asks what it has to know and prints the code for the app. It works for a system on which nothing was installed yet, for
one with the original recorder, and for updates. Neither PC nor scanner need internet. Options of setup go behind the address: `install-on-scanner find --check`.

The scanner needs 64-bit Raspberry Pi OS or Debian with SSH switched on. On a system **without recorder** the package installs that too: program, services, libraries,
the right to use the pins, USB stick at `/media/usb`, the fixed address 192.168.1.5 for the lidar on `eth0` (where NetworkManager is in charge) and, on Raspberry Pi 5 and
Compute Module 5, the clock service for the lidar. Setup asks which kind of scanner it is. Optional hardware (cameras, GNSS receiver, serial ports in `config.txt`) is not set up.

**No WiFi adapter yet?** Everything is installed all the same. The network comes on by itself about half a minute after the first adapter is plugged in, with the
name and password of the code that setup printed.

## With a USB stick

One file, `mandeye-remote-<version>-arm64.run`, installs and updates. Copy it to a USB stick.

1. Is the copy good, and what would happen? `sudo sh /media/usb/mandeye-remote-<version>-arm64.run --check` changes nothing.
2. On the scanner, with the stick plugged in: `sudo sh /media/usb/mandeye-remote-<version>-arm64.run --country XX`
   (two letters of the country you are in; radio rules depend on it). If the scanner already offers its own WiFi, setup stops and
   lets you choose, see below.
3. Scan the QR code it prints with the app, or open the link it prints in a browser that is joined to the scanner's WiFi.
   `sudo mandeye-remote qr` prints both again. The link contains the access code, so treat it like a password.

## Update

    sudo sh /media/usb/mandeye-remote-<version>-arm64.run

The same file and no options: from any earlier version (tried from 0.2.1 on), in one step. Access code, WiFi, settings and everything that was switched on or off
stay as they are.

- **During a recording** nothing is changed. Setup asks whether to stop and save it first (`--stop-recording`: yes, without asking).
- **All or nothing.** The version from before is kept. If the new one does not answer, setup puts the old one back by itself. After a power cut in the
  middle the scanner does that at its next start and then starts once more, so that start takes longer. Do not switch it off in between; if it happens, it begins again.
- **The connection may break**, for example when you work over the scanner's own WiFi: setup goes on to the end. Afterwards `sudo mandeye-remote version` tells how it ended.
- **The recorder** (controller) is replaced only when the new version brings another build of it. If somebody has put in a different one since, that one stays.
- `sudo mandeye-remote back` goes back to the version before the last update, with the settings of that time (`back --stop-recording` stops and saves a recording first). `sudo mandeye-remote version` shows both.

## Which scanners

64-bit Raspberry Pi OS or Debian. Tried on one real scanner (Compute Module 5, Bookworm, with the original recorder): update and first installation, also from a Windows PC without a WiFi adapter. Everything else, also systems without recorder, only without the hardware.

| | Bookworm (12) | Trixie (13) |
|---|---|---|
| Phone connection (gateway, WiFi, live view) | yes | yes |
| Recorder, in place of version 0.82 or where there is none | every hardware profile of the controller: CM5, Pi 5, Pi 4, both CM4 | the same builds, with the one library that Debian 13 no longer has (`libgpiod.so.2`) |

Older systems (Bullseye) and 32-bit ones are refused before anything is changed.

## Options and commands

| Command | Effect |
|---|---|
| `--check` | Only looks: version, system, controller, disk, WiFi adapter. Changes nothing |
| `--country XX` | Installs gateway, fixed controller program and access point |
| `--device NAME` | On a system without recorder: the kind of scanner, for example `mandeye-direct-cm5` |
| `--user NAME` | On a system without recorder: the user it runs as. Otherwise the one who called `sudo` |
| `--stop-recording` | Stops and saves a running recording first |
| `--anyway` | Goes on although the recorder does not answer, so that nobody knows whether it is recording |
| `--replace-controller` | In an update: also replaces a recorder that somebody else put in, or that was left alone at the installation |
| `--older` | Installs a version that is older than the one that is there |
| `--keep-controller` | Leaves the controller as it is; the app then shows only the state |
| `--replace-wifi` | The scanner already is an access point: switch that one off and start ours |
| `--keep-wifi` | Leave the existing access point as it is; the gateway listens there, `--country` is not needed |
| `--ssh-on-wifi` | Allow SSH over the new access point. Useful when WiFi is the only way to reach the scanner |
| `--no-wifi` | No access point |
| `sudo mandeye-remote poweroff off` | The app may no longer switch the scanner off; `on` allows it again |
| `sudo mandeye-remote rest 10` | The lidar goes to rest after 10 minutes without a recording (5 after the installation); `rest off`: never |
| `sudo mandeye-remote extras` | Lists the optional services of the recorder (cameras, GNSS receiver, display); `extras camera0 off` or `on` switches one. Useful when one fails again and again because its hardware is not there |
| `sudo mandeye-remote usb2 off` | A USB 3 stick is no longer changed to USB 2 when the scanner starts; `on` does it again |
| `sudo mandeye-remote statistics off` | No phone may read statistics, whatever is chosen in the app; `on` allows it again |
| `sudo mandeye-remote logs off` | The same for the logs of the scanner |
| `sudo mandeye-remote telemetry off` | No phone may switch on the telemetry of recordings; `on` allows it again (it stays off until somebody chooses it in the app) |
| `sudo mandeye-remote version`, `back` | Shows the versions; goes back to the one before the last update |
| `sudo mandeye-remote uninstall` | Puts back what was there before, including the controller program. Debian packages stay, and the groups `gpio`, `dialout` and `video` the user was put in where there was no recorder |

## What it changes

- **Controller:** only `/opt/mandeye/control_program` and `/opt/mandeye/liblivox2_lib.so` are replaced, and only when
  version 0.82 is installed. Version and hardware profile are read from the program itself, so it does not matter whether it came
  from a Debian package or was built on the scanner. On Debian 13 `/opt/mandeye/lib/libgpiod.so.2` is added. The originals are kept in `/var/lib/mandeye-remote/original/`. A program that
  somebody puts in later is not touched by `uninstall`.
- **Gateway:** `/opt/mandeye-gateway`, `/etc/mandeye-gateway.toml` and a service that runs as the user of the controller. It is in the
  group `systemd-journal`, to read the scanner's log when the app asks for it. `/var/lib/mandeye-gateway` remembers what was switched off in the app, as
  empty files. Logs and statistics themselves are never stored.
- **Live view and map:** a second service from the same folder, which receives copies of the lidar's network packets. It works only while
  a phone shows the view. The map also goes on while the app follows a recording (setting "Map from the start of the recording"), and after the
  phone has gone for at most two hours, or about 15 minutes if nothing is recorded. At most one and a half of the four processor cores, and only what the recording leaves. What was chosen in the app, HDMapping or RKO-LIO, is kept in `/var/lib/mandeye-gateway`, too. `mandeye-remote live off` switches it off for good.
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

## Making a release

    simulator/build-controller.sh <controller checkout> build deb integration     # arm64, all hardware profiles
    installer/bundle.sh build                                                     # dist/mandeye-remote-<version>-arm64.run and .sha256

`RELEASE` in the package names the version, the app that belongs to it, the build of the recorder and the versions of the original it can replace.

Trials without a scanner, with an amd64 package (`build-controller.sh ... gcc integration main`, `bundle.sh build amd64`):

- `trial.sh`: first installation in containers, Bookworm and Trixie.
- `trial-update.sh`: updates from older packages in containers, a damaged file, a version that does not work.
- `trial-pc.sh`: the program for the PC and a system without recorder at both ends of a network cable, without internet.
- `trial-system.sh`: a whole virtual scanner with simulated WiFi and lidar and the real recorder: replacing and keeping an access point, restart, pulling the
  adapter, a radio that does not start, uninstalling. With older packages: updates, going back, broken versions, power cuts at several moments.

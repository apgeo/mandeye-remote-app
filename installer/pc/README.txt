MANDEYE scanner: installation and update over a network cable, without internet

1. The scanner needs Raspberry Pi OS or Debian, 64 bit, version 12 (Bookworm) or 13 (Trixie), with SSH switched on. In Raspberry Pi Imager
   that is in the settings before writing the card: user name, password, "Enable SSH".
   It does not matter whether the recorder (mandeye_controller) is already on it. Without it, it is installed too.
2. Connect scanner and PC with a network cable, switch the scanner on and wait a minute.
   Is the lidar on the scanner's only network port? Then plug a USB network adapter into the scanner and the cable of the PC into that.
3. Windows: double-click install-on-scanner.cmd       Linux: sh install-on-scanner.sh
   It looks for the scanner, asks for your user name and password there, and for what it has to know: the country (for the radio), and on a
   system without recorder the kind of scanner.
   ssh asks for the password twice and shows nothing while you type it. If the scanner is not found, pull the cable and plug it in again:
   without a network it gives up on its port after about three minutes.
   Before it installs, it shows the name of the computer it has found. Answer y only when that is the scanner.
4. On a system that had no recorder: restart the scanner once.
5. Scan the code at the end with the app. A WiFi adapter can be plugged in later: the network then appears by itself.

Only look, install nothing:  install-on-scanner find --check
With a known address:        install-on-scanner pi@raspberrypi.local
All options:                 README.md in the package, or https://github.com/apgeo/mandeye-remote-app/tree/main/installer

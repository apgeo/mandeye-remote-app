# Security

## Reporting a problem

Please use "Report a vulnerability" on the Security tab of this repository, not a public issue. Do not attach recordings: they can show where a place is.

## What protects the scanner

- The app needs an access code. The installer creates a random one for every scanner and shows it as a QR code, together with the password of the scanner's WiFi.
- The scanner's WiFi uses WPA2 with its own password. From there only address assignment, name lookup and the service for the app can be reached.

## What somebody with the access code can read

Besides the state, the surveys and their files:

- **Logs of the scanner**, only of fixed parts: recorder, phone service, live view, WiFi, time service and kernel. Not of other programs, and not who logged in.
  They show when the scanner was used, names of recordings and folders, connected devices, and the hardware addresses and names of phones that joined the WiFi.
  Access code, WiFi passwords and positions (GNSS) are taken out before they are sent. This looks for known forms, so it can miss something new: read a log before you pass it on.
- **Statistics**: load, memory, programs that use most (their names, not what they were started with), disk, lidar and WiFi.

For the logs the service is a member of the group `systemd-journal`. That lets it read the whole system log, and nothing else; it changes nothing.
`sudo mandeye-remote logs off` and `statistics off` close both for every phone. The switches in the app do the same, but anybody with the access code can turn them on again.

## Known limits

- App and scanner talk over plain HTTP. The WiFi password is the only protection against listening.
- The app sends the access code to whatever device answers at the scanner's address. The scanner does not prove its identity. Somebody who knows the WiFi password, or runs a network with the same name and password, can receive the code and then start and stop recordings.
- Whoever sees the QR code has full access. Do not publish photos or screenshots of it.
- The link for the web version contains the access code and stays in the history of the browser. On a computer that others use, open it in a private window.
- Use the scanner's own WiFi or a network you trust. Do not make the service reachable from the internet.

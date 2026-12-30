# Security

## Reporting a problem

Please use "Report a vulnerability" on the Security tab of this repository, not a public issue. Do not attach recordings: they can show where a place is.

## What protects the scanner

- The app needs an access code. The installer creates a random one for every scanner and shows it as a QR code, together with the password of the scanner's WiFi.
- The scanner's WiFi uses WPA2 with its own password. From there only address assignment, name lookup and the service for the app can be reached.

## Known limits

- App and scanner talk over plain HTTP. The WiFi password is the only protection against listening.
- The app sends the access code to whatever device answers at the scanner's address. The scanner does not prove its identity. Somebody who knows the WiFi password, or runs a network with the same name and password, can receive the code and then start and stop recordings.
- Whoever sees the QR code has full access. Do not publish photos or screenshots of it.
- The link for the web version contains the access code and stays in the history of the browser. On a computer that others use, open it in a private window.
- Use the scanner's own WiFi or a network you trust. Do not make the service reachable from the internet.

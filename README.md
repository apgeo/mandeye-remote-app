# MANDEYE remote

Mobile phone control app for the MANDEYE lidar scanner (`mandeye_controller`): start, stop, still scan, and an alert when a
recording is at risk, and a live view of what the lidar sees, with a growing map as a preview. "Statistics" and "Logs" in the
settings of the app show how the scanner is doing, see below. Tried with a simulated scanner and with one real scanner (Compute Module 5, Livox Mid-360L).

```
Android app ──WiFi──> gateway (on the scanner) ──localhost──> mandeye_controller ──> USB stick
Browser     ──WiFi──────┘ also serves the web version of the app
```

| Folder | Content |
|---|---|
| `api/openapi.yaml` | The interface between app and gateway; everything else follows it |
| `app/` | Android app (React Native, Expo). `modules/scanner-link` is the Kotlin service that owns the connection. Files ending in `.web.ts(x)` replace their namesakes in a browser |
| `gateway/` | Python service on the scanner: health rules, commands, survey names. `live.py` and `track.py`, a separate process, are the live view and the map |
| `odometry/` | The way and map calculated on the phone, see [docs/live-odometry.md](docs/live-odometry.md) |
| `research/` | Comparison of trajectory programs |
| `installer/` | Offline installation on the scanner |
| `simulator/` | The real controller in a container with a simulated Livox lidar and switchable faults |

The controller itself is changed in branches of the fork `apgeo/mandeye_controller`; `integration` combines them.

## Simulated scanner

    docker build -t mandeye-builder -f simulator/Dockerfile.builder simulator        # once
    docker build -t mandeye-scanner:bookworm -f simulator/Dockerfile.scanner simulator
    simulator/build-controller.sh <controller checkout> build gcc integration        # both hardware profiles

    CTL=build/run-gcc-integration-mandeye-direct-cm5 GATEWAY_PORT=8080 simulator/run.sh
    simulator/fault.sh full_disk        # `fault.sh` alone lists all faults
    docker rm -f mandeye-scanner

`mandeye://connect?url=http://10.0.2.2:8080&token=simulated-scanner` connects the app in the Android emulator to it.
Points are random, unless a file is played: an invented cave with a known path, or a recording.

    gateway/fetch-lib.sh 311 x86_64                       # numpy and RKO-LIO for the map
    python simulator/make_replay.py cave cave.replay      # needs numpy, scipy; "recording" instead of "cave" also laspy, lazrs
    CTL=... GATEWAY_PORT=8080 LIVE_PORT=8081 REPLAY=cave.replay simulator/run.sh        # LIVE_PORT must be GATEWAY_PORT + 1
    python simulator/check_map.py http://127.0.0.1:8081 cave.truth.csv 40               # compares the live path with the true one

`simulator/for-phone.sh` does this for a real phone.

## Checks

    gateway/tests/run.sh                        # rules, survey list, interface; versions of both Raspberry Pi OS releases
    python simulator/trial.py build             # every fault against the real controller (needs gateway/tests/requirements.txt)
    gateway/tests/journal-trial.sh              # logs with the real journalctl of both releases, as a user with few rights
    simulator/threads.sh build/run-tsan-integration-mandeye-standard-rpi5     # after: build-controller.sh ... tsan integration
    cd app && npm run typecheck && npm test
    REPLAY=cave.replay python app/trial/web.py build/run-gcc-integration-mandeye-direct-cm5        # the web version in Chromium
    python app/trial/phone.py build/run-gcc-integration-mandeye-direct-cm5 <apk>        # the real app on an emulator, every function and fault
    python app/trial/soak.py build/run-gcc-integration-mandeye-direct-cm5 <apk> 120 <folder>    # two hours, with and without the app
    installer/trial.sh <amd64 bundle> build/run-gcc-main-mandeye-direct-cm5
    installer/trial-update.sh <amd64 .run> build/run-gcc-main-mandeye-direct-cm5 <older amd64 bundles>
    installer/trial-system.sh <amd64 bundle> build/run-gcc-main-mandeye-direct-cm5 [<older amd64 bundles>]      # a whole virtual scanner

## Sounds of warnings

Settings, Warnings, "Sounds and voice" in the Android app. There are six groups of messages, each with a sound of its own and a voice that says what is wrong; one message
can differ from its group. To choose from: silent, eight built-in sounds, an own recording, a sound of the phone.

- What puts a recording at risk uses the alarm volume, so it is heard on silent too, and sounds again until somebody taps it or touches the app, 20 seconds at most.
  With the alarm volume at 0 it uses that of notifications. Everything else sounds once, with the volume of notifications.
- "Do not disturb" with total silence, and notifications that are switched off in Android, stay silent; way and map vibrate even so. During a phone call or a voice note the phone only vibrates.
- `SoundPolicy.kt` decides what sounds when, `SoundSettings.kt` what it sounds like, `Announcer.kt` plays it. Its log: `adb logcat -s Sounds`.
- The messages, their groups and the sentences are in `app/modules/scanner-link/android/src/main/assets/sounds/messages.json`. `app/sounds/make.py` makes the files from them.
  A new alert of the scanner needs an entry there; until then it sounds without words.

## Map, buttons and files

- **More room for the map:** two small buttons in the corner of the map. One hides the other buttons, so that only the tabs and warnings stay; the other fills the screen with the map.
  There, only what is serious is still shown: a recording at risk, a lost link while recording, a lost way. Android's Back key leads out of both.
- **Icons instead of words:** in the settings, off by default. Holding a button tells what it does, and then letting go does nothing. The large ones, such as Start and Stop, work after a long hold, too.
  Questions such as "Really remove?", the kinds of marks and most settings keep their words.
- **Files on the USB stick:** under "Surveys". Folders, texts (the first 64 kB) and pictures, only to look at. During a recording the folders can be seen, but no file is opened. `allowed = false` under `[copies]`
  on the scanner also forbids opening them here.

## Logs and statistics

Settings, Scanner. Nothing is gathered in advance: the scanner reads something only when the app asks, and stores nothing.

- **Statistics:** packets per second and temperature of the lidar, clocks, USB stick, processor, memory, programs, WiFi. New every 2 seconds
  while the screen is open and in front. What cannot be read is shown as "–", never guessed.
- **Logs:** the system log of this and earlier starts by part (recorder, phone service, live view, WiFi, time service, system), and "Lidar events",
  a list in plain words made from them. During a recording only the newest 500 lines are looked at, one question at a time, with the lowest priority.
- "Save everything" makes one text file on the phone for somebody who helps. Look through it before you give it away, see [SECURITY.md](SECURITY.md).
- Optional services of the recorder, such as for a camera, that fail again and again because their hardware is missing are named in the statistics.
  `sudo mandeye-remote extras` on the scanner lists them, `extras camera0 off` switches one off. The app cannot do that.
- Both can be switched off there, for every phone. `sudo mandeye-remote statistics off` and `logs off` on the scanner forbid them, so that the app cannot allow them.

## Check of a recording, telemetry

- **"Check the recording"** in the summary and in the details of a survey: the scanner goes through all files and says whether they are complete, whether
  the lidar sent everything (points and motion data), and whether the clocks ran evenly. Only while nothing is recorded; about a second per hour of recording
  on a PC. What cannot be known is said to be unknown: newer recorders leave out points without an echo, often more than half, so whether any
  were lost in the first file of a recording nobody can say. The limits are in `[check]` of the settings of the service. By hand, also on a PC with a copy of the files:

      cd gateway && python3 -m mandeye_gateway.check /media/usb/continousScanning_0003        # --files: a line for each file, --json
- **Telemetry** (Settings, Scanner; off, the next recording only, or always; off as delivered): one line per second of a recording in
  `notes/<recording>_<id>_telemetry.csv` on the stick, about 0.5 MB per hour. The names of the columns contain the units. Three clocks: `time_utc`,
  `lidar_time_s` (the times in the point and motion files) and `since_start_s`; `file` is the number of the point file being filled. Together they lead from a bend in the map
  to what happened at that moment. The oldest of these files go when they exceed `[telemetry] most_mb`; nothing is written when the stick is almost full.
  `sudo mandeye-remote telemetry off` forbids it for every phone.

## Web version

The same screens in a browser, with the live view and the map drawn by WebGL 2. The gateway serves the page itself, so it works without internet.

    cd app && npm ci && npm run web        # builds gateway/web; bundle.sh takes it along to the scanner

Join the scanner's WiFi and open the link that `sudo mandeye-remote qr` prints: `http://10.55.0.1:8080/#token=...`. The page takes the
access code out of the address bar and remembers it in that browser until "Disconnect". The history of the browser still keeps the link
with the code, so on a computer that others use, open it in a private window.

- **No alerts:** the page is not encrypted, so browsers give it neither notifications nor the camera. A locked phone stays silent. Alerts need the Android app.
- Files with a version for the browser (`link`, `opened`, `measure`, `wholeScreen`, `Connect`, `LiveView`) must be imported **without** extension; otherwise the bundler
  silently takes the Android one. A check watches over this.
- `python app/trial/web.py <controller> [NAME ...]` tries it in real browsers against the simulator, `REPLAY=cave.replay` for the map, `BROWSER=webkit` for the engine of Safari.
- `http://10.55.0.1:8080/#measure` shows how fast a device draws; `python app/trial/measure.py` does it on this PC.

## App

    cd app && npm ci && npx expo prebuild --platform android
    cd android && ./gradlew :scanner-link:testReleaseUnitTest assembleRelease -PreactNativeArchitectures=arm64-v8a    # x86_64 for the emulator

## Licence

MIT, see [LICENSE](LICENSE). Work of others: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Known limits of the protection: [SECURITY.md](SECURITY.md).

This is an unofficial project. It is not made or endorsed by the authors of MANDEYE.

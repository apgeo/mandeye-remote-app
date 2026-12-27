# mandeye-app

Phone control for the MANDEYE lidar scanner (`mandeye_controller`): start, stop, still scan, and an alert when a
recording is at risk, and a live view of what the lidar sees, with a growing map as a preview. Works against a simulated scanner; not yet tried on a real one. See [docs/plan.md](docs/plan.md).

```
Android app ──WiFi──> gateway (on the scanner) ──localhost──> mandeye_controller ──> USB stick
```

| Folder | Content |
|---|---|
| `api/openapi.yaml` | The interface between app and gateway; everything else follows it |
| `app/` | Android app (React Native, Expo). `modules/scanner-link` is the Kotlin service that owns the connection |
| `gateway/` | Python service on the scanner: health rules, commands, survey names. `live.py` and `track.py`, a separate process, are the live view and the map |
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
    simulator/threads.sh build/run-tsan-integration-mandeye-standard-rpi5     # after: build-controller.sh ... tsan integration
    cd app && npm run typecheck && npm test
    python app/trial/phone.py build/run-gcc-integration-mandeye-direct-cm5 <apk>        # the real app on an emulator, every function and fault
    python app/trial/soak.py build/run-gcc-integration-mandeye-direct-cm5 <apk> 120 <folder>    # two hours, with and without the app
    installer/trial.sh <amd64 bundle> build/run-gcc-main-mandeye-direct-cm5

## App

    cd app && npm ci && npx expo prebuild --platform android
    cd android && ./gradlew :scanner-link:testReleaseUnitTest assembleRelease -PreactNativeArchitectures=arm64-v8a    # x86_64 for the emulator

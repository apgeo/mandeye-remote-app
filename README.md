# mandeye-app

Phone control for the MANDEYE lidar scanner (`mandeye_controller`). Early stage: see [docs/plan.md](docs/plan.md).

| Folder | Content |
|---|---|
| `app/` | Android app (React Native, Expo). Talks to the controller's own HTTP interface for now |
| `simulator/` | The real controller in a container, fed by a simulated Livox Mid-360L or Mid-360 |
| `docs/` | Plan |

## Simulated scanner

Build once, from a `mandeye_controller` checkout with all submodules, nested ones included
(`git submodule update --init --recursive`):

    docker build -t mandeye-sim:upstream -f <this repo>/simulator/Dockerfile .

Add `--build-arg HARDWARE_HEADER=mandeye-direct-cm5.h` for the Compute Module 5 profile.

    simulator/run.sh                                             # Mid-360L, 100,000 points/s
    python3 simulator/check_http.py http://127.0.0.1:8003 simulator/data 20

Points are random, so the recordings test the data path, not a trajectory.

## App

    cd app && npm ci && npx expo prebuild --platform android
    cd android && ./gradlew assembleRelease -PreactNativeArchitectures=x86_64   # emulator; arm64-v8a for a phone

The default address `http://10.0.2.2:8003` is the PC as seen from the Android emulator.

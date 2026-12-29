# The way and the map, calculated on the phone

The app can calculate where the scanner is while you walk, and tell you when that goes wrong. It uses step 1 of HDMapping (lidar odometry). The
recording never depends on it: the scanner only sends copies of the lidar's packets. What the phone shows is a **preview**; the calculation at home stays
the result.

```
lidar ──> recording (unchanged) ──> USB stick
  └copy─> live.py, /v1/chunks: thins, numbers, keeps the last 2 minutes
             └──WiFi──> Odometry.kt ──> libmandeyeodometry.so ──> way and map (View tab)
                                              └──> checks ──> banner, sound, vibration, notification, list
```

| Part | Where |
|---|---|
| Calculation, settings, checks, invented cave | `odometry/src` (C++), HDMapping's files unchanged from a fixed commit (`odometry/fetch.sh`, licences in `THIRD_PARTY.md`) |
| PC program and its tests | `odometry/tool`, `odometry/tests` |
| Data from the scanner | `gateway/mandeye_gateway/chunks.py`; its first lines describe the format |
| Phone | `Odometry.kt` (data, calculation, events), `Teller.kt` (sound, vibration, notification), `Follow.kt` (per recording), `TrialService.kt` in `app/modules/scanner-link` |
| Screens | `OdometrySettings.tsx`, `SpeedTrial.tsx`, `OdometryMessages.tsx`; interface for other screens: `odometry.ts`, types in `odometryTypes.ts` |

## When it runs

"Calculated by" in the settings is **Scanner** at first: everything is as before. With **Phone** or **Both** the phone calculates while a recording runs, or
while the View tab shows the map, and for 2 more minutes (`stream.linger_s`). It lives in the process that the connection service keeps alive, so it goes on
with the phone locked. With "Both" the phone also follows the scanner's own map and compares the two ways.

After a WiFi gap the phone asks for the chunks it missed. The scanner keeps 120 s (`[chunks]` in the gateway's `config.toml`), never more than 64 MB. What is
older is reported as a gap. Events and metres from such a time count for the moment and the recording in which they were measured; the lidar's clock tells.
On the phone at most `stream.waiting_most_s` and 32 MB wait for their calculation.

If the calculation fails, it begins again with a new map, up to five times with growing pauses. A single damaged message is left out. When nothing is calculated
during a recording for `checks.stopped.min_s` seconds although the scanner can be reached, the phone says so ("Phone stopped calculating"); a lost link has its own alert. "New map" begins again by hand, the
next recording by itself. Choosing another scanner begins a new map, too.

Only 64 bit phones have the library (arm64-v8a, x86_64). Others, and browsers, show the scanner's map.

## Settings

All values are one JSON with defaults in `odometry/src/settings.cpp`. The app keeps only what differs. "All values as text" in the settings takes and shares it;
unknown names and values outside their limits are refused with a message. After an update of the app only the stored values that no longer fit go back to their
defaults, and the app names them. A new map begins only when the calculation itself changes (`where`, `quality`, `presets`, `automatic`, `calculation`, `shown`, limits of checks), not
for `on`, `show`, `sound`, `vibrate`, `notify`, `checks.stopped`, `stream` and `trial`. The same file works on the PC: `--settings FILE`, or `--set checks.weak.matched_share=0.3`.

- `presets`: `precise`, `balanced`, `fast`: thinning, map grids near and far, repetitions, when a result is good enough. `wide_points`, `wide_near_m`, `wide_far_m`: the same for a
  large room, see below.
- `automatic`: when to step down (behind, load, heat) and up again. A step up that fails doubles the wait for the next one.
- `calculation`: threads, time limit per chunk, size of the map kept (also for making it again when the preset changes), rest at the start, bridging of gaps.
- `checks`: per check `on`, its limits, `min_s` (how long before it is told), `clear_s` (how long it must be good again), `repeat_s`, and `show`, `sound`, `vibrate`, `notify`.
- `trial`: minutes at real pace, seconds per preset without pauses, preset for the long part.

The limits were chosen with an invented cave only. **They need adjusting with real recordings.** By default only "tracking lost", "phone stopped", gaps and clock jumps vibrate and
show a notification. When the problem is over, the notification stays and says so ("Tracking was lost at 14:05, following again"), until it is opened or dismissed.

### Large rooms

Where the walls are 20 m away, thinning leaves nearly all of the lidar's points, and a step takes ten times as long as in a passage. When more than 1.3 times `wide_points`
are left for `calculation.wide_after_s`, the calculation therefore takes at most `wide_points` and larger map cells; with less than 0.7 times for `narrow_after_s` it goes back.
Both belong together: few points in small cells match nothing, and large cells in a passage make the way ten times less exact. Measured on a busy PC, invented chamber
24 m from the middle to the walls:

| | speed before | speed now | way off by, on average |
|---|---|---|---|
| `balanced` | 0.4 × real time | 1.1 × | 1.5 cm (0.8 before) |
| `fast` | not measured | 2.7 × | 5.6 cm |

## Events

Each has `kind`, `phase` (`begin`, `repeat`, `end`), `time` of the phone, `survey` and `elapsed_s` of the recording if one runs, the place `x, y, z` in the map in m, `text`, and `value`,
the worst since it began:

| `kind` | Meaning | `value` |
|---|---|---|
| `lost` | the calculation broke down; a new part begins, joined at the last place | 0 |
| `weak` | few points fit the map | share of points that fit |
| `direction` | smooth passage, nothing holds the way lengthwise | hold in the worst direction, 0 to 1 |
| `turn` | turned too fast | degrees per second |
| `covered` | most points very near, or no echo | share of points |
| `gap` | points or motion data missing | s |
| `stopped` | a recording runs, but nothing is calculated although the link is there: failure, no data. Told by `Odometry.kt`, not by the calculation; without a place (`x`, `y`, `z` are null) | s |
| `clock` | the lidar's clock jumped | s |
| `walls` | walls seen again lie beside the old ones | m |
| `methods` | phone and scanner disagree about the last 15 s ("Both") | m |
| `behind` | the phone cannot keep up | s |

The last 2000 are kept in the app. In JavaScript: `odometry()?.events()`, `.watch(listener)`, and `.recording(survey)` for one recording: `walkedM`, `losses`, `sinceS` (seconds after its start
at which the calculation began to follow; a few seconds are normal, null: it never did), `untilS`, `anew` (new maps begun during it). `odometry()` is null in a browser.

**Double walls:** drift of up to about 80 cm is mostly not reported, because the calculation finds the old walls again and pulls the way back onto them. In the invented cave 120 cm were reported.

## PC program

    cmake -S odometry -B build/odometry -G Ninja && ninja -C build/odometry       # fetches the sources the first time
    build/odometry/odometry-tests
    build/odometry/mandeye-odometry play cave.replay --truth cave.truth.csv --set quality=precise
    build/odometry/mandeye-odometry speed --minutes 1        # what the speed trial in the app does
    build/odometry/mandeye-odometry faults                   # causes each problem and says which check noticed it
    build/odometry/mandeye-odometry settings                 # all values

`play` also takes a saved answer of `/v1/chunks`. It prints speed and errors, never coordinates.

The app's Gradle build compiles the same sources with CMake 3.22.1 and the NDK of React Native; the first time it needs git and the internet.

## Speed trial

Settings, "Speed trial of this phone". It makes an invented cave on the phone, calculates it with each preset without pauses, then at the pace of a recording for 30 minutes, also with the
phone locked. The report has times per chunk, how often it fell behind, heat, battery, memory, whether screen, battery saver and charger were on, and the error against the known way.
Nothing leaves the phone unless you share it. The trial cannot be started during a recording, and a recording that the phone follows ends it.

The cave is a narrow passage with 100,000 points per second, of which thinning to 10 cm leaves 40 %. The "large chamber" has 200,000 per second, and 90 % are left: the hard
case, for 20 seconds. Its time is taken off the 30 minutes. Below 1 times real time there means that the phone falls behind in large chambers and catches up afterwards.

"Balanced" should be at least twice as fast as real time for 30 minutes without the phone getting hot. Then "Phone" is a sensible setting.

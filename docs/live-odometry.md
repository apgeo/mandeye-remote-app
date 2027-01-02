# The way and the map, calculated on the phone or on the scanner

Most of this page is about the phone. What the scanner does: [On the scanner](#on-the-scanner). The app can calculate where the scanner is while you walk, and tell you when that goes wrong. It uses step 1 of HDMapping (lidar odometry). The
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
| Phone | `Odometry.kt` (data, calculation, events), `Teller.kt` (notification; sound and vibration through `Announcer.kt`), `Follow.kt` (per recording), `TrialService.kt` in `app/modules/scanner-link` |
| The same on the scanner | `mandeye-odometry follow` (`odometry/tool`), started by `gateway/mandeye_gateway/live.py`; the choice: `methods.py`, `MapMethod.tsx`, its words in `mapMethod.ts` |
| Screens | `OdometrySettings.tsx`, `SpeedTrial.tsx`, `OdometryMessages.tsx`, `StillHint.tsx`, `LoopPanel.tsx`, `EarlierMap.tsx`; interface for other screens: `odometry.ts`, types in `odometryTypes.ts` |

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

## On the scanner

With "Calculated by: Scanner" one calculation on the scanner serves all phones and browsers (`/v1/map`). Since 0.4.11 there are two methods, chosen under "Method on the scanner":

| | HDMapping (default) | RKO-LIO |
|---|---|---|
| Program | `mandeye-odometry follow`: chunks of `/v1/chunks` in, messages of `/v1/map` out | `track.py`, with about 3,000 points per 0.1 s |
| Settings | `automatic`, as on the phone but with the scanner's temperature (70 °C counts as warm, 78 °C as hot); no straightening | none |
| First place | after 3 s at rest | at once |

The choice is a file `map-rko` in the gateway's state folder, so it holds for every phone and after a restart; an app that knows nothing of it gets the default. The live view looks every 2 seconds and
begins a new map when it changed. If the program is missing or does not run on the scanner's processor, RKO-LIO is used. If it breaks off later, the phone asks again and it starts anew.

Way off after 10 m against HDMapping's own result at home, median / 90 %, and how often the way was lost, on recordings of five places (T1 and T2 are two more public ones; the others: see [Limits](#limits-checked-with-real-recordings)):

| | R2 | R3 | R4 | T1 | T2 |
|---|---|---|---|---|---|
| HDMapping, `balanced` | 2.8 / 18 cm | 2.0 / 4.1 | 2.1 / 4.4 | 2.5 / 5.2 | 1.9 / 3.9 |
| HDMapping, `fast` | 4.1 / 318 cm, lost once | 2.3 / 4.7 | 2.1 / 4.3 | 2.8 / 5.3 | 2.1 / 4.5 |
| RKO-LIO | 7.0 / 175 cm | 3.9 / 9.7 | 5.0 / 9.1 | 6.8 / 12.8 | 5.9 / 11.9 |

The comparison leans towards HDMapping, because its own result is the measure. In the invented cave, where the true way is known, it was 1.2 cm off on average over 30 m, RKO-LIO 4.7 cm.

## Settings

All values are one JSON with defaults in `odometry/src/settings.cpp`. The app keeps only what differs. "All values as text" in the settings takes and shares it;
unknown names and values outside their limits are refused with a message. After an update of the app only the stored values that no longer fit go back to their
defaults, and the app names them. A new map begins only when the calculation itself changes (`where`, `quality`, `presets`, `automatic`, `calculation`, `shown`, limits of checks), not
for `on`, `show`, `sound`, `vibrate`, `notify`, `checks.stopped`, `stream`, `trial`, `maps`, `loops.automatic` and what the app itself uses of `rest`. The same file works on the PC: `--settings FILE`, or `--set checks.weak.matched_share=0.3`.

- `presets`: `precise`, `balanced`, `fast`: thinning, map grids near and far, repetitions, when a result is good enough. `wide_from`, `wide_points`,
  `wide_near_m`, `wide_far_m`: the same for a large room, see below.
- `automatic`: when to step down (behind, load, heat) and up again. A step up that fails doubles the wait for the next one.
- `calculation`: threads, time limit per chunk, size of the map kept (also for making it again when the preset changes), rest at the start, bridging of gaps,
  `level_s` for finding the way up again after a longer one.
- `checks`: per check `on`, its limits, `min_s` (how long before it is told), `clear_s` (how long it must be good again), `repeat_s`, and `show`, `sound`, `vibrate`, `notify`.
- `loops`: finding old places again and straightening, see [Coming back](#coming-back-to-an-old-place). `undo_most` (5): how many times straightening can be undone. `earlier_tilt_deg` (5):
  how far an earlier map may lean against the new one, see [Going on](#going-on-in-an-earlier-map).
- `maps`: maps kept for later, see [Going on](#going-on-in-an-earlier-map).
- `rest`: when the scanner counts as still, see [Standing still](#standing-still).
- Together: `reach_m` at most 200 times `wall_m`, and `(reach_m / wall_m)² · places_most` at most 40 million; `way_least_m` at least 8 times `place_every_m`; `shown.points_most` at most 8 million.
  Anything else is refused, with the reason.
- `trial`: minutes at real pace, seconds per preset without pauses, preset for the long part.

How far the limits can be trusted: [Limits checked with real recordings](#limits-checked-with-real-recordings). By default only "tracking lost", "map tilted", "phone stopped", gaps and
clock jumps vibrate and show a notification. When the problem is over, the notification stays and says so ("Tracking was lost at 14:05, following again"), until it is opened
or dismissed.

### Large rooms

Where the walls are 20 m away, thinning leaves nearly all of the lidar's points, and a step takes ten times as long as in a passage. When a chunk has more than `wide_from` points
after thinning **and** the calculation needs more than `calculation.wide_load` of the time there is (0.9), both for `calculation.wide_after_s`, it takes at most `wide_points` and
larger map cells; with less than 0.75 times `wide_from` for `narrow_after_s` it goes back. Few points and large cells belong together: few points in small cells match nothing, and
large cells in a passage make the way ten times less exact. Points alone do not tell the two apart: with 7,000 to 9,000 of them the wide rooms of R4 (see below) run at 1.9 times
real time, an invented chamber at 0.6 to 1.1.

Invented chamber, 24 m from the middle to the walls, 200,000 points per second, busy PC, including the first second in which the room is noticed:

| | always small cells | now | way off, small cells | now |
|---|---|---|---|---|
| `balanced` | 0.3 x real time | 1.0 x | 0.7 cm | 1.8 cm |
| `fast` | 0.4 x | 2.4 x | 0.6 cm | 8.0 cm |
| `precise` | 0.2 x | 0.4 x | 0.6 cm | 1.2 cm |

`precise` does not keep up there; "automatic" then steps down. In the wide rooms of R4 no preset switches, so the way is the same as without all this. A phone that is several times slower may
switch there. That was tried by leaving out the condition on the time: `balanced` then used large cells for 5 % of R4, and the way was as good (2.2 / 4.3 cm instead of 2.1 / 4.1).

## Standing still

`rest_s` in `numbers` says for how many seconds the scanner has been still, 0: it moves. Still means: within one second (`rest.within_s`) the gyroscope's values spread by less than
`spread_dps`, the acceleration's by less than `shake_g`, and the way goes on by less than `creep_m` and turns by less than `creep_deg`. Only the spread counts, because a gyroscope that shows
12 degrees per second at rest has been seen; the way tells an even, slow movement.

The app says one short line, without sound (`StillHint.tsx`, `rest.hints` turns it off):

| When | Text |
|---|---|
| above the Start button | "Stand still for a moment.", after `rest.enough_s` (3 s) "Good, start." |
| first 10 s of a recording | "Keep still for a moment.", then "Good, walk on." |
| "Tracking lost" or "Map tilted" is open and the scanner is still | "Good, keep still.", and when it is over "Good, walk on." |
| still tilted after `rest.again_s` (12 s) | "The map stays tilted. Begin a new map." |

For the line above the Start button the phone has to calculate already while that screen is open and the app is in front. With "Calculated by: Scanner" none of this appears.

**The way is not held while still.** Measured with four real recordings (R1 to R4 below): in the longest rests, 33 to 103 s, the way went on by 0.2 cm per minute, and in none of 23 rests of
3 s and more by more than 3 cm. Holding it would gain nothing. It could do harm: judged by the motion sensor alone, ten rests of R3 would have hidden real, slow movements of up to 30 cm.

## Coming back to an old place

About every metre of the way becomes a *place*: the walls around it as small pieces with their direction (`loops.wall_m`, up to `loops.reach_m` away), 10 KB each. While walking, a thread
beside the calculation compares what is around now (the last five places) with earlier places that could be near, given `drift_m` + `drift_share` of the way between. It tries all turns
and moves within that range without trusting the way inside it, lays the best ones exactly on each other, and looks at seven signs (`sure_…`, `perhaps_…`):

| Sign | |
|---|---|
| `share` | how much of the walls lies on the other's, both ways |
| `second` | how good the best *other* position is in comparison: near 1, the place could as well be there |
| `through` | lines of sight that would go through a wall of the other visit |
| `off_m`, `tilt_deg` | how exactly the walls fit; whether up stays up |
| `own_off`, `own_share` | the same two compared with how well the newest walls fit those of 3 m before: the lidar's noise and the kind of rock set the limit. This is what tells real places from others that only look alike |
| `hold` | whether the walls hold every direction, as in the check `direction` |

A loop counts only when two parts of the way say the same within `agree_m`, at least one of them surely, and none contradicts. Then the app says "Loop closed, 35 cm off", at most every
`again_m` metres unless the gap grows. Below the map, "Been here before?" asks at once: "Check this place" looks twice as far, "I am at the start again" compares with the first metres of the
way, however far the map has drifted. If it is not sure, it says what helps.

**Straightening.** From `offer_m` (10 cm) on the app offers "Straighten the map". The gap is spread over the way between both visits, by small moves and turns about the vertical
(`error_m`, `error_up_m`, `error_deg` say how much a metre may give), with all loops found so far. The calculation itself goes on as before; only what is shown is moved: way, points, places of
events and, with `moved()`, marks. "Undo straightening" brings back exactly what was there. By itself it happens only with `loops.automatic`. The recording is never touched.

In JavaScript: `state().numbers.loop`, `odometry()?.loop('check' | 'start' | 'straighten' | 'undo')`, and `useMoved(places)` in `LoopPanel.tsx` for marks. After straightening the map comes
again as a whole, beginning with `MPX1`.

**How far it can be trusted.** Tried with the places of four real recordings (R1 to R4 below, 507 m):

| | |
|---|---|
| one look, any turn and any place within 4 m | 9,584 pairs, 6,651 of them from two different recordings: none "surely" and wrong; 1,323 of 1,929 near ones "surely" and right |
| whole process, the way bent by 0 to 6 degrees and 0 to 1 m in 100 m | 122 loops closed, none wrong; the worst 7 cm off |
| way after straightening, same trials | 2.5 to 6 times nearer to the way before it was bent, for example at most 58 cm instead of 3 m |
| a way that is right already | up to 3 cm worse. That is why less than 10 cm is not offered |
| real drift (R3 and R4, `fast`, map kept only 6 m around), against HDMapping's desktop program | R3: mean 25 cm, after straightening 8 cm; R4: 28 and 18 cm |

R1 and R2 cannot be compared with the desktop program over their whole length, because it loses its way there itself. The search takes 1 to 5 % of one processor core of a PC, in a thread with
low priority and with pauses three times as long as each search.

## Going on in an earlier map

When a recording ends and all of its data is calculated, the phone keeps its map: the places described above, as shown at that moment, about 9 KB for each metre and a little less when
compressed (`EarlierMaps.kt`, folder `odometry-maps` of the app). `maps.keep` (10) and `maps.megabytes` (100) limit it, the oldest goes first; 0 keeps none. If Android ends the app during a
recording, there is no map of it. `odometry()?.forgetMap(survey)` deletes one.

The file is written beside the old one, put on the disk and only then renamed, so a full disk or a crash leaves the map before it. It begins with its version; a map of another version, a damaged one
or one too large for the phone's memory is not used. Then the app says before and during the recording that this becomes a new map.

"Go on in an earlier map (on trial)" above the Start button chooses one for the next recording. While walking, the surroundings are compared with the twelve places of it that look most alike (distances,
heights and directions of the walls, however the scanner is turned), with its beginning and with its end, by the same signs as for a loop, and again two parts of the way must say the same; a
second spot that fits nearly as well counts against it. Each map found out by itself what is up, by 0.5 to 0.9 degrees, so the two may lean against each other by up to `loops.earlier_tilt_deg`
(5). All looks must agree on that lean to `perhaps_tilt_deg`, and above `sure_tilt_deg` (1) three must say the same instead of two, two of them surely, because what only looks alike leans in any way. The new
map is turned by the whole lean. Loops within one map keep their narrow limits. Until then the new map grows as always. Then the app says "Recognised", and the new way and map move into the old one, whose walls the view
gets as points of their own kind. For `loops.earlier_confirm_m` (15 m) more every look can count against it; when it does not fit after all, the new map stands alone again, and nothing more is compared with the old one. After
`loops.earlier_give_up_m` (20 m) without success it stays a new map, and the app says so. The recording is the same in every case. A loop with the old map later on is told and straightened like
any other; the old map itself stays as it is.

**How far it can be trusted.** Each recording was cut at every third place, and what follows was begun anew, turned and moved, with what was before as the earlier map:

| | | recognised | wrong | after |
|---|---|---|---|---|
| R2, R3 (narrow) | 66 beginnings, 27 at an old place | 40 | 0 | 5 to 6 m |
| R4 (wide, its walls repeat) | 102 beginnings, 19 at an old place | 8, with a slightly different map of it 17 | 0 | 11 to 12 m |
| R1 (short, few walls) | 9 beginnings, 2 at an old place | 2, another taken back | 0 | 6 m |
| another recording, or the invented ring, as the earlier map | 176 beginnings | 0 | 0 | |
| the invented ring, walked again on eight other days, elsewhere in the passage (`make_replay.py ring --visit`) | 40 beginnings | 40 | 0 | 4 m |
| the same, tilted by 1, 2 and 4 degrees | 120 beginnings | 120 | 0 | 4 to 6 m, 7 m |

What was recognised lay at most 14 cm off, in the ring 4 cm. Without comparing with the lidar's own exactness (`own_off`, `own_share`) 19 of 33 in R4 were wrong; with the wide limit for the lean, but without asking for
more when a map leans, 3 of 11. The limits were chosen with these same recordings, so other caves with walls that repeat may still surprise. Real recordings of one cave from two different days have not been
tried, so in the app this is on trial.

The numbers change a little with each change of the calculation. Where the earlier map itself is bent, it can be refused or put in the wrong place: with a map of R2 that was bent by 4 degrees, 4 to 6 of 34 were more than 1 m off.

For the view: in `MPM1` and `MPM2` the last byte of a point is 1 for the earlier map and 0 otherwise. All of it comes with the `MPX1` that follows the recognition.

## Very long maps

The view gets one point for each cell of `shown.grid_m` (8 cm). When there are more than `shown.points_most` (4,000,000, what the view on Android keeps), every second one is given up, again
and again if needed, by the same rule as on the scanner (`rank` in `shown.cpp`, `gateway/mandeye_gateway/spread.py`): evenly everywhere, so the whole cave stays in view, only less dense. The
messages are those of `gateway/mandeye_gateway/track.py`: `MPS1` tells how many are left, `MPM2` has points more than 320 m from where the map began. What the phone keeps for straightening and
for a view opened later is thinned as well. An earlier map counts towards the limit. The calculation, the places and the recording have nothing to do with it.

Tried with an invented passage of 1.2 km with 6.0 million points: 3.0 million are left, in every 100 m the same number within 1 %, at once, after straightening and after undoing it.

## Events

Each has `kind`, `phase` (`begin`, `repeat`, `end`), `time` of the phone, `survey` and `elapsed_s` of the recording if one runs, the place `x, y, z` in the map in m, `text`, and `value`,
the worst since it began:

| `kind` | Meaning | `value` |
|---|---|---|
| `lost` | the calculation broke down; a new part begins, joined at the last place. Open until something is followed again | 0 |
| `weak` | few points fit the map | share of points that fit |
| `direction` | smooth passage, nothing holds the way lengthwise | hold in the worst direction, 0 to 1 |
| `turn` | turned too fast | degrees per second |
| `covered` | most points very near, or no echo | share of points |
| `gap` | points or motion data missing, also after a pause of any length. If the map begins anew after it, 2 s later, the text says so and `lost` is not told as well | s |
| `stopped` | a recording runs, but nothing is calculated although the link is there: failure, no data. Told by `Odometry.kt`, not by the calculation; without a place (`x`, `y`, `z` are null) | s |
| `clock` | the lidar's clock went back, or more than 10 minutes forward, or the scanner says that it was set | s |
| `walls` | walls seen again lie beside the old ones | m |
| `tilt` | the way's up differs from gravity, averaged over 8 s (`window_s`), by more than `tilt_deg` for 2 s: from about there on the map is wrong | degrees |
| `methods` | phone and scanner disagree about the last 15 s ("Both") | m |
| `behind` | the phone cannot keep up | s |
| `loop` | good news: back at a place that was mapped before, see [Coming back](#coming-back-to-an-old-place). Also what became of the earlier map that was chosen | m between both visits; 0 |

The last 2000 are kept in the app. In JavaScript: `odometry()?.events()`, `.watch(listener)`, and `.recording(survey)` for one recording: `walkedM`, `losses`, `sinceS` (seconds after its start
at which the calculation began to follow; a few seconds are normal, null: it never did), `untilS`, `anew` (new maps begun during it). `odometry()` is null in a browser.

**Double walls:** drift of up to about 50 cm is mostly not reported, because the calculation finds the old walls again and pulls the way back onto them. In the invented cave 80 and 120 cm were reported.

## Limits checked with real recordings

December 2026, on a PC, with four recordings of handheld scanners (R1 to R4, 28 minutes) and two halves of a fifth (R5a, R5b, 15 minutes; two lidars, of which one was used).
R1 to R3 are narrow, half of the points nearer than 1.4 to 2.2 m; R4 has wide rooms; in R5 the scanner turns fast nearly all the time. Limits were chosen with R1 and R3 and
confirmed with R2 and R4; R5 only shows whether something is told when all goes wrong.

Compared with step 1 of HDMapping on the PC (cells of 10 cm near and 30 cm far, 4 cm thinning, 100 repetitions; for R2 and R3 with the error of the gyroscope taken out, for R1 with and
without). **That is another calculation, not the truth.** It fails too: it was only used where its way up agrees with gravity to 4 degrees, and for R1 where two such calculations agree.
What was left: R1 63 %, R2 64 %, R3 and R4 100 % of the time, R5 nothing. For R5 only the way up says something.

"Apart": after every 10 m walked, the start of the piece aligned. "Tilted": the way up against the mean acceleration of 8 s. Times real time: processor time of one core of a busy PC.

| | Preset | apart, median / 90 % | before | tilted, median / 90 % | before | times real time | memory | lost |
|---|---|---|---|---|---|---|---|---|
| R1 | precise | 9 / 29 cm | 25 / 60 | 0.8 / 2.2° | 3.8 / 4.9 | 9.0 | 66 MB | 0 |
| | balanced | 28 / 35 cm | 111 / 240 | 0.9 / 1.7° | 3.5 / 5.6 | 10.8 | 71 MB | 0 |
| | fast | 116 / 342 cm | 130 / 267 | 1.7 / 2.6° | 3.5 / 6.3 | 13.3 | 68 MB | 0 |
| R2 | precise | 1.7 / 4.4 cm | 3.7 / 64 | 0.7 / 1.1° | 3.7 / 6.7 | 2.9 | 159 MB | 0 |
| | balanced | 2.0 / 6.6 cm | 11 / 185 | 0.7 / 1.2° | 14.3 / 16.4 | 4.5 | 119 MB | 0 |
| | fast | 2.6 / 12 cm | 12 / 343 | 1.0 / 13.6° | 12.7 / 14.9 | 5.5 | 147 MB | 2 |
| R3 | precise | 1.1 / 2.3 cm | 5.5 / 32 | 0.5 / 0.9° | 8.6 / 16.4 | 2.9 | 158 MB | 0 |
| | balanced | 1.5 / 3.3 cm | 12 / 112 | 0.5 / 0.8° | 11.6 / 22.0 | 4.2 | 132 MB | 0 |
| | fast | 1.7 / 3.7 cm | 12 / 168 | 0.5 / 0.9° | 9.4 / 18.9 | 5.7 | 126 MB | 0 |
| R4 | precise | 1.7 / 3.5 cm | 2.1 / 5.2 | 0.9 / 1.5° | 0.7 / 1.4 | 1.7 | 154 MB | 0 |
| | balanced | 2.1 / 4.1 cm | 2.4 / 4.9 | 0.7 / 1.4° | 0.8 / 1.4 | 2.5 | 127 MB | 0 |
| | fast | 2.0 / 3.8 cm | 2.4 / 4.8 | 0.7 / 1.4° | 0.8 / 1.4 | 3.5 | 122 MB | 0 |
| R5a, R5b | precise | | | 8.4 / 13, 5.6 / 18° | | 2.7, 2.7 | 199 MB | 6, 12 |
| | balanced | | | 8.3 / 12, 8.4 / 12° | | 3.7, 3.6 | 181 MB | 1, 4 |
| | fast | | | 9.5 / 14, 4.3 / 15° | | 4.6, 4.4 | 176 MB | 5, 23 |

**R1 hangs on trifles**, and so does R2 a little: when the length of the rests used for the gyroscope changes by a tenth of a second, the tilt at 90 % lies between 2 and 5° in R1 balanced, 2 and 14° in R1 fast, and once in
nine times at 4 instead of 1.2° in R2 balanced. A single better or worse number there means nothing.

"Before" for R1 precise and fast is with the first point below already mended.

What was changed, the most effective first:

1. **Gyroscope.** In R2 and R3 it shows 9 and 12 degrees per second while the scanner stands still (the points prove that it does), falling by half a degree per second in a minute.
   The correction at the start took this for turning. Now the spread tells rest, errors up to `gyro_error_most_dps` are taken out, and every later rest of 2 s is used.
   An even turn looks to the gyroscope like a rest. So a later rest counts only if the calculated way stood still, too (`rest.creep_m`, `rest.creep_deg`), and the little it turned is taken off.
   Then it counts however far it is from the value before, which mends a wrong one. In the first seconds there is no way yet: whoever turns evenly there is taken for resting until the first real rest.
2. **Near cells** 0.15, 0.2, 0.2 m for precise, balanced, fast instead of 0.2, 0.3, 0.3. The invented cave agrees: 0.7, 1.2, 1.7 cm off instead of 1.3, 3.2, 3.7. It costs time:
   up to 20 % there, a quarter to a third in the wide rooms of R4. Phones must be measured again with the speed trial.
3. **Beginning at rest.** The map now takes the first 2 s in, although nothing moves. Before, "poor view" or "lost" was told for up to a minute while standing at the start.
   It is now told only after the first `grace_m`.
4. `weak.off_wall_m` 0.03 instead of 0.12, which was never reached. Where the way was right, 99 % of the values were below 0.02 in R2 to R4.
5. Missing points count as a gap also when the motion data goes on. Before, 1 s without points was told as "lost" or not at all.
6. **After a pause** of more than `new_part_after_s` the way up is found again during `level_s`, before the new map begins. Before, the map kept the way up from before the pause and was tilted
   for good: by up to 9 to 15° in R2 to R4 with pauses of 1 to 12 s put in, now by at most 3.3°.

What the warnings are worth, R1 to R4 with all three presets, 84 minutes. "Wrong" means that a piece of 3 m differs by more than 5 %, or a tilt of more than 4 degrees:

| Warning | told where wrong | told where right | not decidable |
|---|---|---|---|
| `weak` | 8 | 0 | 6 |
| `covered` | 3 | 0 | 3 |
| `lost` | 2 | 0 | 0 |
| `walls` | 1 | 0 | 4 |
| `turn` | 0 | 0 | 6 |
| `tilt` | 5 | 0 | 0 |
| `direction`, `gap`, `clock` | 0 | 0 | 0 |

- **A warning can be believed.** None came where the way agreed with the reference. With the cells of before, `walls` was right in 14 cases and wrong in one.
- **Silence proves little.** Of 9 stretches where a piece of 3 m was off by more than 10 %, 4 were told. Errors of 5 to 10 % leave no trace in any value.
- Not separable by any limit tried: `matched_share` above 0.35 and `hold` above 0.045 bring false warnings before they find more. `turn_dps` 90 instead of 120: 3 of 27 false. These stay as they were.
- **`tilt` finds what the others miss.** Where the way was tilted by more than 4 degrees, it was told for 94 to 99 % of the time in R5 and R2 (fast); before there was this check, something was
  told in 45 to 64 %. All 20 such times of 3 s or more were told. Such a tilt lasts for minutes: it ends by itself only when it is small. It says nothing about drift that stays level, as in R1.
  Limits of 2.5 degrees bring false warnings (4 of 11), 3.5 or 4 find nothing better; averages over 5 or 12 s do the same as 8. The judge is the acceleration too, but over other
  times; in R1 the comparison calculation confirms the tilt (2 to 4.5 degrees) as well.

Faults put into R2, R3 and R4 (`play --fault`): gaps of 1 to 12 s, missing points or motion data, and clock jumps are told with the first chunk after them, or 0.3 to 0.4 s after the points stop; covered or
blind after 1.6 s; nine of ten points missing after 1.6 s; turning 200 degrees per second faster after 0.4 s. All were told. Covering is told as `covered` and as `lost`.
In the invented cave a tilt of 6 degrees is told, one of 2 degrees is not.

Not known: other lidars and carriers, vegetation and open country, smooth passages (none was recorded; `direction` was only seen in R5), "Both", and speed and heat on a phone.

To repeat it with recordings of your own, which need not leave the PC and print nothing but numbers:

    python simulator/make_replay.py recording walk.replay FOLDER --files 999          # --lidar 1 for the second lidar; walk.replay may be a pipe
    build/odometry/mandeye-odometry play walk.replay --set quality=balanced --way ours.txt --events events.csv --numbers numbers.csv
    python odometry/tool/compare_ways.py ours.txt reference.txt --shift S --warnings events.csv     # S: time of the first sample in s

`--save FILE` keeps the chunks, a tenth of the size, for playing them again. `--fault gap:60:3,cover:120:5` spoils the recording. The ways are as private as the recordings.

## PC program

    cmake -S odometry -B build/odometry -G Ninja && ninja -C build/odometry       # fetches the sources the first time
    build/odometry/odometry-tests                            # `list` prints the names, NAME... runs only these: faster side by side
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

### The same on the scanner

`odometry/scanner-speed/build.sh` makes `dist/scanner-speed-arm64.tar.gz`, a folder to copy to the scanner: the same trial as a program without installation, to see whether a
Raspberry Pi could calculate the way with step 1 itself. It writes speed, error, temperature and clock speed, and ends itself when a recording begins or at 80 degrees. Its `README.txt` says how.

### Faster than "fast"

`fast` has 6 repetitions since 0.4.11, `good_enough` 1e-3 (before: 15, 1e-4): a third less time, the same way on all recordings. Tried and left out, because the way was lost again and again: one point per
30 cm (16 to 22 times in R1 and R2), at most 600 or 1,000 points per chunk (up to 74 and 20 times). At most 1,500 points was hardly faster than `fast`. So there is no mode for the battery alone.

### Newer HDMapping

Since 26 December 2026 HDMapping calculates the same way in less time. It skips map lookups that cannot change, computes only what the solver uses, keeps sums that stay the same, and
since 1 January 2027 keeps two tables of 8 MB instead of making them anew for every chunk. Invented cave, three runs each, times real time by processor time of one core of the PC:

| | `6d89f4dc`, 26 Dec | `c0139a53`, 31 Dec | | `c0139a53`, 31 Dec | `01199539`, 1 Jan | way off, all |
|---|---|---|---|---|---|---|
| `precise` | 2.1 | 2.8 | | 6.0 | 7.0 | 2.1 cm |
| `balanced` | 3.0 | 4.1 | | 7.8 | 9.8 | 2.9 cm |
| `fast` | 5.3 | 6.1 | | 11.2 | 16.1 | 3.4 cm |
| large chamber | 0.9 | 1.3 | | 2.7 | 2.7 | 1.6 to 1.8 cm |

The left pair was measured while the PC was very busy, the right pair later with less load, both versions at the same time. So compare within a pair only.
All other speeds on this page were measured with the oldest of the three.

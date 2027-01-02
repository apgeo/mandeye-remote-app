# Third-party software

The code in this repository is under the MIT licence (see `LICENSE`), except where a file says otherwise. This page lists the work of others that it contains, downloads or passes on.

## In this repository

| Part | From | Licence |
|---|---|---|
| `simulator/livox_sim.py` | [dlubom/mandeye_controller](https://github.com/dlubom/mandeye_controller), changed | MIT, Copyright (c) 2023 JanuszBedkowski and contributors |
| Spoken sentences, `say/*.ogg` in `app/modules/scanner-link/android/src/main/assets/sounds` | Made with [Piper](https://github.com/rhasspy/piper) and its voice [en_US-ljspeech-high](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/high), trained from nothing but the [LJ Speech](https://keithito.com/LJ-Speech-Dataset/) recordings | The [model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/high/MODEL_CARD) of the voice gives "public domain" as the licence of the recordings. Piper: MIT. The program contains espeak-ng (GPL-3.0), which is used only while the files are made; nothing of the program or the voice file is in the app or in this repository |
| Pictures of the buttons, `app/assets/icons` | [Material Design Icons](https://pictogrammers.com/library/mdi/) by Pictogrammers, and Google's icons in it; turned into white PNG files | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) |
| Skeleton of `app/` | Expo project template | MIT, Copyright (c) 2015-present 650 Industries, Inc. (aka Expo) |

## In the app file (APK)

React, React Native, Expo and their packages, mostly under the MIT licence. `app/package-lock.json` names the licence of every package.

The calculation of the way and the map on the phone (`libmandeyeodometry.so`) contains HDMapping, observation_equations, Eigen (MPL-2.0), oneTBB (Apache-2.0) and others: see [odometry/THIRD_PARTY.md](odometry/THIRD_PARTY.md).

## In the installation bundle for the scanner

| Part | Licence |
|---|---|
| [mandeye_controller](https://github.com/JanuszBedkowski/mandeye_controller), built from the fork [apgeo/mandeye_controller](https://github.com/apgeo/mandeye_controller) | MIT |
| Livox SDK2, with changes by mandeye_controller | MIT, and others for its parts: see its `LICENSE.txt` |
| LASzip | Apache-2.0 |
| [RKO-LIO](https://github.com/PRBonn/rko_lio) | MIT |
| `mandeye-odometry`: the same calculation as on the phone, with HDMapping and others | See [odometry/THIRD_PARTY.md](odometry/THIRD_PARTY.md). The texts are in the folder `odometry-licences` |
| NumPy | BSD-3-Clause, and others for its parts |
| Debian packages, unchanged (hostapd, dnsmasq, nftables, iw, qrencode, Python, aiohttp, ZeroMQ and what they need) | Various, some of them GPL. Texts: `usr/share/doc/<package>/copyright` in each package. Source code: [snapshot.debian.org](https://snapshot.debian.org) |

## MIT licence

It applies to the parts marked MIT above, each with its own copyright line.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

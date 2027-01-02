# Programs of others in the live odometry

`fetch.sh` fetches them, unchanged and each at a fixed commit, into `third_party/`. They are compiled into the app's
`libmandeyeodometry.so` and the scanner's `mandeye-odometry`. The licence texts are in the fetched folders. An app that is given to others has to show them.

| Project | Used for | Licence |
|---|---|---|
| [HDMapping](https://github.com/MapsHD/HDMapping) after 0.110, commit `01199539` | Step 1, the odometry itself | MIT |
| `csv.hpp` (Vincent La), inside HDMapping | compiled along, not used | MIT |
| [observation_equations](https://github.com/JanuszBedkowski/observation_equations) | formulas of the odometry | MIT |
| [Eigen](https://gitlab.com/libeigen/eigen) | matrices | MPL 2.0, some files BSD or Apache 2.0 |
| [oneTBB](https://github.com/oneapi-src/oneTBB) | several threads | Apache 2.0 |
| [Fusion](https://github.com/xioTechnologies/Fusion) | which way is up, from motion data | MIT |
| [VQF](https://github.com/dlaidig/vqf) | compiled along, not used | MIT |
| [unordered_dense](https://github.com/martinus/unordered_dense) | the map in memory | MIT |
| [spdlog](https://github.com/gabime/spdlog) with fmt | HDMapping's log, switched off | MIT |
| [nlohmann/json](https://github.com/nlohmann/json) | settings | MIT |

LASzip is not used: `stubs/laszip` only has the names that HDMapping's sources mention.
MPL 2.0 asks that changed Eigen files are published. None is changed.

#!/bin/sh
# Fetches the few files of HDMapping and its libraries that the odometry is built from, into third_party/ (not in git).
# Git itself checks the content: a commit's name is the checksum of everything in it. Repeated calls cost nothing.
# usage: fetch.sh [folder]
set -e
to=${1:-$(dirname "$0")/third_party}
mkdir -p "$to"
to=$(cd "$to" && pwd)
# Gradle may prepare several processor types at once.
tries=0
while ! mkdir "$to/lock" 2>/dev/null; do
  tries=$((tries + 1))
  [ $tries -lt 600 ] || { echo "$to/lock is still there. Remove it if no other build is running."; exit 1; }
  sleep 1
done
trap 'rmdir "$to/lock"' EXIT
trap 'exit 1' INT TERM

one() { # folder, address, commit, paths...
  name=$1 url=$2 commit=$3
  shift 3
  want="$commit $*"
  [ "$(cat "$to/$name.done" 2>/dev/null)" = "$want" ] && return
  echo "fetching $name"
  rm -rf "${to:?}/$name" "$to/$name.done"
  git init -q "$to/$name"
  cd "$to/$name"
  git remote add origin "$url"
  git config remote.origin.promisor true
  git config remote.origin.partialclonefilter blob:none
  git sparse-checkout set --no-cone "$@"
  git fetch -q --depth 1 --filter=blob:none origin "$commit"
  git -c advice.detachedHead=false checkout -q "$commit"
  [ "$(git rev-parse HEAD)" = "$commit" ]
  rm -rf .git # only the files are needed, and a build must not take them for a part of this repository
  echo "$want" > "$to/$name.done"
}

# HDMapping after 0.110, upstream main of 2027-01-01. The other commits are the ones it names as its submodules.
one hdmapping https://github.com/MapsHD/HDMapping.git 01199539a16e36de85beef1b14f0537e320458a5 \
  /LICENSE /apps/lidar_odometry_step_1/*.h /apps/lidar_odometry_step_1/*.hpp /apps/lidar_odometry_step_1/lidar_odometry_utils.cpp \
  /apps/lidar_odometry_step_1/lidar_odometry_utils_optimizers.cpp /apps/lidar_odometry_step_1/pose_chain_solver.cpp /apps/lidar_odometry_step_1/points_global_spill.cpp \
  /apps/lidar_odometry_step_1/sum_lidar_hessian.cpp /core/src/lidar_hessian.cpp \
  /core/include/ /core/src/hash_utils.cpp /core/src/imu_preintegration.cpp /shared/include/ /3rdparty/csv.hpp
one eigen https://github.com/sailfishos-mirror/eigen.git 8401a241cbadab4e6f73773604a6df984695c28c /Eigen/ /unsupported/Eigen/ '/COPYING.*' /LICENSE
one oneTBB https://github.com/oneapi-src/oneTBB.git 3df32aa46d277f1e97d729abe5c3489bc1576d6f \
  /LICENSE.txt /CMakeLists.txt /cmake/ /include/ /src/ /integration/ /third-party-programs.txt
one Fusion https://github.com/xioTechnologies/Fusion.git 53c67a79e0d08b82ffa975af28631dbb2a68529c /LICENSE.md /Fusion/
one vqf https://github.com/dlaidig/vqf.git b66ff218128ab0993b4ac19b538a4a57863c3382 /LICENSES/ /vqf/cpp/
one unordered_dense https://github.com/martinus/unordered_dense.git 3234af2c03549bc85656bfd3a86993bf1cd8aef1 /LICENSE /include/
one spdlog https://github.com/gabime/spdlog.git 79524ddd08a4ec981b7fea76afd08ee05f83755d /LICENSE /include/
one json https://github.com/nlohmann/json.git 55f93686c01528224f448c19128836e7df245f72 /LICENSE.MIT /include/
one observation_equations https://github.com/JanuszBedkowski/observation_equations.git 7627530b1b85ddcb1751f2e23341c9c7d3a78409 \
  /LICENSE /codes/common/include/ /codes/python-scripts/constraints/*.h /codes/python-scripts/point-to-feature-metrics/*.h \
  /codes/python-scripts/point-to-point-metrics/*.h

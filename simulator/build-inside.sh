#!/bin/sh
# Runs in the mandeye-builder container, see build-controller.sh. One line per build: PASS or FAIL.
export CCACHE_DIR=/b/ccache CCACHE_BASEDIR=/b CCACHE_NOHASHDIR=1
git config --global --add safe.directory '*'
failed=0
for branch in "$@"; do
  name=$(echo "$branch" | tr / -)
  tree=/b/src-$KIND-$name
  rm -rf "$tree"; mkdir -p "$tree"
  git -C "$SRC" archive "$branch" | tar x -C "$tree"
  for m in 3rd/LASzip 3rd/hesai_sdk 3rd/incbin 3rd/minmea 3rd/tracy extras/oled_status/u8g8-arm; do
    rm -rf "${tree:?}/$m"; cp -a "$SUB/$m" "$tree/$m"; find "$tree/$m" -name .git -delete
  done
  hash=$(git -C "$SRC" rev-parse --short "$branch")
  # the exported tree has no git data, so the hash is written in place of the git call
  sed -i "s/COMMAND git rev-parse --short HEAD/COMMAND echo $hash/" "$tree/CMakeLists.txt"
  case $KIND in tsan) profiles=mandeye-standard-rpi5.h;; deb) profiles=$(cd "$tree/code/hardware_config" && ls mandeye-*.h);; *) profiles="mandeye-standard-rpi5.h mandeye-direct-cm5.h";; esac
  for header in $profiles; do
    build=/b/build-$KIND-$name-${header%.h}; log=/out/$KIND-$name-${header%.h}.log
    rm -rf "$build"
    opts="-DMANDEYE_HARDWARE_HEADER=$header -DMANDEYE_USE_LIBCAMERA=OFF -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_C_COMPILER_LAUNCHER=ccache"
    target=all
    case $KIND in
      gcc) opts="$opts -DCMAKE_BUILD_TYPE=Release -DMANDEYE_STRICT_BUILD=ON";;
      clang) opts="$opts -DCMAKE_BUILD_TYPE=Release -DMANDEYE_STRICT_BUILD=ON -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++";;
      tsan) target=control_program
        opts="$opts -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_CXX_FLAGS=-fsanitize=thread -DCMAKE_C_FLAGS=-fsanitize=thread -DCMAKE_EXE_LINKER_FLAGS=-fsanitize=thread -DCMAKE_SHARED_LINKER_FLAGS=-fsanitize=thread";;
      deb) opts="$opts -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE=/sim/arm64.cmake";;
    esac
    if cmake -G Ninja -S "$tree" -B "$build" $opts >"$log" 2>&1 && cmake --build "$build" --target $target -j "${JOBS:-10}" >>"$log" 2>&1 \
       && { [ $KIND != deb ] || (cd "$build" && cpack >>"$log" 2>&1 && cp ./*.deb /out/); }; then
      echo "PASS $KIND $branch ($hash) $header"
      # programs to run in the simulator, with their own libraries
      case $KIND in tsan|gcc) run=/out/run-$KIND-$name-${header%.h}; rm -rf "$run"; mkdir -p "$run"
        echo "$hash" > "$run/HASH"; cp "$build/control_program" "$run/"; find "$build" -name '*.so*' -not -path "*/CMakeFiles/*" -exec cp -a {} "$run/" \;;; esac
    else
      echo "FAIL $KIND $branch ($hash) $header"; grep -nE "error|Error" "$log" | head -15; failed=1
    fi
  done
done
chown -R "$OWNER" /out
exit $failed

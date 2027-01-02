# Step 1 of HDMapping (lidar odometry), fed chunk by chunk: a library, a PC program and, on Android, the JNI part.
cmake_minimum_required(VERSION 3.22)
project(mandeye_odometry C CXX)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_CXX_FLAGS_RELEASE "-O3 -DNDEBUG") # as HDMapping's own build; -O2, the default for Android, is a little slower
set(CMAKE_C_FLAGS_RELEASE "-O3 -DNDEBUG")
set(CMAKE_CXX_FLAGS_RELWITHDEBINFO "-O3 -g -DNDEBUG") # what Gradle calls a release
set(CMAKE_C_FLAGS_RELWITHDEBINFO "-O3 -g -DNDEBUG")

set(PARTY ${CMAKE_CURRENT_SOURCE_DIR}/third_party CACHE PATH "Where fetch.sh puts the sources")
execute_process(COMMAND sh ${CMAKE_CURRENT_SOURCE_DIR}/fetch.sh ${PARTY} RESULT_VARIABLE failed)
if(failed)
  message(FATAL_ERROR "odometry/fetch.sh failed. It needs git and, the first time, the internet.")
endif()

find_package(Threads REQUIRED)
set(TBB_TEST OFF CACHE BOOL "")
set(TBB_STRICT OFF CACHE BOOL "")
set(TBB_INSTALL OFF CACHE BOOL "")
set(TBBMALLOC_BUILD OFF CACHE BOOL "")
set(TBB_DISABLE_HWLOC_AUTOMATIC_SEARCH ON CACHE BOOL "")
set(BUILD_SHARED_LIBS OFF)
add_subdirectory(${PARTY}/oneTBB oneTBB EXCLUDE_FROM_ALL)

set(STEP1 ${PARTY}/hdmapping/apps/lidar_odometry_step_1)
add_library(hdmapping_core STATIC
  ${STEP1}/lidar_odometry_utils.cpp ${STEP1}/lidar_odometry_utils_optimizers.cpp ${STEP1}/pose_chain_solver.cpp ${STEP1}/points_global_spill.cpp ${STEP1}/sum_lidar_hessian.cpp
  ${PARTY}/hdmapping/core/src/hash_utils.cpp ${PARTY}/hdmapping/core/src/imu_preintegration.cpp ${PARTY}/hdmapping/core/src/lidar_hessian.cpp
  ${PARTY}/Fusion/Fusion/FusionAhrs.c ${PARTY}/Fusion/Fusion/FusionCompass.c ${PARTY}/vqf/vqf/cpp/vqf.cpp stubs/unused.cpp)
target_include_directories(hdmapping_core SYSTEM PUBLIC
  stubs ${STEP1} ${PARTY}/hdmapping/core/include ${PARTY}/hdmapping/shared/include ${PARTY}/hdmapping/3rdparty ${PARTY}/eigen
  ${PARTY}/json/include ${PARTY}/spdlog/include ${PARTY}/unordered_dense/include ${PARTY}/observation_equations/codes
  ${PARTY}/Fusion/Fusion ${PARTY}/vqf/vqf/cpp)
target_compile_definitions(hdmapping_core PUBLIC WITH_GUI=0 UTL_PROFILER_DISABLE)
target_compile_options(hdmapping_core PRIVATE -w) # not our code
target_link_libraries(hdmapping_core PUBLIC TBB::tbb Threads::Threads)

add_library(mandeye_odometry STATIC
  src/automatic.cpp src/cave.cpp src/checks.cpp src/chunk.cpp src/chunker.cpp src/live.cpp src/loops.cpp src/odometry.cpp src/places.cpp src/rest.cpp src/settings.cpp src/shown.cpp src/straight.cpp src/trial.cpp)
target_include_directories(mandeye_odometry PUBLIC src)
target_compile_options(mandeye_odometry PRIVATE -Wall -Wextra -Wno-missing-field-initializers)
target_link_libraries(mandeye_odometry PUBLIC hdmapping_core)

if(ANDROID)
  add_library(mandeyeodometry SHARED jni/jni.cpp)
  target_compile_options(mandeyeodometry PRIVATE -Wall -Wextra -Wno-missing-field-initializers)
  target_link_libraries(mandeyeodometry PRIVATE mandeye_odometry log)
  target_link_options(mandeyeodometry PRIVATE -Wl,--gc-sections -Wl,--exclude-libs,ALL -Wl,-z,max-page-size=16384)
else()
  add_executable(mandeye-odometry tool/main.cpp tool/pairs.cpp)
  target_link_libraries(mandeye-odometry PRIVATE mandeye_odometry)
  add_executable(odometry-tests tests/tests.cpp)
  target_link_libraries(odometry-tests PRIVATE mandeye_odometry)
endif()

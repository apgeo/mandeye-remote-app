# Compilers and libraries for mandeye_controller on Debian Bookworm: strict GCC/Clang builds, thread checks, arm64 packages.
FROM debian:bookworm
RUN dpkg --add-architecture arm64 && apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    build-essential cmake ninja-build ccache git pkg-config ca-certificates file clang clang-tidy crossbuild-essential-arm64 \
    libserial-dev libgpiod-dev libzmq3-dev libboost-dev libpistache-dev rapidjson-dev nlohmann-json3-dev cppzmq-dev pps-tools \
    curl python3 iproute2 procps \
 && rm -rf /var/lib/apt/lists/*

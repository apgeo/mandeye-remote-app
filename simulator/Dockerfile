# Unmodified mandeye_controller (Raspberry Pi 5 profile) built for this PC, same recipe as upstream CI.
# Build context: a mandeye_controller checkout with its submodules.
FROM debian:bookworm AS build
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    build-essential cmake git pkg-config ca-certificates \
    libserial-dev libgpiod-dev libzmq3-dev libboost-all-dev \
    libpistache-dev rapidjson-dev nlohmann-json3-dev cppzmq-dev pps-tools
ARG HARDWARE_HEADER=mandeye-standard-rpi5.h
COPY . /src
WORKDIR /src
RUN cmake -B /build -DCMAKE_BUILD_TYPE=RelWithDebInfo \
      -DMANDEYE_HARDWARE_HEADER=$HARDWARE_HEADER -DMANDEYE_USE_LIBCAMERA=OFF \
      -DCMAKE_LIBRARY_OUTPUT_DIRECTORY=/build/lib \
 && cmake --build /build --target control_program --parallel 6

FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    libserial1 libgpiod2 libzmq5 libpistache0 curl python3 iproute2 procps && rm -rf /var/lib/apt/lists/*
COPY --from=build /build /build
ENV LD_LIBRARY_PATH=/build/lib:/build/3rd/LASzip/lib MANDEYE_GPIO_SIM=1 MANDEYE_DISABLE_BUZZER=1 MANDEYE_REPO=/data
RUN mkdir -p /data && ldd /build/control_program | tee /build/ldd.txt && ! grep -q 'not found' /build/ldd.txt
CMD ["/build/control_program"]

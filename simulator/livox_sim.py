# Simulated Livox lidar, adapted from https://github.com/dlubom/mandeye_controller
# (branch codex/controller-soak-ci, commit 4837189, tests/livox_sim.py), MIT License,
# Copyright (c) 2023 JanuszBedkowski and contributors.
# Changes here: --device-type, so it can announce itself as a Mid-360 (9) or Mid-360L (41); --index for a second
# lidar; faults read from a file while running (see read_fault); --replay plays a file from make_replay.py; the idle mode, from
# which the motor needs WAKE_S; the lidar's temperature and its own fault codes, read from CODES_FILE (see read_codes).
"""Send valid MID-360 control, point and IMU packets on CI loopback.

Packet formats: https://livox-wiki-en.readthedocs.io/en/latest/tutorials/new_product/mid360/livox_eth_protocol_mid360.html
"""

import argparse
import os
import binascii
import mmap
import random
import select
import signal
import socket
import struct
import time


HOST = "127.0.0.1"
LIDAR = "127.0.0.2"
SERIAL = b"SIM0001"
FAULT_FILE = "/tmp/fault-lidar"
CODES_FILE = "/tmp/fault-codes"
DISCOVERY_PORT = 56000
COMMAND_PORT = 56100
POINT_PORT = 56300
IMU_PORT = 56400
DISCOVER = 0x0000
CONFIGURE = 0x0100
QUERY_INFO = 0x0101
WORK_MODE = 0x001A
NORMAL = b"\x01"
IDLE = b"\x02"
WAKE_S = 8.0  # as measured with a Mid-360L
COMMAND_HEADER = struct.Struct("<BBHIHBB6xHI")
DATA_HEADER = struct.Struct("<BHHHHBBB12xI")
IMU = struct.pack("<6f", 0.01, 0.02, 0.03, 0.1, 0.2, 0.3)


def read_fault():
    """silent: no packets at all; no_points; no_imu; garbage: wrong checksum-free payload; no_wake: ignores the command that wakes it;
    empty or missing: none."""
    try:
        with open(FAULT_FILE) as f:
            return f.read().strip()
    except OSError:
        return ""


queries = 0


def read_codes():
    """One per line: the code as the lidar sends it (hexadecimal), and optionally in which share of the answers it is (0.5: every second one)"""
    global queries
    queries += 1
    try:
        with open(CODES_FILE) as f:
            lines = [line.split() for line in f if line.strip()]
    except OSError:
        return bytes(32)
    codes = [int(code, 16) for code, *share in lines if int(queries * float((share or [1])[0])) > int((queries - 1) * float((share or [1])[0]))]
    return struct.pack("<8I", *(codes + [0] * 8)[:8])


def command_packet(sequence, command, payload):
    preamble = COMMAND_HEADER.pack(
        0xAA, 0, COMMAND_HEADER.size + len(payload), sequence, command, 1, 1, 0, 0
    )[:-6]
    return preamble + struct.pack(
        "<HI", binascii.crc_hqx(preamble, 0xFFFF), binascii.crc32(payload)
    ) + payload


def data_packet(kind, count, interval, packet, frame, timestamp, payload):
    data = struct.pack("<Q", timestamp) + payload
    return DATA_HEADER.pack(
        0, DATA_HEADER.size + len(data), interval, count, packet, frame, kind, 1,
        binascii.crc32(data),
    ) + data


def bound_socket(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((LIDAR, port))
    return sock


def serve_command(sock, mode):
    packet, source = sock.recvfrom(1024)
    if source != (HOST, COMMAND_PORT + 1):
        return mode
    sof, version, length, seq, command, kind, sender, checksum, crc = (
        COMMAND_HEADER.unpack_from(packet)
    )
    payload = packet[COMMAND_HEADER.size:]
    if (
        (sof, version, kind, sender) != (0xAA, 0, 0, 0)
        or length != len(packet)
        or checksum != binascii.crc_hqx(packet[:18], 0xFFFF)
        or crc != binascii.crc32(payload)
    ):
        raise ValueError("Invalid Livox command")

    count = struct.unpack_from("<H", payload)[0]
    if command == QUERY_INFO:
        keys = struct.unpack(f"<{count}H", payload[4:])
        values = {
            0x0006: struct.pack("<4sHH", socket.inet_aton(HOST), POINT_PORT + 1, POINT_PORT),
            0x0007: struct.pack("<4sHH", socket.inet_aton(HOST), IMU_PORT + 1, IMU_PORT),
            WORK_MODE: mode,
            0x8007: struct.pack("<i", 4150),  # Core temperature.
            0x800C: b"\x01",  # PTP synchronization.
            0x8010: b"\x01",  # Application firmware.
            0x8011: read_codes(),
        }
        returned = [(key, values[key]) for key in keys if key in values]
        reply = struct.pack("<BH", 0, len(returned)) + b"".join(
            struct.pack("<HH", key, len(value)) + value for key, value in returned
        )
    elif command == CONFIGURE:
        offset = 4
        for _ in range(count):
            key, size = struct.unpack_from("<HH", payload, offset)
            offset += 4
            if key == WORK_MODE and not (mode == IDLE and read_fault() == "no_wake"):
                mode = payload[offset:offset + size]
            offset += size
        if offset != len(payload):
            raise ValueError("Invalid Livox configuration")
        reply = b"\x00\x00\x00"
    else:
        raise ValueError(f"Unexpected Livox command {command:#06x}")
    sock.sendto(command_packet(seq, command, reply), source)
    return mode


def replay(path):
    """Endless records (seconds since the start, kind, payload) of a file from make_replay.py, again and again."""
    head = struct.Struct("<QBH")
    with open(path, "rb") as f:
        data = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    begin = 0.0
    while True:
        at = when = 0
        while at < len(data):
            when, kind, size = head.unpack_from(data, at)
            at += head.size
            yield begin + when / 1e9, kind, data[at:at + size]
            at += size
        begin += when / 1e9 + 0.005


def simulate(points_per_second, device_type, replay_file=None):
    # 96 Cartesian points fit in one UDP datagram without fragmentation.
    points = 96
    period = points / points_per_second
    interval = (points - 1) * 10_000_000 // points_per_second
    packets_per_frame = max(1, points_per_second // (10 * points))
    rng = random.Random(360)
    clouds = [
        b"".join(
            struct.pack("<iiiBB", rng.randint(1000, 1999), rng.randint(-3000, -2001),
                        rng.randint(4000, 4999), 37, 0)
            for _ in range(points)
        )
        for _ in range(64)
    ]
    discovery = command_packet(
        0, DISCOVER, struct.pack("<BB16s4sH", 0, device_type, SERIAL, socket.inet_aton(LIDAR), COMMAND_PORT)
    )
    running = True

    def stop(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    with (
        bound_socket(DISCOVERY_PORT) as announce,
        bound_socket(COMMAND_PORT) as control,
        bound_socket(POINT_PORT) as lidar,
        bound_socket(IMU_PORT) as imu,
    ):
        next_discovery = next_point = next_imu = time.monotonic()
        mode = b"\x03"
        started = time.time_ns()
        point_index = imu_index = 0
        records = replay(replay_file) if replay_file else None
        record = next(records) if records else None
        origin = 0.0
        fault, next_fault = "", 0.0
        while running:
            now = time.monotonic()
            if now >= next_fault:
                fault, next_fault = read_fault(), now + 0.5
            deadline = min(next_point, next_imu) if mode == NORMAL else next_discovery
            if records and mode == NORMAL:
                deadline = origin + record[0]
            deadline = min(deadline, next_discovery)
            if select.select([control], [], [], max(0, deadline - now))[0]:
                previous = mode
                mode = serve_command(control, mode)
                if mode == NORMAL and previous != NORMAL:
                    pause = WAKE_S if previous == IDLE else 0.05
                    next_point = next_imu = time.monotonic() + pause
                    played = record[0] if records else 0.0
                    origin = next_point - played
                    started = time.time_ns() + round((pause - played) * 1e9)
                    print(f"{SERIAL.decode()} streaming at {points_per_second} points/s in {pause} s", flush=True)
                elif mode == IDLE and previous != IDLE:
                    print(f"{SERIAL.decode()} rests", flush=True)

            now = time.monotonic()
            if now >= next_discovery and fault != "silent":
                # The SDK accepts this unicast discovery reply on its discovery socket. Like a real lidar, go on
                # answering while streaming, so that a restarted controller finds the lidar.
                announce.sendto(discovery, (HOST, DISCOVERY_PORT))
                next_discovery = now + 0.5
            if mode != NORMAL:
                continue
            if records:
                while now >= origin + record[0]:
                    _, kind, payload = record
                    stamp = started + round(record[0] * 1e9)
                    frame, packet = divmod(point_index, packets_per_frame)
                    if kind and fault not in ("silent", "no_points"):
                        lidar.sendto(data_packet(1, len(payload) // 14, interval, packet, frame % 256, stamp, payload), (HOST, POINT_PORT + 1))
                    if not kind and fault not in ("silent", "no_imu"):
                        imu.sendto(data_packet(0, 1, 0, imu_index % 65536, 0, stamp, payload), (HOST, IMU_PORT + 1))
                    point_index, imu_index = point_index + kind, imu_index + 1 - kind
                    record = next(records)
                continue
            if now >= next_point:
                frame, packet = divmod(point_index, packets_per_frame)
                data = data_packet(1, points, interval, packet, frame % 256,
                                   time.time_ns(), clouds[point_index % len(clouds)])
                if fault == "garbage":
                    data = data[:DATA_HEADER.size] + os.urandom(len(data) - DATA_HEADER.size)
                if fault not in ("silent", "no_points"):
                    lidar.sendto(data, (HOST, POINT_PORT + 1))
                point_index += 1
                next_point = max(next_point + period, now - 1)  # late on a busy machine: a real one sends them all
            if now >= next_imu:
                if fault not in ("silent", "no_imu"):
                    imu.sendto(data_packet(0, 1, 0, imu_index % 65536, 0, time.time_ns(), IMU),
                               (HOST, IMU_PORT + 1))
                imu_index += 1
                next_imu = max(next_imu + 0.005, now - 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--points-per-second", type=int, required=True)
    parser.add_argument("--device-type", type=int, choices=(9, 41), default=41,
                        help="9 = Mid-360, 41 = Mid-360L")
    parser.add_argument("--index", type=int, default=0, help="0 for the first lidar, 1 for the second")
    parser.add_argument("--replay", help="file from make_replay.py, played again and again")
    args = parser.parse_args()
    LIDAR = f"127.0.0.{2 + args.index}"
    SERIAL = b"SIM%04d" % (args.index + 1)
    if args.index:
        FAULT_FILE += str(args.index + 1)
        CODES_FILE += str(args.index + 1)
    if not 1 <= args.points_per_second <= 200_000:
        parser.error("--points-per-second must be between 1 and 200000")
    simulate(args.points_per_second, args.device_type, args.replay)

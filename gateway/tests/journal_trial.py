"""Runs in the containers of journal-trial.sh. `make` writes the invented journal, the others read it with the real journalctl."""
import asyncio
import pathlib
import sys
import time

from mandeye_gateway.config import Logs
from mandeye_gateway.journal import PARTS, Journal, Refused

FIRST = 1_767_000_000
DAY = 86400
LINES = 50_000  # about as many as in eight hours of recording
RECORDER = "mandeye_controller.service"


def make():
    out, number = sys.stdout.buffer, 0
    this = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip().replace("-", "")  # journalctl takes that as start 0

    def say(boot, at, text, unit=None, who="control_program", priority=6, **more):
        nonlocal number
        number += 1
        fields = {"MESSAGE": text, "PRIORITY": priority, "SYSLOG_IDENTIFIER": who, "_BOOT_ID": this if boot == 2 else f"{boot + 1:032x}", "_MACHINE_ID": "0123456789abcdef" * 2,
                  "_PID": 100, **({"_SYSTEMD_UNIT": unit, "_TRANSPORT": "stdout"} if unit else {"_TRANSPORT": "kernel"}), **more}
        out.write(f"__REALTIME_TIMESTAMP={int((FIRST + boot * DAY + at) * 1e6)}\n__MONOTONIC_TIMESTAMP={int(at * 1e6) + 1}\n".encode())
        for key, value in fields.items():
            value = value if isinstance(value, bytes) else str(value).encode()
            out.write(f"{key}\n".encode() + len(value).to_bytes(8, "little") + value + b"\n" if any(b < 32 for b in value) else f"{key}=".encode() + value + b"\n")
        out.write(b"\n")

    for boot in range(3):
        say(boot, 1, "macb 1f00100000.ethernet eth0: Link is Up - 100Mbps/Full - flow control off", who="kernel")
        say(boot, 2, "Undervoltage detected!", who="kernel", priority=2)
        say(boot, 3, "Started Mandeye.", "init.scope", "systemd", _PID=1, UNIT=RECORDER)
        say(boot, 4, "program: /opt/mandeye/control_program 0.82-3 mandeye-direct-cm5.h", RECORDER)
        say(boot, 5, "Invalid line: $GNGGA,1,4807.038,N,01131.000,E,1", RECORDER)
        say(boot, 6, "Invalid line: $GNG\x1b\x02A,1,4807.038,N,01131.000,E,1", RECORDER)
        say(boot, 7, "Höhle, x" + "y" * 5000, RECORDER)
        say(boot, 8, "somebody typed 4807.038 as his password", "ssh.service", "sshd")
        say(boot, 9, "/dev/ptp0 sys offset       -12 s2 freq  +47012 delay   1103", "mandeye_phc2sys-gm-eth0.service", "phc2sys")
        say(boot, 10, "WARNING alert lidar_lost: The lidar sends no data.", "mandeye-gateway.service", "python3")
    for i in range(LINES):
        say(2, 11 + i / 2, f"Savig lidar buffer of size 500000 to /media/usb/continousScanning_0001/lidar{i:05d}.laz", RECORDER)
    say(2, 11 + LINES, "Lidar data is not flowing, even after wait, going into failed mode", RECORDER)
    say(2, 12 + LINES, "mandeye_controller.service: Main process exited, code=dumped, status=6/ABRT", "init.scope", "systemd", _PID=1, UNIT=RECORDER)


async def refused(journal, **question):
    try:
        return await (journal.part(**question) if question else journal.starts())
    except Refused as e:
        return e.code


async def main(what):
    journal = Journal(Logs(), ["47MDL"])
    if what == "refused":
        for question in ({}, {"name": "recorder", "start": 0, "warnings": False}):
            assert (code := await refused(journal, **question)) == "no_access", code
        return
    starts = await journal.starts()
    assert [s["start"] for s in starts] == [0, -1, -2] and starts[0]["last_at"] > starts[0]["first_at"] > starts[1]["last_at"], starts
    old = await journal.part("recorder", -1, False)
    lines = [x.split(" ", 2)[2] for x in old["text"].splitlines()]
    assert lines == ["systemd: Started Mandeye.", "control_program: program: /opt/mandeye/control_program 0.82-3 mandeye-direct-cm5.h", "control_program: Invalid line: (removed)",
                     "control_program: Invalid line: (removed)", "control_program: (a very long entry)"], lines
    assert not old["cut"] and "4807" not in old["text"]
    for name in PARTS:
        part = await journal.part(name, -2, False)
        assert (part["lines"] > 0) == (name in ("recorder", "phone", "time", "kernel")) and "somebody" not in part["text"], (name, part)
    assert (await journal.part("kernel", -1, True))["lines"] == 1
    assert await refused(journal, name="recorder", start=-7, warnings=False) == "no_start"
    begin = time.monotonic()
    long = await journal.part("recorder", 0, False)
    first = time.monotonic() - begin
    assert long["cut"] and "ABRT" in long["text"].splitlines()[-1] and 900_000 < len(long["text"]) <= 1_000_000, long["lines"]
    begin = time.monotonic()
    lidar = await journal.about_lidar(0, "eth0")
    second = time.monotonic() - begin
    assert not lidar["cut"] and [e["kind"] for e in lidar["events"]] == ["link", "restart", "alert", "silence", "restart"], lidar
    few = await journal.part("recorder", 0, False, few=lambda: True)
    assert (few["lines"], few["limited"]) == (500, True), few["lines"]
    print(f"  {LINES} lines: {long['lines']} of them sent after {first:.1f} s, lidar events after {second:.1f} s")


if __name__ == "__main__":
    make() if sys.argv[1] == "make" else asyncio.run(main(sys.argv[1]))

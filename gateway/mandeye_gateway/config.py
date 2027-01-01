import dataclasses
import re
import tomllib
from dataclasses import dataclass, field

from .check import Limits as Check
from .notes import FORMATS
from .surveys import FOLDER


@dataclass
class Limits:
    no_new_file_s: float = 15.0
    sensor_silent_s: float = 3.0
    storage_low_min: float = 15.0
    storage_very_low_min: float = 5.0
    save_slow_s: float = 4.0
    buffer_factor: float = 2.5
    hot_c: float = 80.0
    controller_silent_s: float = 5.0
    lidar_link_s: float = 20.0
    lidar_link_losses: int = 3
    lidar_start_s: float = 180.0
    lidar_wake_s: float = 25.0
    lidar_dirty_share: float = 0.4
    lidar_dirty_window_s: float = 120.0
    notice_s: float = 300.0
    default_mb_per_s: float = 0.5


@dataclass
class Notes:
    folder: str = "notes"
    formats: list = field(default_factory=lambda: ["txt", "csv"])
    max_marks: int = 2000
    max_problems: int = 200
    page: bool = True
    media: bool = True
    media_while_recording: bool = False
    max_media: int = 20
    max_media_mb: float = 25.0
    media_reserve_mb: float = 500.0


@dataclass
class Chunks:
    keep_s: float = 120.0
    keep_mb: float = 64.0
    linger_s: float = 300.0


@dataclass
class Copies:
    allowed: bool = True
    while_recording: bool = False
    most_mb_per_s: float = 0.0
    at_once: int = 2


@dataclass
class Statistics:
    allowed: bool = True


@dataclass
class Logs:
    allowed: bool = True
    most_kb: int = 1000
    lines_while_recording: int = 500


@dataclass
class Telemetry:
    allowed: bool = True
    most_mb: float = 50.0
    every_s: float = 10.0


@dataclass
class Map:
    points_most: int = 4_000_000
    program: str = "/opt/mandeye-gateway/mandeye-odometry"  # HDMapping's calculation


@dataclass
class Config:
    token: str = ""
    listen_address: str = "10.55.0.1"
    listen_port: int = 8080
    scanner_name: str = "mandeye"
    controller_url: str = "http://127.0.0.1:8003"
    controller_zmq: str = "tcp://127.0.0.1:5556"
    status_polling: str = "auto"
    recordings: str = "/media/usb"
    recordings_must_be_mounted: bool = True
    throttled_file: str = ""
    temperature_file: str = "/sys/class/thermal/thermal_zone0/temp"
    lidar_link_file: str = "/sys/class/net/eth0/carrier"
    power_off_file: str = "/run/mandeye-gateway/power-off"
    switches: str = "/var/lib/mandeye-gateway"
    limits: Limits = field(default_factory=Limits)
    notes: Notes = field(default_factory=Notes)
    chunks: Chunks = field(default_factory=Chunks)
    copies: Copies = field(default_factory=Copies)
    map: Map = field(default_factory=Map)
    statistics: Statistics = field(default_factory=Statistics)
    logs: Logs = field(default_factory=Logs)
    telemetry: Telemetry = field(default_factory=Telemetry)
    check: Check = field(default_factory=Check)


def _build(cls, values, where):
    known = {f.name for f in dataclasses.fields(cls)}
    unknown = set(values) - known
    if unknown:
        raise ValueError(f"unknown setting in {where}: {', '.join(sorted(unknown))}")
    return cls(**values)


def load(path) -> Config:
    with open(path, "rb") as f:
        values = tomllib.load(f)
    values["limits"] = _build(Limits, values.get("limits", {}), "[limits]")
    values["notes"] = _build(Notes, values.get("notes", {}), "[notes]")
    values["chunks"] = _build(Chunks, values.get("chunks", {}), "[chunks]")
    values["copies"] = _build(Copies, values.get("copies", {}), "[copies]")
    values["map"] = _build(Map, values.get("map", {}), "[map]")
    values["statistics"] = _build(Statistics, values.get("statistics", {}), "[statistics]")
    values["logs"] = _build(Logs, values.get("logs", {}), "[logs]")
    values["telemetry"] = _build(Telemetry, values.get("telemetry", {}), "[telemetry]")
    values["check"] = _build(Check, values.get("check", {}), "[check]")
    config = _build(Config, values, str(path))
    if len(config.token) < 16:
        raise ValueError("token is missing or shorter than 16 characters")
    if config.status_polling not in ("auto", "always", "never"):
        raise ValueError("status_polling must be auto, always or never")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", config.notes.folder) or FOLDER.match(config.notes.folder):
        raise ValueError("[notes] folder must be a simple name, and not that of a recording")
    if not 100_000 <= config.map.points_most <= 8_000_000:
        raise ValueError("[map] points_most must be from 100000 to 8000000")
    for name, section in (("statistics", config.statistics), ("logs", config.logs), ("telemetry", config.telemetry)):
        if not isinstance(section.allowed, bool):
            raise ValueError(f"[{name}] allowed must be true or false")
    if not 10 <= config.logs.most_kb <= 10_000 or not 1 <= config.logs.lines_while_recording <= 10_000:
        raise ValueError("[logs] most_kb must be from 10 to 10000, lines_while_recording from 1 to 10000")
    if not 1 <= config.telemetry.most_mb <= 100_000 or not 1 <= config.telemetry.every_s <= 60:
        raise ValueError("[telemetry] most_mb must be from 1 to 100000, every_s from 1 to 60")
    for name, value in vars(config.check).items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise ValueError(f"[check] {name} must be a number above 0")
    if set(config.notes.formats) - set(FORMATS):
        raise ValueError(f"[notes] formats must be from: {', '.join(FORMATS)}")
    return config

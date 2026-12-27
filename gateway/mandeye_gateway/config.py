import dataclasses
import tomllib
from dataclasses import dataclass, field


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
    notice_s: float = 300.0
    default_mb_per_s: float = 0.5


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
    limits: Limits = field(default_factory=Limits)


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
    config = _build(Config, values, str(path))
    if len(config.token) < 16:
        raise ValueError("token is missing or shorter than 16 characters")
    if config.status_polling not in ("auto", "always", "never"):
        raise ValueError("status_polling must be auto, always or never")
    return config

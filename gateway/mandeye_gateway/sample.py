"""One look at the scanner, already independent of where the values came from."""
from dataclasses import dataclass, field
from typing import Optional

from .states import WAKING, app_state

MODELS = {9: "Mid-360", 10: "HAP", 15: "HAP", 35: "Mid-360s", 41: "Mid-360L"}


@dataclass
class LidarSample:
    serial: str
    model: Optional[str] = None
    points: Optional[int] = None  # packets since the controller started
    imu: Optional[int] = None
    faults: Optional[list] = None  # (id, level) of what the lidar reports itself; None: not known
    temp_c: Optional[float] = None


@dataclass
class Sample:
    state: str = "offline"
    limited: bool = False
    # from the controller, None when limited
    lidars: list = field(default_factory=list)
    data_flowing: Optional[bool] = None
    resting: Optional[bool] = None  # None: this controller never lets it rest
    begins: bool = False  # the controller is preparing a recording
    clock_off_s: Optional[float] = None  # between the clocks of lidar and scanner, without a sign; including the way through the network
    lidar_time_s: Optional[float] = None  # its clock, with the last packet
    lidar_rest: Optional[str] = None  # "resting" or "waking", from health.Rest
    last_file: Optional[str] = None
    last_file_points: Optional[int] = None
    last_file_mb: Optional[float] = None
    save_seconds: Optional[float] = None
    decimation: Optional[int] = None
    buffer_points: Optional[int] = None
    save_errors_total: Optional[int] = None
    save_errors_consecutive: Optional[int] = None
    mem_available_mb: Optional[int] = None
    mem_total_mb: Optional[int] = None
    # measured by the gateway
    folders: dict = field(default_factory=dict)  # {"continuous": path, "still": path}
    writable: Optional[bool] = None
    free_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    cpu_temp_c: Optional[float] = None
    lidar_link: Optional[bool] = None  # whether anything is at the other end of the lidar's cable
    under_voltage: Optional[bool] = None
    throttled: Optional[bool] = None
    voltage_was_low: Optional[bool] = None  # at some time since the computer was switched on


def _number(value, kind=float):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return kind(value)


def _faults(codes):
    """Livox: id << 16 | level, with the levels 1 = info, 2 = warning, 3 = error, 4 = fatal"""
    if not isinstance(codes, list):
        return None
    return [(code >> 16, code & 0xFF) for code in codes if isinstance(code, int) and not isinstance(code, bool) and code > 0]


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def parse_status(status) -> Sample:
    """Reads /json/status of the controller. Missing parts stay None; other lidar makers have no packet counters."""
    s = Sample(state=app_state(status.get("state")), begins=status.get("state") in WAKING)
    lidar = _dict(status.get("lidar"))
    multi = _dict(lidar.get("multi"))
    if isinstance(lidar.get("data_flowing"), bool):
        s.data_flowing = lidar["data_flowing"]
    if isinstance(lidar.get("resting"), bool):
        s.resting = lidar["resting"]
    clock_off = _number(_dict(lidar.get("LivoxLidarInfo")).get("m_time_diff"))
    if s.data_flowing:  # otherwise it is that of the last packet
        s.clock_off_s = clock_off
        time = _number(_dict(lidar.get("LivoxLidarInfo")).get("timestamp"))
        s.lidar_time_s = time / 1e9 if time else None
    infos, points, imu = _list(multi.get("LivoxLidarInfo")), _list(multi.get("lidar")), _list(multi.get("imu"))
    for i, info in enumerate(infos):
        info = _dict(info)
        # Only the fixed controller gives the counters per lidar. The separate lists are safe to use for one lidar.
        alone = len(infos) == 1
        s.lidars.append(LidarSample(
            serial=str(info.get("sn", "")),
            model=MODELS.get(info.get("dev_type")),
            points=_number(info.get("point_packets", points[0] if alone and points else None), int),
            imu=_number(info.get("imu_packets", imu[0] if alone and imu else None), int),
            faults=_faults(info.get("fault_codes")), temp_c=_number(info.get("core_temp_c"))))
    last = _dict(status.get("lastLazStatus"))
    if last.get("filename"):
        s.last_file = str(last["filename"])
        s.last_file_points = _number(last.get("points_count"), int)
        s.last_file_mb = _number(last.get("size_mb"))
        s.save_seconds = _number(last.get("save_duration_sec2"))
        s.decimation = _number(last.get("decimation_step"), int)
    s.buffer_points = _number(_dict(_dict(lidar.get("buffers")).get("point")).get("counter"), int)
    errors = _dict(status.get("saveErrors"))
    s.save_errors_total = _number(errors.get("total"), int)
    s.save_errors_consecutive = _number(errors.get("consecutive"), int)
    s.mem_available_mb = _number(status.get("mem_available_mb"), int)
    s.mem_total_mb = _number(status.get("mem_total_mb"), int)
    return s

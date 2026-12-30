"""Controller states as the app sees them."""
STATES = {
    "WAIT_FOR_RESOURCES": "starting",
    "IDLE": "idle",
    "STOPPED": "idle",
    "STARTING_SCAN": "recording",
    "SCANNING": "recording",
    "STOPPING_STAGE_1": "recording",
    "STOPPING_STAGE_2": "recording",
    "STOPPING": "saving",
    "STOPING_STOP_SCAN": "saving",  # sic, as in the controller
    "STARTING_STOP_SCAN": "still_countdown",
    "STOP_SCAN_IN_INITIAL_PROGRESS": "still_countdown",
    "STOP_SCAN_IN_PROGRESS": "still_recording",
    "LIDAR_ERROR": "lidar_error",
    "USB_IO_ERROR": "storage_error",
}
WAKING = ("STARTING_SCAN", "STARTING_STOP_SCAN")  # the controller stays in these while it wakes a resting lidar, see health.Rest
STILL = ("still_countdown", "still_recording")
STILL_TOTAL_S = 35.0


def app_state(raw):
    """An unknown state of a newer controller is shown as offline rather than as something harmless."""
    return STATES.get(raw, "offline")


def is_busy(state):
    return state in ("waking", "recording", "saving") + STILL

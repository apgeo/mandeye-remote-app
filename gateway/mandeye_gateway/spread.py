"""Gives up points of a map that has become too large, so that the others stay evenly spread. Messages as in track.py."""
import struct

import numpy as np

CELL_BITS = 3  # the scanner sends one point for every 8 x 8 x 8 cm


def rank(cm):
    """0 to 255 for each point (rows of x, y, z in cm), the same for a whole cell. The apps calculate the same: live/tiles.ts, MapTiles.kt"""
    x, y, z = ((cm[:, i].astype(np.int64) >> CELL_BITS).astype(np.uint32) for i in range(3))
    h = x * np.uint32(73856093) ^ y * np.uint32(19349669) ^ z * np.uint32(83492791)
    h = (h ^ h >> np.uint32(15)) * np.uint32(0x2C1B3C6D)
    return (h ^ h >> np.uint32(12)) & np.uint32(255)


def thin(message, step):
    """A message with points, without those that the map no longer has"""
    head = 8 if message[:4] == b"MPM1" else 20
    points = np.frombuffer(message, "<i2", offset=head).reshape(-1, 4)
    place = np.frombuffer(message, "<i4", 3, 8) if head == 20 else 0
    points = points[rank(points[:, :3] + place) < 256 >> step]
    return message[:4] + struct.pack("<I", head - 8 + 8 * len(points)) + message[8:head] + points.tobytes()


def thin_all(messages, step):
    """One after the other in the same list, so that the old and the new map are not both in memory"""
    for i, message in enumerate(messages):
        messages[i] = thin(message, step)

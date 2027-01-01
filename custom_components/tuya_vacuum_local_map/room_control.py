"""Opt-in local room cleaning for the documented DP127 JSON protocol.

Only a matching command observed on this live connection may be reused.
No raw map identifiers, app identifiers, or command frames are persisted/logged.
"""

from __future__ import annotations

import base64
import copy
import json
import time
from concurrent.futures import Future
from threading import Lock
from typing import Any

DP = "127"
IDLE = frozenset({"charged", "chargring", "charging", "fullcharge", "standby"})
MAX_AGE = 3600
COOLDOWN = 60


class RoomControlError(Exception):
    """Safe, non-sensitive failure message."""


def _integer(value: Any) -> bool:
    return type(value) is int


def _decode(value: Any) -> dict | None:
    if not isinstance(value, str) or len(value) > 65536:
        return None
    try:
        frame = json.loads(base64.b64decode(value, validate=True))
    except (ValueError, RecursionError):
        return None
    return frame if isinstance(frame, dict) else None


def _template(frame: dict, map_id: int, ids: set[int]) -> bool:
    # Deliberately refuse new variants: do not replay arbitrary app commands.
    if set(frame) != {"data", "infoType", "message", "dInfo"}:
        return False
    if frame["infoType"] != 30000 or frame["message"] != "ok":
        return False
    info, data = frame["dInfo"], frame["data"]
    if not isinstance(info, dict) or set(info) != {"ts", "userId"}:
        return False
    if (
        not isinstance(info["ts"], str)
        or len(info["ts"]) != 13
        or not info["ts"].isdigit()
    ):
        return False
    if not isinstance(info["userId"], str) or not info["userId"]:
        return False
    if not isinstance(data, dict) or set(data) != {"cmds", "mainCmds"}:
        return False
    cmds = data["cmds"]
    if data["mainCmds"] != [21005] or not isinstance(cmds, list) or len(cmds) != 2:
        return False
    room, start = cmds
    if not isinstance(room, dict) or set(room) != {"data", "infoType"}:
        return False
    if room["infoType"] != 21023 or start != {
        "infoType": 21005,
        "data": {"mode": "reAppointClean"},
    }:
        return False
    fields = room["data"]
    if not isinstance(fields, dict) or set(fields) != {
        "cleanId",
        "extraAreas",
        "mapId",
        "segmentId",
    }:
        return False
    segments = fields["segmentId"]
    return (
        fields["cleanId"] == [-3]
        and fields["extraAreas"] == []
        and _integer(fields["mapId"])
        and fields["mapId"] == map_id
        and isinstance(segments, list)
        and bool(segments)
        and all(_integer(i) and i in ids for i in segments)
    )


def resolve_rooms(visible: dict[int, str], names: list[str]) -> list[int]:
    """Resolve user-defined names without guessing or accepting ambiguous names."""
    result = []
    for name in names:
        if not isinstance(name, str) or not name.strip():
            raise RoomControlError("Room name is empty or invalid.")
        matches = [
            i
            for i, label in visible.items()
            if label.strip().casefold() == name.strip().casefold()
        ]
        if len(matches) != 1:
            raise RoomControlError("Room name is unknown or ambiguous.")
        result.append(matches[0])
    if not result or len(set(result)) != len(result):
        raise RoomControlError("Room name selection is empty or duplicated.")
    return result


class RoomControl:
    """One bounded command slot; all device I/O happens on the existing worker."""

    def __init__(self, enabled: bool = False, clock=time.monotonic):
        self.enabled = enabled
        self.clock = clock
        self.lock = Lock()
        self.connected = False
        self.map_id = None
        self.ids: set[int] = set()
        self.sample = None
        self.sample_at = 0.0
        self.last_send = float("-inf")
        self.pending: tuple[tuple[int, ...], Future] | None = None

    def reset(self, connected: bool = False) -> None:
        with self.lock:
            self.connected = connected
            self.map_id = None
            self.ids.clear()
            self.sample = None
            if self.pending is not None:
                _, future = self.pending
                if future.set_running_or_notify_cancel():
                    future.set_exception(
                        RoomControlError("Connection changed; no command sent.")
                    )
                self.pending = None

    def observe(self, dps: dict) -> None:
        if not self.enabled or DP not in dps:
            return
        frame = _decode(dps[DP])
        if frame is None:
            return
        with self.lock:
            if frame.get("infoType") == 21004:
                data = frame.get("data")
                if not isinstance(data, dict):
                    return
                mid, areas = data.get("mapId"), data.get("autoAreaValue")
                if not _integer(mid) or not isinstance(areas, list):
                    return
                ids = {
                    x["id"]
                    for x in areas
                    if isinstance(x, dict)
                    and _integer(x.get("id"))
                    and x["id"] > 0
                }
                if not ids:
                    return
                if mid != self.map_id or ids != self.ids:
                    self.sample = None
                self.map_id, self.ids = mid, ids
            elif self.map_id is not None and _template(frame, self.map_id, self.ids):
                self.sample = frame
                self.sample_at = self.clock()

    def request(self, rooms: list[int]) -> Future:
        with self.lock:
            self._validate(rooms)
            if self.pending is not None:
                raise RoomControlError("Another room command is pending.")
            future = Future()
            self.pending = tuple(rooms), future
            return future

    def _validate(self, rooms) -> None:
        if not self.enabled or not self.connected:
            raise RoomControlError("Room control is disabled or disconnected.")
        if (
            not rooms
            or len(rooms) > 32
            or not all(_integer(i) and i in self.ids for i in rooms)
            or len(set(rooms)) != len(rooms)
        ):
            raise RoomControlError("Unknown, empty or duplicate room selection.")
        if self.sample is None or self.clock() - self.sample_at > MAX_AGE:
            raise RoomControlError(
                "Open the app map and perform one room clean for calibration."
            )
        if self.clock() - self.last_send < COOLDOWN:
            raise RoomControlError(
                "Previous command is still within its confirmation window."
            )

    def take(self):
        with self.lock:
            item, self.pending = self.pending, None
            if item is None:
                return None
            rooms, future = item
            return item if future.set_running_or_notify_cancel() else None

    def payload(self, rooms, status: dict) -> str:
        with self.lock:
            self._validate(rooms)
            if not isinstance(status, dict) or status.get("101") is not False:
                raise RoomControlError("Vacuum idle state could not be verified.")
            if status.get("105") not in IDLE:
                raise RoomControlError("Vacuum is not idle or docked.")
            frame = copy.deepcopy(self.sample)
            frame["dInfo"]["ts"] = str(time.time_ns() // 1_000_000)
            frame["data"]["cmds"][0]["data"]["segmentId"] = list(rooms)
            self.last_send = self.clock()
            return base64.b64encode(
                json.dumps(frame, ensure_ascii=True, separators=(",", ":")).encode(
                    "ascii"
                )
            ).decode("ascii")

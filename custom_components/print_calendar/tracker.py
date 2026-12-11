"""Turns the printer's state into a list of prints. No Home Assistant imports, so the rules can be tested on recorded
history.

A print is identified by its start time, not by status changes: the printer drops off the network now and then (status
"unavailable"/"offline") and may finish one print and start the next while Home Assistant does not see it. The start
time first comes as a full minute and seconds later as the exact second, so starts within START_TOLERANCE are the same
print.

Rules, per snapshot (the printer's state after a burst of changes):
- unavailable, offline, unknown: ignored, the open print stays open.
- idle while a print is open: the end was missed; the print is closed as "unknown" at the time it was last seen.
- prepare, running, pause, init, slicing: updates the open print or opens a new one. A different start time closes the
  open print as "unknown" first. A print closed as "unknown" with the same start is reopened.
- finish, failed: closes the open print. Without an open print (end seen after a gap or a restart) the print is
  recorded from the snapshot, unless it is already known; a print closed as "unknown" is upgraded.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

PREPARING = frozenset({"prepare", "init", "slicing"})
ACTIVE = PREPARING | {"running", "pause"}
ENDED = {"finish": "finished", "failed": "failed"}
START_TOLERANCE = timedelta(minutes=3)
# A finished print seen without its run is only recorded if it ended at most this long ago (stale "finish" states
# after the printer comes back online keep the last print's start time).
LATE_END_LIMIT = timedelta(days=2)

RUNNING, FINISHED, FAILED, UNKNOWN = "running", "finished", "failed", "unknown"


@dataclass(frozen=True)
class Snapshot:
    at: datetime
    status: str | None
    name: str | None = None
    start: datetime | None = None
    expected_end: datetime | None = None
    weight_g: float | None = None
    length_m: float | None = None
    layers: int | None = None
    layer: int | None = None
    progress: float | None = None
    objects: tuple[str, ...] = ()


@dataclass
class Print:
    start: datetime
    last_seen: datetime
    name: str | None = None
    end: datetime | None = None
    expected_end: datetime | None = None
    result: str = RUNNING
    weight_g: float | None = None
    length_m: float | None = None
    layers: int | None = None
    layer: int | None = None
    progress: float | None = None
    objects: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.start.isoformat()

    @property
    def is_open(self) -> bool:
        return self.result == RUNNING

    def share(self) -> float | None:
        """Share of the planned filament used: 1 when finished, otherwise the last progress (None if unknown)."""
        if self.result == FINISHED:
            return 1.0
        if self.progress is None:
            return None
        return max(0.0, min(self.progress, 100.0)) / 100

    def used_g(self) -> float | None:
        """Filament used in grams: the planned weight when finished, proportional to the progress otherwise."""
        share = self.share()
        if self.weight_g is None or share is None:
            return None
        return round(self.weight_g * share, 2)

    def finish_time(self, now: datetime) -> datetime:
        """End of the print; for an open print the expected end, but not before now."""
        if self.end is not None:
            return self.end
        candidates = [now] + ([self.expected_end] if self.expected_end else [])
        return max(max(candidates), self.start + timedelta(minutes=1))

    def duration(self, now: datetime) -> timedelta:
        end = self.end if self.end is not None else now
        return max(end - self.start, timedelta(0))

    def to_dict(self) -> dict[str, Any]:
        iso = lambda v: v.isoformat() if v else None  # noqa: E731
        return {
            "start": iso(self.start), "last_seen": iso(self.last_seen), "name": self.name, "end": iso(self.end),
            "expected_end": iso(self.expected_end), "result": self.result, "weight_g": self.weight_g,
            "length_m": self.length_m, "layers": self.layers, "layer": self.layer, "progress": self.progress,
            "objects": list(self.objects),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Print:
        dt = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
        return cls(
            start=dt(data["start"]), last_seen=dt(data["last_seen"]), name=data.get("name"), end=dt(data.get("end")),
            expected_end=dt(data.get("expected_end")), result=data.get("result", UNKNOWN),
            weight_g=data.get("weight_g"), length_m=data.get("length_m"), layers=data.get("layers"),
            layer=data.get("layer"), progress=data.get("progress"), objects=list(data.get("objects") or []),
        )


class Tracker:
    def __init__(self, prints: list[Print] | None = None) -> None:
        self.prints: list[Print] = sorted(prints or [], key=lambda p: p.start)

    @property
    def current(self) -> Print | None:
        return next((p for p in reversed(self.prints) if p.is_open), None)

    def update(self, snap: Snapshot) -> bool:
        """Apply one snapshot; True if a print was added or changed."""
        status = (snap.status or "").lower()
        current = self.current
        if status in ACTIVE:
            return self._active(snap, current)
        if status in ENDED:
            return self._ended(snap, current, ENDED[status])
        if status == "idle" and current is not None:
            self._close(current, current.last_seen, UNKNOWN)
            return True
        return False

    def _active(self, snap: Snapshot, current: Print | None) -> bool:
        if snap.start is None:
            if current is None:
                return False
            return self._apply(current, snap)
        if current is not None and not _same_start(current.start, snap.start):
            self._close(current, current.last_seen, UNKNOWN)
            current = None
        if current is None:
            known = self._find(snap.start)
            if known is not None and known.result != UNKNOWN:
                return False  # stale combination: a closed print's start with an active status
            if known is not None:
                known.result, known.end = RUNNING, None
                current = known
            else:
                current = Print(start=snap.start, last_seen=snap.at)
                self.prints.append(current)
                self.prints.sort(key=lambda p: p.start)
            self._apply(current, snap)
            return True
        return self._apply(current, snap)

    def _ended(self, snap: Snapshot, current: Print | None, result: str) -> bool:
        if current is not None and (snap.start is None or _same_start(current.start, snap.start)):
            self._apply(current, snap)
            self._close(current, snap.at, result)
            return True
        if current is not None:
            self._close(current, current.last_seen, UNKNOWN)
        if snap.start is None:
            return current is not None
        end = snap.at
        if snap.expected_end is not None and snap.start <= snap.expected_end < end:
            end = snap.expected_end
        known = self._find(snap.start)
        if known is not None:
            if known.result != UNKNOWN:
                return current is not None
            seen = known.last_seen
            self._apply(known, snap)
            self._close(known, max(end, seen), result)
            return True
        if snap.at - end > LATE_END_LIMIT or snap.start > end:
            return current is not None
        late = Print(start=snap.start, last_seen=snap.at)
        self._apply(late, snap)
        self._close(late, end, result)
        self.prints.append(late)
        self.prints.sort(key=lambda p: p.start)
        return True

    def _find(self, start: datetime) -> Print | None:
        return next((p for p in self.prints if _same_start(p.start, start)), None)

    @staticmethod
    def _close(p: Print, end: datetime, result: str) -> None:
        p.end, p.result = max(end, p.start), result
        if result == FINISHED:
            p.progress = 100.0
            if p.layers:
                p.layer = p.layers

    @staticmethod
    def _apply(p: Print, snap: Snapshot) -> bool:
        before = replace(p, objects=list(p.objects))
        if snap.start is not None:
            p.start = snap.start  # the later value is the exact second
        if snap.name:
            p.name = snap.name
        if snap.expected_end is not None and snap.expected_end >= p.start:
            p.expected_end = snap.expected_end
        if snap.weight_g:
            p.weight_g = snap.weight_g
        if snap.length_m:
            p.length_m = snap.length_m
        if snap.layers:
            p.layers = snap.layers
        # Progress and layer only while printing or at the end: during "prepare" they still show the previous print,
        # after "failed" the printer resets them to 0. Within a print they only grow.
        if (snap.status or "").lower() not in PREPARING:
            if snap.layer is not None and snap.layer >= (p.layer or 0):
                p.layer = snap.layer
            if snap.progress is not None and snap.progress >= (p.progress or 0):
                p.progress = snap.progress
        if snap.objects:
            p.objects = list(snap.objects)
        p.last_seen = max(p.last_seen, snap.at)
        return _significant(before) != _significant(p)


def _same_start(a: datetime, b: datetime) -> bool:
    return abs(a - b) <= START_TOLERANCE


def _significant(p: Print) -> tuple:
    """Fields shown anywhere; last_seen alone is not a change worth writing."""
    return (p.start, p.name, p.end, p.expected_end, p.result, p.weight_g, p.length_m, p.layers, p.layer, p.progress,
            tuple(p.objects))

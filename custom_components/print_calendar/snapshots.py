"""Builds snapshots from entity states. No Home Assistant imports.

The printer integration writes its sensors one after another (status, start time, weight, ... a few milliseconds
apart). A snapshot is therefore taken only at the end of a burst: when no other change follows within SETTLE, at the
latest MAX_BURST after the burst began. Live, the manager waits the same way; for recorded history, replay() does it on
the timestamps.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .tracker import Snapshot

SETTLE = timedelta(seconds=2)
MAX_BURST = timedelta(seconds=10)  # a snapshot at least this often, even if changes keep coming

# Keys of the printer entities (translation keys of the Bambu Lab integration) and the snapshot field they fill.
KEYS = {
    "print_status": "status",
    "subtask_name": "name",
    "start_time": "start",
    "end_time": "expected_end",
    "print_weight": "weight_g",
    "print_length": "length_m",
    "total_layers": "layers",
    "current_layer": "layer",
    "print_progress": "progress",
    "printable_objects": "objects",
}
MISSING = {"", "unknown", "unavailable", "none"}


@dataclass(frozen=True)
class Value:
    state: str | None
    attributes: Mapping[str, Any]


def _text(v: Value | None) -> str | None:
    if v is None or v.state is None or v.state.strip().lower() in MISSING:
        return None
    return v.state.strip()


def _time(v: Value | None) -> datetime | None:
    text = _text(v)
    if text is None:
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo else None


def _float(v: Value | None) -> float | None:
    text = _text(v)
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def _int(v: Value | None) -> int | None:
    f = _float(v)
    return int(f) if f is not None else None


def _objects(v: Value | None) -> tuple[str, ...]:
    if v is None:
        return ()
    objects = v.attributes.get("objects")
    if isinstance(objects, Mapping):
        return tuple(str(o) for o in objects.values() if o)
    if isinstance(objects, list):
        return tuple(str(o) for o in objects if o)
    return ()


def snapshot(at: datetime, values: Mapping[str, Value]) -> Snapshot:
    """Snapshot from the current values, keyed by translation key."""
    status = values.get("print_status")
    return Snapshot(
        at=at,
        status=status.state if status else None,
        name=_text(values.get("subtask_name")),
        start=_time(values.get("start_time")),
        expected_end=_time(values.get("end_time")),
        weight_g=_float(values.get("print_weight")),
        length_m=_float(values.get("print_length")),
        layers=_int(values.get("total_layers")),
        layer=_int(values.get("current_layer")),
        progress=_float(values.get("print_progress")),
        objects=_objects(values.get("printable_objects")),
    )


def replay(changes: Iterable[tuple[datetime, str, Value]]) -> list[Snapshot]:
    """Snapshots from recorded changes (time, key, value): one at the end of each burst, with all values carried
    forward."""
    ordered = sorted(changes, key=lambda c: c[0])
    values: dict[str, Value] = {}
    result: list[Snapshot] = []
    burst_start: datetime | None = None
    for i, (at, key, value) in enumerate(ordered):
        values[key] = value
        burst_start = burst_start or at
        nxt = ordered[i + 1][0] if i + 1 < len(ordered) else None
        if nxt is None or nxt - at > SETTLE or at - burst_start >= MAX_BURST:
            result.append(snapshot(at, values))
            burst_start = None
    return result

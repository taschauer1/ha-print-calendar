"""Monthly figures and calendar texts from the list of prints. No Home Assistant imports.

A print belongs to the month in which it started (local time). Open prints count with their current state: duration up
to now, filament in proportion to the progress, so the figures only grow while a print runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from .tracker import FAILED, FINISHED, RUNNING, UNKNOWN, Print

RESULT_TEXT = {
    RUNNING: "läuft",
    FINISHED: "fertig",
    FAILED: "abgebrochen",
    UNKNOWN: "Ende nicht gesehen (Drucker war nicht erreichbar)",
}
RESULT_MARK = {RUNNING: "▶", FINISHED: "✓", FAILED: "✗", UNKNOWN: "?"}


@dataclass(frozen=True)
class MonthFigures:
    month: str  # YYYY-MM
    prints: int
    finished: int
    failed: int
    unknown: int
    running: int
    hours: float
    filament_g: float


def month_of(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def previous_month(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def figures(prints: list[Print], month: str, tz: tzinfo, now: datetime) -> MonthFigures:
    selected = [p for p in prints if month_of(p.start.astimezone(tz).date()) == month]
    count = lambda r: sum(1 for p in selected if p.result == r)  # noqa: E731
    seconds = sum(p.duration(now).total_seconds() for p in selected)
    grams = sum(p.used_g() or 0 for p in selected)
    return MonthFigures(
        month=month, prints=len(selected), finished=count(FINISHED), failed=count(FAILED), unknown=count(UNKNOWN),
        running=count(RUNNING), hours=round(seconds / 3600, 2), filament_g=round(grams, 1),
    )


def total_filament_g(prints: list[Print]) -> float:
    return round(sum(p.used_g() or 0 for p in prints), 1)


def _num(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _hours(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    return f"{minutes // 60}:{minutes % 60:02d} h"


def title(p: Print) -> str:
    name = p.name or "3D-Druck"
    if p.result == RUNNING and p.progress is not None:
        return f"{RESULT_MARK[RUNNING]} {name} · {p.progress:.0f} %"
    return f"{RESULT_MARK[p.result]} {name}"


def description(p: Print, now: datetime) -> str:
    result = RESULT_TEXT[p.result]
    if p.result in (RUNNING, FAILED, UNKNOWN) and p.progress is not None:
        result += f" bei {p.progress:.0f} %"
    lines = [f"Ergebnis: {result}", f"Dauer: {_hours(p.duration(now))}"]
    used = p.used_g()
    if p.weight_g:
        if p.result == FINISHED or used is None:
            lines.append(f"Filament: {_num(p.weight_g)} g")
        else:
            lines.append(f"Filament: ca. {_num(used)} g von {_num(p.weight_g)} g")
    if p.length_m:
        lines.append(f"Länge: {_num(p.length_m, 2)} m")
    if p.layers:
        lines.append(f"Schichten: {p.layers}" if p.result == FINISHED or not p.layer else f"Schichten: {p.layer} von {p.layers}")
    if p.objects:
        lines.append("Objekte: " + ", ".join(p.objects))
    return "\n".join(lines)

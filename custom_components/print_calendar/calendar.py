"""Calendar calendar.3d_druck: one event per print. An open print ends at its expected end (not before now); title
marks the result (▶ running with progress, ✓ finished, ✗ aborted, ? end not seen)."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PrintCalendarConfigEntry
from .const import UID_HOST
from .entity import PrintCalendarEntity
from .stats import description, title
from .tracker import Print


async def async_setup_entry(
    hass: HomeAssistant, entry: PrintCalendarConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([PrintCalendar(entry.runtime_data)])


def to_event(p: Print, now: datetime) -> CalendarEvent:
    return CalendarEvent(
        start=dt_util.as_local(p.start),
        end=dt_util.as_local(p.finish_time(now)),
        summary=title(p),
        description=description(p, now),
        uid=f"{p.start.astimezone(dt_util.UTC):%Y%m%dT%H%M%SZ}@{UID_HOST}",
    )


class PrintCalendar(PrintCalendarEntity, CalendarEntity):
    _attr_name = None  # the device name "3D-Druck"

    def __init__(self, manager) -> None:
        super().__init__(manager, "calendar")
        self.entity_id = "calendar.3d_druck"

    @property
    def event(self) -> CalendarEvent | None:
        """The running print, if any."""
        current = self.manager.tracker.current
        return to_event(current, dt_util.utcnow()) if current else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        now = dt_util.utcnow()
        return [
            to_event(p, now) for p in self.manager.prints if p.start < end_date and p.finish_time(now) > start_date
        ]

"""Watches the printer entities, keeps the list of prints and stores it.

The printer entities are found on the configured device by their translation keys (snapshots.KEYS), so renaming them
does not matter. Changes are collected like in snapshots.replay(): a snapshot SETTLE after the last change, at the
latest MAX_BURST after the first.

On every start, the recorded history since the last processed snapshot (at most the recorder's keep_days) is replayed
first. That fills the calendar on the first setup and catches prints while the integration was not running. Replaying
twice is harmless: prints are identified by their start time.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_DEVICE_ID, PRINTER_INTEGRATION, SIGNAL_UPDATED, STORAGE_KEY, STORAGE_VERSION
from .snapshots import KEYS, MAX_BURST, SETTLE, Value, replay, snapshot
from .tracker import Print, Tracker

_LOGGER = logging.getLogger(__name__)

SAVE_DELAY = 30  # seconds
TICK = timedelta(minutes=1)  # open prints: calendar end and figures move with the clock


def printer_entities(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """Entity ids of the printer device by translation key (only the keys in snapshots.KEYS)."""
    registry = er.async_get(hass)
    found: dict[str, str] = {}
    for entry in er.async_entries_for_device(registry, device_id):
        if entry.platform == PRINTER_INTEGRATION and entry.translation_key in KEYS and entry.disabled_by is None:
            found.setdefault(entry.translation_key, entry.entity_id)
    return found


def _value(state: State | None) -> Value | None:
    return Value(state.state, dict(state.attributes)) if state is not None else None


class PrintManager:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}")
        self.tracker = Tracker()
        self.processed_until: datetime | None = None
        self.entities: dict[str, str] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._pending: CALLBACK_TYPE | None = None
        self._burst_start: datetime | None = None

    @property
    def prints(self) -> list[Print]:
        return self.tracker.prints

    async def async_load(self) -> None:
        data = await self.store.async_load() or {}
        self.tracker = Tracker([Print.from_dict(p) for p in data.get("prints", [])])
        until = data.get("processed_until")
        self.processed_until = datetime.fromisoformat(until) if until else None

    async def async_start(self) -> None:
        self.entities = printer_entities(self.hass, self.entry.data[CONF_DEVICE_ID])
        if "print_status" not in self.entities:
            _LOGGER.warning("Printer device has no print status entity; nothing is recorded")
            return
        try:
            await self._async_backfill()
        except Exception:  # the history is a bonus; live recording must start anyway
            _LOGGER.exception("Reading the recorded printer history failed")
        self._unsubs.append(
            async_track_state_change_event(self.hass, list(self.entities.values()), self._on_change)
        )
        self._unsubs.append(async_track_time_interval(self.hass, self._on_tick, TICK))
        self._process()

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._pending:
            self._pending()
            self._pending = None

    async def _async_backfill(self) -> None:
        if "recorder" not in self.hass.config.components:
            return
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

        recorder = get_instance(self.hass)
        now = dt_util.utcnow()
        earliest = now - timedelta(days=recorder.keep_days)
        start = max(self.processed_until, earliest) if self.processed_until else earliest
        by_entity = {v: k for k, v in self.entities.items()}
        states = await recorder.async_add_executor_job(
            lambda: history.get_significant_states(
                self.hass, start, now, list(by_entity), include_start_time_state=True, significant_changes_only=False,
            )
        )
        changes = [
            (s.last_changed, by_entity[entity_id], _value(s))
            for entity_id, items in states.items()
            for s in items
            if isinstance(s, State)
        ]
        snaps = replay(changes)
        changed = False
        for snap in snaps:
            changed |= self.tracker.update(snap)
        _LOGGER.debug("Replayed %d snapshots since %s, %d prints known", len(snaps), start, len(self.prints))
        self.processed_until = now
        self._save()
        if changed:
            async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _on_change(self, event: Event[EventStateChangedData]) -> None:
        now = dt_util.utcnow()
        self._burst_start = self._burst_start or now
        if self._pending:
            self._pending()
        delay = SETTLE if now - self._burst_start < MAX_BURST else timedelta(0)
        self._pending = async_call_later(self.hass, delay, self._on_settled)

    @callback
    def _on_settled(self, _now: datetime) -> None:
        self._pending = None
        self._burst_start = None
        self._process()

    @callback
    def _on_tick(self, _now: datetime) -> None:
        if self.tracker.current is not None:
            async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _process(self) -> None:
        values = {key: _value(self.hass.states.get(entity_id)) for key, entity_id in self.entities.items()}
        snap = snapshot(dt_util.utcnow(), {k: v for k, v in values.items() if v is not None})
        changed = self.tracker.update(snap)
        self.processed_until = snap.at
        self._save()
        if changed:
            async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    @callback
    def _save(self) -> None:
        self.store.async_delay_save(self._data, SAVE_DELAY)

    @callback
    def _data(self) -> dict[str, Any]:
        return {
            "prints": [p.to_dict() for p in self.prints],
            "processed_until": self.processed_until.isoformat() if self.processed_until else None,
        }

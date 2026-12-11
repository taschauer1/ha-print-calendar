"""Sensors: prints, print hours and filament this month (previous month as attribute), filament in total and the
last print. A print belongs to the month it started in (Home Assistant's time zone). Entity ids and attribute names
are German and fixed, so automations do not depend on the language of Home Assistant."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import PrintCalendarConfigEntry
from .entity import PrintCalendarEntity
from .stats import MonthFigures, figures, month_of, previous_month, total_filament_g
from .tracker import RUNNING


async def async_setup_entry(
    hass: HomeAssistant, entry: PrintCalendarConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    m = entry.runtime_data
    async_add_entities([
        PrintsMonthSensor(m), HoursMonthSensor(m), FilamentMonthSensor(m), FilamentTotalSensor(m), LastPrintSensor(m),
    ])


class _MonthSensor(PrintCalendarEntity, SensorEntity):
    def _months(self) -> tuple[MonthFigures, MonthFigures]:
        now = dt_util.now()
        tz = dt_util.get_default_time_zone()
        this = figures(self.manager.prints, month_of(now.date()), tz, dt_util.utcnow())
        before = figures(self.manager.prints, month_of(previous_month(now.date())), tz, dt_util.utcnow())
        return this, before


class PrintsMonthSensor(_MonthSensor):
    _attr_translation_key = "prints_month"
    _attr_icon = "mdi:printer-3d"

    def __init__(self, manager) -> None:
        super().__init__(manager, "prints_month")
        self.entity_id = "sensor.3d_druck_drucke_monat"

    @property
    def native_value(self) -> int:
        return self._months()[0].prints

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        this, before = self._months()
        return {
            "monat": this.month, "fertig": this.finished, "abgebrochen": this.failed, "unbekannt": this.unknown,
            "laeuft": this.running, "vormonat": before.prints, "vormonat_fertig": before.finished,
            "vormonat_abgebrochen": before.failed,
        }


class HoursMonthSensor(_MonthSensor):
    _attr_translation_key = "hours_month"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:timer-outline"

    def __init__(self, manager) -> None:
        super().__init__(manager, "hours_month")
        self.entity_id = "sensor.3d_druck_stunden_monat"

    @property
    def native_value(self) -> float:
        return self._months()[0].hours

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        this, before = self._months()
        return {"monat": this.month, "vormonat": before.hours}


class FilamentMonthSensor(_MonthSensor):
    _attr_translation_key = "filament_month"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:printer-3d-nozzle"

    def __init__(self, manager) -> None:
        super().__init__(manager, "filament_month")
        self.entity_id = "sensor.3d_druck_filament_monat"

    @property
    def native_value(self) -> float:
        return self._months()[0].filament_g

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        this, before = self._months()
        return {"monat": this.month, "vormonat": before.filament_g}


class FilamentTotalSensor(PrintCalendarEntity, SensorEntity):
    """All recorded prints; total_increasing, so Home Assistant's statistics give the use per day, week or month."""

    _attr_translation_key = "filament_total"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:printer-3d-nozzle"

    def __init__(self, manager) -> None:
        super().__init__(manager, "filament_total")
        self.entity_id = "sensor.3d_druck_filament_gesamt"

    @property
    def native_value(self) -> float:
        return total_filament_g(self.manager.prints)


class LastPrintSensor(PrintCalendarEntity, SensorEntity):
    """Name of the running or most recent print; result, times and filament as attributes."""

    _attr_translation_key = "last_print"
    _attr_icon = "mdi:printer-3d"

    def __init__(self, manager) -> None:
        super().__init__(manager, "last_print")
        self.entity_id = "sensor.3d_druck_letzter"

    @property
    def native_value(self) -> str | None:
        last = self.manager.prints[-1] if self.manager.prints else None
        return (last.name or "3D-Druck")[:255] if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.manager.prints:
            return {}
        p = self.manager.prints[-1]
        now = dt_util.utcnow()
        return {
            "ergebnis": p.result,
            "start": dt_util.as_local(p.start).isoformat(),
            "ende": dt_util.as_local(p.end).isoformat() if p.end else None,
            "voraussichtliches_ende": dt_util.as_local(p.expected_end).isoformat()
            if p.result == RUNNING and p.expected_end else None,
            "dauer_h": round(p.duration(now).total_seconds() / 3600, 2),
            "fortschritt": p.progress,
            "filament_g": p.used_g(),
            "filament_geplant_g": p.weight_g,
            "objekte": p.objects,
        }

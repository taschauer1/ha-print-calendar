"""3D print calendar: every print of a Bambu Lab printer as a calendar event, with monthly figures.

Reads the entities of the Bambu Lab integration (ha-bambulab) for one printer device. Provides calendar.3d_druck (one
event per print, created at the start, completed at the end; aborted prints included) and sensors for prints, print
hours and filament this month (previous month as attribute), filament in total and the last print. Filament of aborted
prints counts in proportion to the progress. The list of prints is stored in /config/.storage.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .manager import PrintManager

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR]

type PrintCalendarConfigEntry = ConfigEntry[PrintManager]


async def async_setup_entry(hass: HomeAssistant, entry: PrintCalendarConfigEntry) -> bool:
    manager = PrintManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await manager.async_start()
    entry.async_on_unload(manager.async_stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PrintCalendarConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

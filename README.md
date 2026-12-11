# 3D print calendar for Home Assistant

Custom integration that keeps a calendar of every print of a **Bambu Lab** printer, with monthly figures for prints,
print hours and filament. It reads the entities of the [Bambu Lab integration](https://github.com/greghesp/ha-bambulab)
(ha-bambulab); it does not talk to the printer itself.

## Features

| Entity | Content |
|---|---|
| `calendar.3d_druck` | One event per print, created at the start and completed at the end. Title: `▶ name · 45 %` while printing, `✓ name` finished, `✗ name` aborted, `? name` end not seen. Description: result, duration, filament, length, layers, objects. |
| `sensor.3d_druck_drucke_monat` | Prints started this month; attributes `fertig`, `abgebrochen`, `unbekannt`, `laeuft`, `vormonat`, `vormonat_fertig`, `vormonat_abgebrochen`. |
| `sensor.3d_druck_stunden_monat` | Print hours this month (h); attribute `vormonat`. |
| `sensor.3d_druck_filament_monat` | Filament this month (g); attribute `vormonat`. |
| `sensor.3d_druck_filament_gesamt` | Filament of all recorded prints (g), `total_increasing` - Home Assistant's statistics give the use per day, week or month. |
| `sensor.3d_druck_letzter` | Name of the running or last print; attributes `ergebnis`, `start`, `ende`, `voraussichtliches_ende`, `dauer_h`, `fortschritt`, `filament_g`, `filament_geplant_g`, `objekte`. |

Entity ids and attribute names are German and fixed, so automations do not depend on the language of Home Assistant.
Entity names are translated (English, German).

**Counting:** a print belongs to the month it started in (Home Assistant's time zone). Aborted prints are included;
their filament counts in proportion to the progress when they stopped (the printer only reports the planned weight).
Running prints count with their current progress and duration, so the figures only grow while a print runs.

**Gaps:** printers drop off the network now and then. A print is identified by its start time, not by status changes:
an `unavailable` or `offline` printer keeps the print open; if the printer comes back with a different print, or idle,
the missed one is kept with the result "end not seen" (`?`) and the time it was last seen. If the printer later reports
that print as finished, it is completed.

**History:** on setup the recorded history is replayed (as far back as the recorder keeps it, 10 days by default), so
the calendar starts with your recent prints. On every start the history since the last run is replayed as well. The
list of prints is stored in `/config/.storage/print_calendar.<entry id>`.

## Installation

HACS: *HACS > ⋮ > Custom repositories*, add `https://github.com/taschauer1/ha-print-calendar` as type *Integration*,
install *3D print calendar*, restart Home Assistant. Manual: copy `custom_components/print_calendar` to
`/config/custom_components/` and restart.

Requires Home Assistant 2026.3 or later and the Bambu Lab integration.

Then *Settings > Devices & services > Add integration > 3D print calendar* and choose the printer (the printer device,
not the AMS). One printer per Home Assistant.

## Development

```
uvx --python 3.14 --with homeassistant==2026.11.3 --with pytest==9.2.0 --with tzdata pytest -q tests
```

The tracking rules (`tracker.py`, `snapshots.py`, `stats.py`) have no Home Assistant imports and are tested on
sequences modelled on a real Bambu Lab A1.

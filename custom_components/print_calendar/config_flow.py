"""Setup: choose the printer device of the Bambu Lab integration. It must have the print status entity."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import DeviceSelector, DeviceSelectorConfig

from .const import CONF_DEVICE_ID, DOMAIN, PRINTER_INTEGRATION
from .manager import printer_entities

SCHEMA = vol.Schema(
    {vol.Required(CONF_DEVICE_ID): DeviceSelector(DeviceSelectorConfig(integration=PRINTER_INTEGRATION))}
)


class PrintCalendarConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID]
            if "print_status" not in printer_entities(self.hass, device_id):
                errors[CONF_DEVICE_ID] = "not_a_printer"
            else:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()
                device = dr.async_get(self.hass).async_get(device_id)
                name = (device.name_by_user or device.name) if device else None
                return self.async_create_entry(title=name or "3D-Drucker", data={CONF_DEVICE_ID: device_id})
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

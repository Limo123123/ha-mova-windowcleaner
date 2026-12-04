"""Config flow for MOVA Window Cleaner via local Bluetooth."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.device_registry import format_mac

from .ble import SERVICE_UUID_ADV
from .const import CONF_ADDRESS, CONF_MODEL, CONF_NAME, DOMAIN


def _is_mova_winbot(info: BluetoothServiceInfoBleak) -> bool:
    name = (info.name or "").lower()
    if name.startswith("movabc-"):
        return True
    return SERVICE_UUID_ADV in [u.lower() for u in info.service_uuids]


class MovaWindowCleanerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a Bluetooth config flow for MOVA Window Cleaner."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered: dict[str, str] | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle discovery via Home Assistant Bluetooth / ESPHome BLE Proxy."""
        address = format_mac(discovery_info.address).upper()
        await self.async_set_unique_id(format_mac(address))
        self._abort_if_unique_id_configured()

        name = discovery_info.name or f"MOVA T1 Station ({address[-5:]})"
        self._discovered = {
            CONF_ADDRESS: address,
            CONF_NAME: name,
            CONF_MODEL: "mova.winbot.g2579a",
        }
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm Bluetooth discovery."""
        assert self._discovered is not None
        if user_input is not None:
            return self.async_create_entry(
                title=self._discovered[CONF_NAME],
                data=self._discovered,
            )

        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": self._discovered[CONF_NAME]},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup or picking from discovered connectable devices."""
        discovered_options: dict[str, str] = {}
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=True
        ):
            if _is_mova_winbot(info):
                addr = format_mac(info.address).upper()
                label = info.name or "MOVA T1 Station"
                discovered_options[addr] = f"{label} ({addr})"

        if user_input is not None:
            address = format_mac(str(user_input[CONF_ADDRESS])).upper()
            await self.async_set_unique_id(format_mac(address))
            self._abort_if_unique_id_configured()

            name = (
                user_input.get(CONF_NAME)
                or discovered_options.get(address)
                or f"MOVA T1 Station ({address[-5:]})"
            )
            return self.async_create_entry(
                title=str(name),
                data={
                    CONF_ADDRESS: address,
                    CONF_NAME: str(name),
                    CONF_MODEL: "mova.winbot.g2579a",
                },
            )

        if discovered_options:
            schema = vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(discovered_options),
                    vol.Optional(CONF_NAME, default="MOVA T1 Station"): str,
                }
            )
        else:
            schema = vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default="MOVA T1 Station"): str,
                }
            )

        return self.async_show_form(step_id="user", data_schema=schema)

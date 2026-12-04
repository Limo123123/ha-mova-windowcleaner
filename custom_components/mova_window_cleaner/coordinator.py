"""DataUpdateCoordinator for MOVA Window Cleaner over local BLE."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .ble import MovaBleClient, MovaBleError
from .const import (
    CONF_ADDRESS,
    CONF_MODEL,
    CONF_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .protocol import (
    ActionRef,
    PropertyRef,
    WindowCleanerProfile,
    WindowCleanerState,
    get_profile_for_model,
    parse_window_cleaner_state,
)

_LOGGER = logging.getLogger(__name__)


class MovaWindowCleanerCoordinator(DataUpdateCoordinator[WindowCleanerState]):
    """Coordinator managing local BLE polling and commands for a window cleaner."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.address: str = entry.data[CONF_ADDRESS]
        self.model: str = entry.data.get(CONF_MODEL, "mova.winbot.g2579a")
        self.device_name: str = entry.data.get(CONF_NAME, "MOVA T1 Station")
        self.profile: WindowCleanerProfile = get_profile_for_model(self.model)
        self._ble_lock = asyncio.Lock()

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{self.address}",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )

    def _get_ble_device(self) -> Any:
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise UpdateFailed(
                f"MOVA T1 Station ({self.address}) nicht über Bluetooth erreichbar"
            )
        return ble_device

    async def _async_update_data(self) -> WindowCleanerState:
        """Connect over BLE (or ESPHome proxy), read mapped properties, and disconnect."""
        async with self._ble_lock:
            ble_device = self._get_ble_device()
            mapped = self.profile.mapped_properties()
            pairs = [(prop.siid, prop.piid) for prop in mapped]
            try:
                async with MovaBleClient(ble_device) as client:
                    prop_results = (
                        await client.async_get_properties(pairs) if pairs else []
                    )
            except (MovaBleError, TimeoutError, OSError) as err:
                raise UpdateFailed(
                    f"BLE-Abfrage für {self.address} fehlgeschlagen: {err}"
                ) from err
            except Exception as err:
                raise UpdateFailed(
                    f"BLE-Verbindungsfehler für {self.address}: {err}"
                ) from err

            return parse_window_cleaner_state(
                {"model": self.model, "online": True},
                prop_results,
                self.profile,
            )

    async def _async_set_mapped_property(
        self, prop: PropertyRef | None, value: Any, label: str
    ) -> None:
        if prop is None:
            raise HomeAssistantError(
                f"{label} ist im Profil '{self.profile.name}' noch nicht gemappt."
            )
        async with self._ble_lock:
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                raise HomeAssistantError(
                    f"MOVA T1 Station ({self.address}) nicht über Bluetooth erreichbar."
                )
            try:
                async with MovaBleClient(ble_device) as client:
                    res = await client.async_set_property(
                        prop.siid, prop.piid, value
                    )
            except Exception as err:
                raise HomeAssistantError(
                    f"BLE-Befehl '{label}' fehlgeschlagen: {err}"
                ) from err

            code = res.get("code")
            if isinstance(code, int) and code != 0:
                raise HomeAssistantError(
                    f"Gerät lehnte '{label}' ab (Code {code})."
                )
        await self.async_request_refresh()

    async def _async_call_mapped_action(
        self, action: ActionRef | None, label: str
    ) -> None:
        if action is None:
            raise HomeAssistantError(
                f"{label} ist im Profil '{self.profile.name}' noch nicht gemappt. "
                "Dafür muss einmalig ein Start/Pause/Stopp-Befehl mitgeschnitten werden."
            )
        async with self._ble_lock:
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                raise HomeAssistantError(
                    f"MOVA T1 Station ({self.address}) nicht über Bluetooth erreichbar."
                )
            try:
                async with MovaBleClient(ble_device) as client:
                    res = await client.async_call_action(action.siid, action.aiid)
            except Exception as err:
                raise HomeAssistantError(
                    f"BLE-Aktion '{label}' fehlgeschlagen: {err}"
                ) from err

            code = res.get("code")
            if isinstance(code, int) and code != 0:
                raise HomeAssistantError(
                    f"Gerät lehnte '{label}' ab (Code {code})."
                )
        await self.async_request_refresh()

    async def async_start(self) -> None:
        """Start window cleaning."""
        await self._async_call_mapped_action(self.profile.start, "Start")

    async def async_pause(self) -> None:
        """Pause window cleaning."""
        await self._async_call_mapped_action(self.profile.pause, "Pause")

    async def async_stop(self) -> None:
        """Stop window cleaning."""
        await self._async_call_mapped_action(self.profile.stop, "Stopp")

    async def async_return_to_base(self) -> None:
        """Return robot to base / edge position."""
        await self._async_call_mapped_action(
            self.profile.return_to_base, "Zur Station"
        )

    async def async_set_warm_water(self, enabled: bool) -> None:
        """Enable or disable warm water heating."""
        await self._async_set_mapped_property(
            self.profile.warm_water, int(enabled), "Warmwasser"
        )

    async def async_set_auto_spray(self, enabled: bool) -> None:
        """Enable or disable automatic spraying."""
        await self._async_set_mapped_property(
            self.profile.auto_spray, int(enabled), "Auto-Sprühen"
        )

    async def async_set_cleaning_mode(self, mode: str) -> None:
        """Set cleaning mode by logical name."""
        raw = self.profile.reverse_cleaning_mode(mode)
        if raw is None or self.profile.cleaning_mode is None:
            raise HomeAssistantError(
                f"Reinigungsmodus '{mode}' ist im Profil '{self.profile.name}' nicht gemappt."
            )
        await self._async_set_mapped_property(
            self.profile.cleaning_mode, raw, "Reinigungsmodus"
        )

    async def async_set_cleaning_intensity(self, intensity: str) -> None:
        """Set cleaning intensity ('deep' or 'quick')."""
        raw = self.profile.reverse_cleaning_intensity(intensity)
        if raw is None or self.profile.cleaning_intensity is None:
            raise HomeAssistantError(
                f"Reinigungsintensität '{intensity}' ist im Profil '{self.profile.name}' nicht gemappt."
            )
        await self._async_set_mapped_property(
            self.profile.cleaning_intensity, raw, "Reinigungsintensität"
        )

    async def async_set_spray_mode(self, mode: str) -> None:
        """Set spray mode by logical name."""
        raw = self.profile.reverse_spray_mode(mode)
        if raw is None or self.profile.spray_mode is None:
            raise HomeAssistantError(
                f"Sprühmodus '{mode}' ist im Profil '{self.profile.name}' nicht gemappt."
            )
        await self._async_set_mapped_property(
            self.profile.spray_mode, raw, "Sprühmodus"
        )

    async def async_set_cleaning_passes(self, passes: int) -> None:
        """Set number of cleaning passes (1-3)."""
        await self._async_set_mapped_property(
            self.profile.cleaning_passes, int(passes), "Reinigungsdurchgänge"
        )

    async def async_set_volume(self, volume: int) -> None:
        """Set voice prompt volume (0-100)."""
        await self._async_set_mapped_property(
            self.profile.volume, int(volume), "Lautstärke"
        )

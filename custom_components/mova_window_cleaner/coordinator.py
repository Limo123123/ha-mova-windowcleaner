"""DataUpdateCoordinator for MOVA Window Cleaner over local BLE."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .ble import MovaBleClient, MovaBleError
from .const import (
    BLE_IDLE_DISCONNECT_SECONDS,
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
        self._client: MovaBleClient | None = None
        self._disconnect_handle: asyncio.TimerHandle | None = None
        self._unsub_unavailable: Callable[[], None] | None = None
        self._unsub_adv: Callable[[], None] | None = None

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{self.address}",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )

    def _cancel_idle_disconnect(self) -> None:
        if self._disconnect_handle is not None:
            self._disconnect_handle.cancel()
            self._disconnect_handle = None

    def _schedule_idle_disconnect(self) -> None:
        self._cancel_idle_disconnect()
        self._disconnect_handle = self.hass.loop.call_later(
            BLE_IDLE_DISCONNECT_SECONDS,
            lambda: self.hass.async_create_task(self._async_idle_disconnect()),
        )

    async def _async_idle_disconnect(self) -> None:
        async with self._ble_lock:
            self._disconnect_handle = None
            await self._async_drop_client_locked()

    async def _async_drop_client_locked(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                await client.async_disconnect()
            except Exception:
                pass

    def async_set_initial_offline_state(self) -> None:
        """Populate an immediate offline state so HA startup never blocks on BLE."""
        if self.data is None:
            self.async_set_updated_data(
                WindowCleanerState(
                    online=False,
                    model=self.model,
                    status="offline",
                )
            )

    async def async_refresh_if_present(self) -> None:
        """Run initial BLE poll in the background only if the device is advertising."""
        if bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        ) is not None:
            await self.async_request_refresh()

    def async_start_bluetooth_tracking(self) -> None:
        """Track passive BLE advertisements and unavailability without polling."""
        if self._unsub_unavailable is None:
            self._unsub_unavailable = bluetooth.async_track_unavailable(
                self.hass,
                self._handle_unavailable,
                self.address,
                connectable=True,
            )
        if self._unsub_adv is None:
            self._unsub_adv = bluetooth.async_register_callback(
                self.hass,
                self._handle_advertisement,
                BluetoothCallbackMatcher(address=self.address),
                BluetoothScanningMode.PASSIVE,
            )

    def _handle_unavailable(self, _service_info: BluetoothServiceInfoBleak) -> None:
        """Mark device offline as soon as HA Bluetooth stops seeing advertisements."""
        if self._client is not None and self._client.is_connected:
            return
        if self.data is not None and self.data.online:
            self.async_set_updated_data(
                replace(self.data, online=False, status="offline")
            )

    def _handle_advertisement(
        self,
        _service_info: BluetoothServiceInfoBleak,
        _change: BluetoothChange,
    ) -> None:
        """Refresh once when the robot wakes up and starts advertising again."""
        if (
            self.data is not None
            and not self.data.online
            and not self._ble_lock.locked()
        ):
            self.hass.async_create_task(self.async_request_refresh())

    async def async_shutdown(self) -> None:
        """Cancel timers, unsubscribe BLE callbacks, and disconnect on unload."""
        if self._unsub_unavailable is not None:
            self._unsub_unavailable()
            self._unsub_unavailable = None
        if self._unsub_adv is not None:
            self._unsub_adv()
            self._unsub_adv = None
        self._cancel_idle_disconnect()
        async with self._ble_lock:
            await self._async_drop_client_locked()

    async def _async_ensure_connected_locked(self) -> MovaBleClient:
        self._cancel_idle_disconnect()
        if self._client is not None and self._client.is_connected:
            return self._client

        await self._async_drop_client_locked()
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise MovaBleError(
                f"MOVA T1 Station ({self.address}) nicht über Bluetooth erreichbar"
            )
        client = MovaBleClient(ble_device)
        await client.async_connect(subscribe_telemetry=False)
        self._client = client
        return client

    async def _async_read_state_locked(self) -> WindowCleanerState:
        client = await self._async_ensure_connected_locked()
        mapped = self.profile.mapped_properties()
        pairs = [(prop.siid, prop.piid) for prop in mapped]
        prop_results = (
            await client.async_get_properties(pairs) if pairs else []
        )
        self._schedule_idle_disconnect()
        return parse_window_cleaner_state(
            {"model": self.model, "online": True},
            prop_results,
            self.profile,
        )

    async def _async_update_data(self) -> WindowCleanerState:
        """Read mapped properties over BLE, reusing/keeping the link briefly."""
        async with self._ble_lock:
            try:
                return await self._async_read_state_locked()
            except Exception as err:
                await self._async_drop_client_locked()
                _LOGGER.debug(
                    "MOVA T1 Station (%s) aktuell nicht erreichbar: %s",
                    self.address,
                    err,
                )
                if self.data is not None:
                    return replace(self.data, online=False, status="offline")
                return WindowCleanerState(
                    online=False,
                    model=self.model,
                    status="offline",
                )

    async def _async_set_mapped_property(
        self, prop: PropertyRef | None, value: Any, label: str
    ) -> None:
        if prop is None:
            raise HomeAssistantError(
                f"{label} ist im Profil '{self.profile.name}' noch nicht gemappt."
            )
        async with self._ble_lock:
            try:
                client = await self._async_ensure_connected_locked()
                res = await client.async_set_property(
                    prop.siid, prop.piid, value
                )
            except Exception as err:
                await self._async_drop_client_locked()
                raise HomeAssistantError(
                    f"BLE-Befehl '{label}' fehlgeschlagen: {err}"
                ) from err

            code = res.get("code")
            if isinstance(code, int) and code != 0:
                self._schedule_idle_disconnect()
                raise HomeAssistantError(
                    f"Gerät lehnte '{label}' ab (Code {code})."
                )

            try:
                state = await self._async_read_state_locked()
            except Exception:
                self._schedule_idle_disconnect()
            else:
                self.async_set_updated_data(state)

    async def _async_call_mapped_action(
        self, action: ActionRef | None, label: str
    ) -> None:
        if action is None:
            raise HomeAssistantError(
                f"{label} ist im Profil '{self.profile.name}' noch nicht gemappt. "
                "Dafür muss einmalig ein Start/Pause/Stopp-Befehl mitgeschnitten werden."
            )
        async with self._ble_lock:
            try:
                client = await self._async_ensure_connected_locked()
                res = await client.async_call_action(action.siid, action.aiid)
            except Exception as err:
                await self._async_drop_client_locked()
                raise HomeAssistantError(
                    f"BLE-Aktion '{label}' fehlgeschlagen: {err}"
                ) from err

            code = res.get("code")
            if isinstance(code, int) and code != 0:
                self._schedule_idle_disconnect()
                raise HomeAssistantError(
                    f"Gerät lehnte '{label}' ab (Code {code})."
                )

            try:
                state = await self._async_read_state_locked()
            except Exception:
                self._schedule_idle_disconnect()
            else:
                self.async_set_updated_data(state)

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

    async def async_manual_spray(
        self, nozzle: int, *, duration: float = 2.0
    ) -> None:
        """Trigger manual spray on front (1), rear (2), or both (3) nozzles."""
        prop = self.profile.manual_spray
        if prop is None:
            raise HomeAssistantError(
                f"Manuelles Sprühen ist im Profil '{self.profile.name}' nicht gemappt."
            )
        async with self._ble_lock:
            try:
                client = await self._async_ensure_connected_locked()
                res = await client.async_set_property(
                    prop.siid, prop.piid, nozzle
                )
                code = res.get("code")
                if isinstance(code, int) and code != 0:
                    self._schedule_idle_disconnect()
                    raise HomeAssistantError(
                        f"Gerät lehnte manuelles Sprühen ab (Code {code})."
                    )
                await asyncio.sleep(duration)
                await client.async_set_property(prop.siid, prop.piid, 0)
            except HomeAssistantError:
                raise
            except Exception as err:
                await self._async_drop_client_locked()
                raise HomeAssistantError(
                    f"Manuelles Sprühen fehlgeschlagen: {err}"
                ) from err
            self._schedule_idle_disconnect()

    async def async_spray_front(self) -> None:
        """Trigger manual spray on front nozzle."""
        await self.async_manual_spray(1)

    async def async_spray_rear(self) -> None:
        """Trigger manual spray on rear nozzle."""
        await self.async_manual_spray(2)

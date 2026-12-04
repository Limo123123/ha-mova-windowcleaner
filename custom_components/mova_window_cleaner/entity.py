"""Base entity for MOVA Window Cleaner."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MovaWindowCleanerCoordinator


class MovaWindowCleanerEntity(
    CoordinatorEntity[MovaWindowCleanerCoordinator]
):
    """Base entity shared across MOVA Window Cleaner platforms."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: MovaWindowCleanerCoordinator, key: str
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_{key}"

    @property
    def device_info(self) -> DeviceInfo:
        """Return device metadata for the Home Assistant device registry."""
        state = self.coordinator.data
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.address)},
            connections={(CONNECTION_BLUETOOTH, self.coordinator.address)},
            name=self.coordinator.device_name,
            manufacturer="MOVA",
            model=(
                state.model
                if state and state.model
                else self.coordinator.model or "mova.winbot.g2579a"
            ),
            sw_version=state.firmware if state else None,
            serial_number=state.serial_number if state else None,
        )

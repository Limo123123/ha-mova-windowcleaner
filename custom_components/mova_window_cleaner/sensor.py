"""Sensor platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity
from .protocol import WindowCleanerState


@dataclass(frozen=True, kw_only=True)
class MovaSensorDescription(SensorEntityDescription):
    """Describe a MOVA window cleaner sensor."""

    value_fn: Callable[[WindowCleanerState], Any]
    required_prop: str | None = None


SENSOR_DESCRIPTIONS: tuple[MovaSensorDescription, ...] = (
    MovaSensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda state: state.battery,
        required_prop="battery",
    ),
    MovaSensorDescription(
        key="status",
        translation_key="status",
        icon="mdi:robot",
        value_fn=lambda state: state.status,
        required_prop="status",
    ),
    MovaSensorDescription(
        key="cleaning_mode",
        translation_key="cleaning_mode",
        icon="mdi:window-closed-variant",
        value_fn=lambda state: state.cleaning_mode,
        required_prop="cleaning_mode",
    ),
    MovaSensorDescription(
        key="spray_mode",
        translation_key="spray_mode",
        icon="mdi:spray",
        value_fn=lambda state: state.spray_mode,
        required_prop="spray_mode",
    ),
    MovaSensorDescription(
        key="error",
        translation_key="error",
        icon="mdi:alert-circle-outline",
        value_fn=lambda state: state.error_text,
        required_prop="error_code",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerSensor(coordinator, description)
        for description in SENSOR_DESCRIPTIONS
        if description.required_prop is None
        or getattr(coordinator.profile, description.required_prop) is not None
    )


class MovaWindowCleanerSensor(MovaWindowCleanerEntity, SensorEntity):
    """Sensor entity for MOVA Window Cleaner."""

    entity_description: MovaSensorDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Return the current sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

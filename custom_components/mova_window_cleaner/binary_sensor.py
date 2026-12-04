"""Binary sensor platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity
from .protocol import WindowCleanerState


@dataclass(frozen=True, kw_only=True)
class MovaBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a MOVA window cleaner binary sensor."""

    value_fn: Callable[[WindowCleanerState], bool | None]
    required_prop: str | None = None


BINARY_SENSOR_DESCRIPTIONS: tuple[MovaBinarySensorDescription, ...] = (
    MovaBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda state: state.online,
    ),
    MovaBinarySensorDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda state: state.charging,
        required_prop="charging",
    ),
    MovaBinarySensorDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda state: (
            None if state.error_code is None else state.error_code != 0
        ),
        required_prop="error_code",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerBinarySensor(coordinator, description)
        for description in BINARY_SENSOR_DESCRIPTIONS
        if description.required_prop is None
        or getattr(coordinator.profile, description.required_prop) is not None
    )


class MovaWindowCleanerBinarySensor(
    MovaWindowCleanerEntity, BinarySensorEntity
):
    """Binary sensor entity for MOVA Window Cleaner."""

    entity_description: MovaBinarySensorDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return whether the binary sensor is active."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

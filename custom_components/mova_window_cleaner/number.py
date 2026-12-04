"""Number platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity
from .protocol import WindowCleanerState


@dataclass(frozen=True, kw_only=True)
class MovaNumberDescription(NumberEntityDescription):
    """Describe a MOVA window cleaner number entity."""

    value_fn: Callable[[WindowCleanerState], int | None]
    set_fn: Callable[[MovaWindowCleanerCoordinator, int], Awaitable[None]]
    required_prop: str


NUMBER_DESCRIPTIONS: tuple[MovaNumberDescription, ...] = (
    MovaNumberDescription(
        key="cleaning_passes",
        translation_key="cleaning_passes",
        icon="mdi:repeat",
        native_min_value=1,
        native_max_value=3,
        native_step=1,
        mode=NumberMode.BOX,
        value_fn=lambda state: state.cleaning_passes,
        set_fn=lambda coord, val: coord.async_set_cleaning_passes(val),
        required_prop="cleaning_passes",
    ),
    MovaNumberDescription(
        key="volume",
        translation_key="volume",
        icon="mdi:volume-high",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda state: state.volume,
        set_fn=lambda coord, val: coord.async_set_volume(val),
        required_prop="volume",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner number entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerNumber(coordinator, description)
        for description in NUMBER_DESCRIPTIONS
        if getattr(coordinator.profile, description.required_prop) is not None
    )


class MovaWindowCleanerNumber(MovaWindowCleanerEntity, NumberEntity):
    """Number entity for MOVA Window Cleaner settings."""

    entity_description: MovaNumberDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaNumberDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """Return the current numeric value."""
        if self.coordinator.data is None:
            return None
        val = self.entity_description.value_fn(self.coordinator.data)
        return float(val) if val is not None else None

    async def async_set_native_value(self, value: float) -> None:
        """Update the numeric setting."""
        await self.entity_description.set_fn(self.coordinator, int(round(value)))

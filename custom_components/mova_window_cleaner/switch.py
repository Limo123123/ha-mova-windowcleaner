"""Switch platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity
from .protocol import WindowCleanerState


@dataclass(frozen=True, kw_only=True)
class MovaSwitchDescription(SwitchEntityDescription):
    """Describe a MOVA window cleaner switch."""

    value_fn: Callable[[WindowCleanerState], bool | None]
    set_fn: Callable[[MovaWindowCleanerCoordinator, bool], Awaitable[None]]
    required_prop: str


SWITCH_DESCRIPTIONS: tuple[MovaSwitchDescription, ...] = (
    MovaSwitchDescription(
        key="warm_water",
        translation_key="warm_water",
        icon="mdi:water-thermometer",
        value_fn=lambda state: state.warm_water,
        set_fn=lambda coord, val: coord.async_set_warm_water(val),
        required_prop="warm_water",
    ),
    MovaSwitchDescription(
        key="auto_spray",
        translation_key="auto_spray",
        icon="mdi:spray-bottle",
        value_fn=lambda state: state.auto_spray,
        set_fn=lambda coord, val: coord.async_set_auto_spray(val),
        required_prop="auto_spray",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner switches."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerSwitch(coordinator, description)
        for description in SWITCH_DESCRIPTIONS
        if getattr(coordinator.profile, description.required_prop) is not None
    )


class MovaWindowCleanerSwitch(MovaWindowCleanerEntity, SwitchEntity):
    """Switch entity for MOVA Window Cleaner settings."""

    entity_description: MovaSwitchDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaSwitchDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return whether the switch is enabled."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the feature on."""
        await self.entity_description.set_fn(self.coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the feature off."""
        await self.entity_description.set_fn(self.coordinator, False)

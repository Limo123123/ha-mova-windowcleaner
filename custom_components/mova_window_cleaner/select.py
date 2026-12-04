"""Select platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity
from .protocol import WindowCleanerProfile, WindowCleanerState


@dataclass(frozen=True, kw_only=True)
class MovaSelectDescription(SelectEntityDescription):
    """Describe a MOVA window cleaner select entity."""

    options_fn: Callable[[WindowCleanerProfile], list[str]]
    value_fn: Callable[[WindowCleanerState], str | None]
    select_fn: Callable[[MovaWindowCleanerCoordinator, str], Awaitable[None]]
    required_prop: str


SELECT_DESCRIPTIONS: tuple[MovaSelectDescription, ...] = (
    MovaSelectDescription(
        key="cleaning_mode",
        translation_key="cleaning_mode",
        icon="mdi:window-closed-variant",
        options_fn=lambda profile: list(profile.cleaning_modes),
        value_fn=lambda state: state.cleaning_mode,
        select_fn=lambda coord, option: coord.async_set_cleaning_mode(option),
        required_prop="cleaning_mode",
    ),
    MovaSelectDescription(
        key="cleaning_intensity",
        translation_key="cleaning_intensity",
        icon="mdi:gauge",
        options_fn=lambda profile: list(profile.cleaning_intensities),
        value_fn=lambda state: state.cleaning_intensity,
        select_fn=lambda coord, option: coord.async_set_cleaning_intensity(option),
        required_prop="cleaning_intensity",
    ),
    MovaSelectDescription(
        key="spray_mode",
        translation_key="spray_mode",
        icon="mdi:spray",
        options_fn=lambda profile: list(profile.spray_modes),
        value_fn=lambda state: state.spray_mode,
        select_fn=lambda coord, option: coord.async_set_spray_mode(option),
        required_prop="spray_mode",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner select entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerSelect(coordinator, description)
        for description in SELECT_DESCRIPTIONS
        if getattr(coordinator.profile, description.required_prop) is not None
    )


class MovaWindowCleanerSelect(MovaWindowCleanerEntity, SelectEntity):
    """Select entity for MOVA Window Cleaner modes."""

    entity_description: MovaSelectDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaSelectDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def options(self) -> list[str]:
        """Return selectable options."""
        return self.entity_description.options_fn(self.coordinator.profile)

    @property
    def current_option(self) -> str | None:
        """Return currently selected option."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        await self.entity_description.select_fn(self.coordinator, option)

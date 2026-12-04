"""Button platform for MOVA Window Cleaner."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MovaWindowCleanerConfigEntry
from .coordinator import MovaWindowCleanerCoordinator
from .entity import MovaWindowCleanerEntity


@dataclass(frozen=True, kw_only=True)
class MovaButtonDescription(ButtonEntityDescription):
    """Describe a MOVA window cleaner action button."""

    press_fn: Callable[[MovaWindowCleanerCoordinator], Awaitable[None]]
    required_action: str


BUTTON_DESCRIPTIONS: tuple[MovaButtonDescription, ...] = (
    MovaButtonDescription(
        key="start",
        translation_key="start",
        icon="mdi:play",
        press_fn=lambda coord: coord.async_start(),
        required_action="start",
    ),
    MovaButtonDescription(
        key="pause",
        translation_key="pause",
        icon="mdi:pause",
        press_fn=lambda coord: coord.async_pause(),
        required_action="pause",
    ),
    MovaButtonDescription(
        key="stop",
        translation_key="stop",
        icon="mdi:stop",
        press_fn=lambda coord: coord.async_stop(),
        required_action="stop",
    ),
    MovaButtonDescription(
        key="return_to_base",
        translation_key="return_to_base",
        icon="mdi:home-import-outline",
        press_fn=lambda coord: coord.async_return_to_base(),
        required_action="return_to_base",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MovaWindowCleanerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MOVA Window Cleaner buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        MovaWindowCleanerButton(coordinator, description)
        for description in BUTTON_DESCRIPTIONS
        if getattr(coordinator.profile, description.required_action) is not None
    )


class MovaWindowCleanerButton(MovaWindowCleanerEntity, ButtonEntity):
    """Button entity for MOVA Window Cleaner actions."""

    entity_description: MovaButtonDescription

    def __init__(
        self,
        coordinator: MovaWindowCleanerCoordinator,
        description: MovaButtonDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Handle button press."""
        await self.entity_description.press_fn(self.coordinator)

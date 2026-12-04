"""The MOVA Window Cleaner integration."""

from __future__ import annotations

from typing import TypeAlias

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import PLATFORMS
from .coordinator import MovaWindowCleanerCoordinator

MovaWindowCleanerConfigEntry: TypeAlias = ConfigEntry[
    MovaWindowCleanerCoordinator
]


async def async_setup_entry(
    hass: HomeAssistant, entry: MovaWindowCleanerConfigEntry
) -> bool:
    """Set up MOVA Window Cleaner from a config entry."""
    coordinator = MovaWindowCleanerCoordinator(hass, entry)
    coordinator.async_set_initial_offline_state()
    coordinator.async_start_bluetooth_tracking()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass,
        coordinator.async_refresh_if_present(),
        "mova_window_cleaner_initial_refresh",
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: MovaWindowCleanerConfigEntry
) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded

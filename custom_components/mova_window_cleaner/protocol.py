"""Protocol profiles and state parsing for MOVA window cleaning robots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PropertyRef:
    """Reference to a MIoT property (Service ID + Property ID)."""

    siid: int
    piid: int

    def to_query(self, did: str) -> dict[str, Any]:
        """Serialize as a get_properties item."""
        return {"did": str(did), "siid": self.siid, "piid": self.piid}


@dataclass(frozen=True)
class ActionRef:
    """Reference to a MIoT action (Service ID + Action ID)."""

    siid: int
    aiid: int


@dataclass(frozen=True)
class WindowCleanerProfile:
    """Device-specific MIoT property/action mapping for a window cleaner model."""

    name: str
    model_prefixes: tuple[str, ...] = ()

    # Telemetry properties
    status: PropertyRef | None = None
    battery: PropertyRef | None = None
    charging: PropertyRef | None = None
    error_code: PropertyRef | None = None
    cleaning_mode: PropertyRef | None = None
    cleaning_intensity: PropertyRef | None = None
    cleaning_passes: PropertyRef | None = None
    spray_mode: PropertyRef | None = None
    manual_spray: PropertyRef | None = None
    warm_water: PropertyRef | None = None
    auto_spray: PropertyRef | None = None
    water_level: PropertyRef | None = None
    cleaning_progress: PropertyRef | None = None
    cleaning_time: PropertyRef | None = None
    volume: PropertyRef | None = None
    language: PropertyRef | None = None
    firmware_prop: PropertyRef | None = None
    serial_number: PropertyRef | None = None

    # Value lookup tables (raw device value -> normalized HA value)
    status_map: dict[int, str] = field(default_factory=dict)
    cleaning_mode_map: dict[int, str] = field(default_factory=dict)
    cleaning_intensity_map: dict[int, str] = field(default_factory=dict)
    spray_mode_map: dict[int, str] = field(default_factory=dict)
    error_map: dict[int, str] = field(default_factory=dict)

    # Available logical options
    cleaning_modes: tuple[str, ...] = ("full", "edge", "zone")
    cleaning_intensities: tuple[str, ...] = ("deep", "quick")
    spray_modes: tuple[str, ...] = ("off", "standard", "multi_spray")

    # Actions
    start: ActionRef | None = None
    pause: ActionRef | None = None
    stop: ActionRef | None = None
    return_to_base: ActionRef | None = None

    def mapped_properties(self) -> list[PropertyRef]:
        """Return all non-None PropertyRef mappings deduplicated in order."""
        candidates = (
            self.status,
            self.battery,
            self.charging,
            self.error_code,
            self.cleaning_mode,
            self.cleaning_intensity,
            self.cleaning_passes,
            self.spray_mode,
            self.warm_water,
            self.auto_spray,
            self.water_level,
            self.cleaning_progress,
            self.cleaning_time,
            self.volume,
            self.language,
            self.firmware_prop,
            self.serial_number,
        )
        seen: set[tuple[int, int]] = set()
        result: list[PropertyRef] = []
        for prop in candidates:
            if prop is None:
                continue
            key = (prop.siid, prop.piid)
            if key not in seen:
                seen.add(key)
                result.append(prop)
        return result

    @staticmethod
    def _reverse_lookup(mapping: Mapping[int, str], target: str) -> int | None:
        for raw, name in mapping.items():
            if name == target:
                return raw
        return None

    def reverse_cleaning_mode(self, mode: str) -> int | None:
        """Look up raw integer value for a logical cleaning mode name."""
        return self._reverse_lookup(self.cleaning_mode_map, mode)

    def reverse_cleaning_intensity(self, intensity: str) -> int | None:
        """Look up raw integer value for a logical cleaning intensity name."""
        return self._reverse_lookup(self.cleaning_intensity_map, intensity)

    def reverse_spray_mode(self, mode: str) -> int | None:
        """Look up raw integer value for a logical spray mode name."""
        return self._reverse_lookup(self.spray_mode_map, mode)


MOVA_T1_STATION_PROFILE = WindowCleanerProfile(
    name="MOVA T1 Station (G2579)",
    model_prefixes=("mova.winbot.", "movabc-", "mova.window."),
    status=PropertyRef(2, 1),
    battery=PropertyRef(3, 1),
    charging=None,
    error_code=None,
    cleaning_mode=PropertyRef(4, 5),
    cleaning_intensity=PropertyRef(4, 27),
    cleaning_passes=PropertyRef(4, 30),
    spray_mode=PropertyRef(4, 40),
    manual_spray=PropertyRef(4, 37),
    warm_water=PropertyRef(4, 39),
    auto_spray=PropertyRef(4, 8),
    water_level=None,
    cleaning_progress=None,
    cleaning_time=None,
    volume=PropertyRef(5, 37),
    language=PropertyRef(5, 36),
    firmware_prop=PropertyRef(5, 1),
    serial_number=PropertyRef(1, 5),
    status_map={7: "standby"},
    cleaning_mode_map={1: "full", 2: "zone", 3: "edge"},
    cleaning_intensity_map={1: "deep", 2: "quick"},
    spray_mode_map={0: "standard", 1: "multi_spray"},
    error_map={},
    cleaning_modes=("full", "edge", "zone"),
    cleaning_intensities=("deep", "quick"),
    spray_modes=("standard", "multi_spray"),
    start=None,
    pause=None,
    stop=None,
    return_to_base=None,
)

DEFAULT_PROFILE = WindowCleanerProfile(name="Generic MOVA Window Cleaner")

PROFILES: tuple[WindowCleanerProfile, ...] = (MOVA_T1_STATION_PROFILE,)


def get_profile_for_model(model: str | None) -> WindowCleanerProfile:
    """Resolve the best matching profile for a device model or BLE name."""
    if model:
        lower = model.lower()
        for profile in PROFILES:
            if any(lower.startswith(prefix) for prefix in profile.model_prefixes):
                return profile
    return DEFAULT_PROFILE


@dataclass
class WindowCleanerState:
    """Parsed snapshot of a window cleaner device."""

    online: bool
    model: str
    firmware: str | None = None
    serial_number: str | None = None
    battery: int | None = None
    charging: bool | None = None
    status: str | None = None
    cleaning_mode: str | None = None
    cleaning_intensity: str | None = None
    cleaning_passes: int | None = None
    spray_mode: str | None = None
    warm_water: bool | None = None
    auto_spray: bool | None = None
    water_level: int | None = None
    cleaning_progress: int | None = None
    cleaning_time: int | None = None
    volume: int | None = None
    error_code: int | None = None
    error_text: str | None = None
    raw_properties: dict[tuple[int, int], Any] = field(default_factory=dict)
    raw_device_info: dict[str, Any] = field(default_factory=dict)


def _extract_online(device_info: Mapping[str, Any]) -> bool:
    online = device_info.get("online")
    if isinstance(online, bool):
        return online
    if isinstance(online, int):
        return online != 0
    return False


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value)


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return None


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def parse_window_cleaner_state(
    device_info: Mapping[str, Any] | None,
    prop_results: Sequence[Mapping[str, Any]] | None,
    profile: WindowCleanerProfile,
) -> WindowCleanerState:
    """Combine device metadata and raw MIoT property results into WindowCleanerState."""
    info = dict(device_info) if device_info else {}
    raw_props: dict[tuple[int, int], Any] = {}
    for item in prop_results or ():
        if item.get("code", 0) != 0:
            continue
        siid = item.get("siid")
        piid = item.get("piid")
        if isinstance(siid, int) and isinstance(piid, int) and "value" in item:
            raw_props[(siid, piid)] = item["value"]

    def get_val(ref: PropertyRef | None) -> Any:
        if ref is None:
            return None
        return raw_props.get((ref.siid, ref.piid))

    raw_status = get_val(profile.status)
    status: str | None = None
    if raw_status is not None:
        raw_status_int = _as_int(raw_status)
        if raw_status_int is not None:
            status = profile.status_map.get(raw_status_int, str(raw_status_int))
        else:
            status = str(raw_status)

    raw_clean_mode = _as_int(get_val(profile.cleaning_mode))
    cleaning_mode = (
        profile.cleaning_mode_map.get(raw_clean_mode, str(raw_clean_mode))
        if raw_clean_mode is not None
        else None
    )

    raw_intensity = _as_int(get_val(profile.cleaning_intensity))
    cleaning_intensity = (
        profile.cleaning_intensity_map.get(raw_intensity, str(raw_intensity))
        if raw_intensity is not None
        else None
    )

    raw_spray_mode = _as_int(get_val(profile.spray_mode))
    spray_mode = (
        profile.spray_mode_map.get(raw_spray_mode, str(raw_spray_mode))
        if raw_spray_mode is not None
        else None
    )

    error_code = _as_int(get_val(profile.error_code))
    error_text: str | None = None
    if error_code is not None:
        if error_code == 0:
            error_text = "none"
        else:
            error_text = profile.error_map.get(error_code, f"error_{error_code}")

    firmware = _as_str(info.get("ver")) or _as_str(get_val(profile.firmware_prop))
    serial_number = _as_str(get_val(profile.serial_number))

    return WindowCleanerState(
        online=_extract_online(info),
        model=str(info.get("model", "")),
        firmware=firmware,
        serial_number=serial_number,
        battery=_as_int(get_val(profile.battery)),
        charging=_as_bool(get_val(profile.charging)),
        status=status,
        cleaning_mode=cleaning_mode,
        cleaning_intensity=cleaning_intensity,
        cleaning_passes=_as_int(get_val(profile.cleaning_passes)),
        spray_mode=spray_mode,
        warm_water=_as_bool(get_val(profile.warm_water)),
        auto_spray=_as_bool(get_val(profile.auto_spray)),
        water_level=_as_int(get_val(profile.water_level)),
        cleaning_progress=_as_int(get_val(profile.cleaning_progress)),
        cleaning_time=_as_int(get_val(profile.cleaning_time)),
        volume=_as_int(get_val(profile.volume)),
        error_code=error_code,
        error_text=error_text,
        raw_properties=raw_props,
        raw_device_info=info,
    )

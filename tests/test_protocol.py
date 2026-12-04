"""Unit tests for window cleaner protocol profiles and state parsing."""

from __future__ import annotations

from custom_components.mova_window_cleaner.protocol import (
    DEFAULT_PROFILE,
    MOVA_T1_STATION_PROFILE,
    ActionRef,
    PropertyRef,
    WindowCleanerProfile,
    get_profile_for_model,
    parse_window_cleaner_state,
)


def test_profile_resolution() -> None:
    assert get_profile_for_model("mova.winbot.g2579a") is MOVA_T1_STATION_PROFILE
    assert get_profile_for_model("movabc-122974650-f5:80") is MOVA_T1_STATION_PROFILE
    assert get_profile_for_model("mova.window.g2579") is MOVA_T1_STATION_PROFILE
    assert get_profile_for_model("unknown.device.v1") is DEFAULT_PROFILE
    assert get_profile_for_model(None) is DEFAULT_PROFILE


def test_parse_state_with_real_t1_station_dump() -> None:
    state = parse_window_cleaner_state(
        {"model": "mova.winbot.g2579a", "online": True},
        [
            {"siid": 1, "piid": 5, "value": "G2579A671EW0050132", "code": 0},
            {"siid": 2, "piid": 1, "value": 7, "code": 0},
            {"siid": 3, "piid": 1, "value": 66, "code": 0},
            {"siid": 4, "piid": 5, "value": 1, "code": 0},
            {"siid": 4, "piid": 8, "value": 1, "code": 0},
            {"siid": 4, "piid": 27, "value": 2, "code": 0},
            {"siid": 4, "piid": 30, "value": 3, "code": 0},
            {"siid": 4, "piid": 39, "value": 1, "code": 0},
            {"siid": 4, "piid": 40, "value": 1, "code": 0},
            {"siid": 5, "piid": 1, "value": "1.0.0_1093", "code": 0},
            {"siid": 5, "piid": 37, "value": 48, "code": 0},
        ],
        MOVA_T1_STATION_PROFILE,
    )
    assert state.online is True
    assert state.model == "mova.winbot.g2579a"
    assert state.serial_number == "G2579A671EW0050132"
    assert state.firmware == "1.0.0_1093"
    assert state.status == "standby"
    assert state.battery == 66
    assert state.cleaning_mode == "full"
    assert state.cleaning_intensity == "quick"
    assert state.cleaning_passes == 3
    assert state.auto_spray is True
    assert state.warm_water is True
    assert state.spray_mode == "multi_spray"
    assert state.volume == 48
    assert MOVA_T1_STATION_PROFILE.reverse_cleaning_mode("edge") == 3
    assert MOVA_T1_STATION_PROFILE.reverse_cleaning_mode("zone") == 2
    assert MOVA_T1_STATION_PROFILE.reverse_cleaning_intensity("quick") == 2
    assert MOVA_T1_STATION_PROFILE.reverse_spray_mode("multi_spray") == 1


def test_parse_state_with_custom_mapped_profile() -> None:
    profile = WindowCleanerProfile(
        name="Custom T1 Test",
        model_prefixes=("mova.winbot.",),
        status=PropertyRef(2, 1),
        battery=PropertyRef(3, 1),
        charging=PropertyRef(3, 2),
        error_code=PropertyRef(2, 2),
        cleaning_mode=PropertyRef(4, 5),
        spray_mode=PropertyRef(2, 4),
        warm_water=PropertyRef(2, 5),
        auto_spray=PropertyRef(2, 6),
        status_map={1: "idle", 2: "cleaning"},
        cleaning_mode_map={1: "full", 2: "edge"},
        spray_mode_map={0: "off", 1: "standard", 2: "multi_spray"},
        error_map={5: "low_water"},
        start=ActionRef(2, 1),
    )

    state = parse_window_cleaner_state(
        {"model": "mova.winbot.g2579a", "online": 1, "ver": "2.1.0"},
        [
            {"siid": 2, "piid": 1, "code": 0, "value": 2},
            {"siid": 3, "piid": 1, "code": 0, "value": 87},
            {"siid": 3, "piid": 2, "code": 0, "value": 0},
            {"siid": 2, "piid": 2, "code": 0, "value": 5},
            {"siid": 4, "piid": 5, "code": 0, "value": 2},
            {"siid": 2, "piid": 4, "code": 0, "value": 2},
            {"siid": 2, "piid": 5, "code": 0, "value": True},
            {"siid": 2, "piid": 6, "code": 0, "value": 1},
            {"siid": 9, "piid": 9, "code": -4001, "value": 999},
        ],
        profile,
    )

    assert state.online is True
    assert state.battery == 87
    assert state.charging is False
    assert state.status == "cleaning"
    assert state.error_code == 5
    assert state.error_text == "low_water"
    assert state.cleaning_mode == "edge"
    assert state.spray_mode == "multi_spray"
    assert state.warm_water is True
    assert state.auto_spray is True
    assert (9, 9) not in state.raw_properties

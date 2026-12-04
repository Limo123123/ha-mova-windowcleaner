"""Unit tests for MOVAhome/Dreamehome standalone cloud client."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from custom_components.mova_window_cleaner.cloud import (
    MAX_CLOUD_RESPONSE_BYTES,
    MovaApiError,
    MovaAuthError,
    MovaCloudClient,
    MovaConnectionError,
    build_cloud_headers,
    build_login_data,
    build_rpc_params,
    build_rpc_path,
    decode_cloud_strings,
)


class _FakeResponseContent:
    def __init__(self, raw: bytes, chunk_size: int = 16) -> None:
        self._raw = raw
        self._chunk_size = chunk_size

    async def iter_chunked(self, n: int):
        step = min(self._chunk_size, n) if n > 0 else self._chunk_size
        for offset in range(0, len(self._raw), step):
            yield self._raw[offset : offset + step]


class _FakeResponse:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self.headers = {"Content-Type": "application/json"}
        raw = (
            payload.encode("utf-8")
            if isinstance(payload, str)
            else json.dumps(payload).encode("utf-8")
        )
        self.content = _FakeResponseContent(raw)

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self.closed = False
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self._responses:
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")
        return self._responses.pop(0)


def test_decode_cloud_strings_mova_and_dreame() -> None:
    mova = decode_cloud_strings("mova")
    dreame = decode_cloud_strings("dreame")
    assert mova[0] == ".iot.mova-tech.com"
    assert dreame[0] == ".iot.dreame.tech"
    assert mova[17] == "/dreame-auth/oauth/token"
    assert mova[38] == "sendCommand"

    with pytest.raises(MovaAuthError):
        decode_cloud_strings("invalid")


def test_build_login_data_and_headers() -> None:
    strings = decode_cloud_strings("mova")
    headers = build_cloud_headers(strings, "eu")
    assert headers["User-Agent"].startswith("Mova_Smarthome/")
    assert headers["Tenant-Id"] == "000002"
    assert "Dreame-Rlc" not in headers

    cn_headers = build_cloud_headers(strings, "cn")
    assert cn_headers["Dreame-Rlc"] == strings[4]

    expected_hash = hashlib.md5(f"secret{strings[2]}".encode("utf-8")).hexdigest()
    body = build_login_data(strings, "user@example.com", "secret")
    assert "user%40example.com" in body
    assert expected_hash in body

    refresh_body = build_login_data(strings, None, None, "ref-123")
    assert "refresh_token=ref-123" in refresh_body


def test_build_rpc_path_and_params() -> None:
    strings = decode_cloud_strings("mova")
    assert (
        build_rpc_path(strings, "eu-iot.mova-tech.com")
        == "/dreame-iot-com-eu-iot/device/sendCommand"
    )
    assert build_rpc_path(strings, None) == "/dreame-iot-com/device/sendCommand"

    params = build_rpc_params("12345", 7, "get_properties", [{"siid": 2, "piid": 1}])
    assert params == {
        "did": "12345",
        "id": 7,
        "data": {
            "did": "12345",
            "id": 7,
            "method": "get_properties",
            "params": [{"siid": 2, "piid": 1}],
        },
    }


async def test_client_login_and_get_devices() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                {
                    "access_token": "tok-1",
                    "refresh_token": "ref-1",
                    "expires_in": 3600,
                    "tenant_id": "000002",
                    "region": "eu",
                    "uid": 999,
                },
            ),
            _FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "page": {
                            "records": [
                                {"did": "111", "model": "mova.window.g2579"}
                            ]
                        }
                    },
                },
            ),
        ]
    )
    client = MovaCloudClient(
        session,  # type: ignore[arg-type]
        username="user@example.com",
        password="secret",
        country="eu",
        account_type="mova",
    )
    devices = await client.async_get_devices()
    assert devices == [{"did": "111", "model": "mova.window.g2579"}]
    assert client.user_id == "999"
    assert client.region == "eu"
    assert session.calls[0]["url"] == "https://eu.iot.mova-tech.com:13267/dreame-auth/oauth/token"
    assert session.calls[1]["headers"]["Dreame-Auth"] == "tok-1"


async def test_client_get_properties_reauthenticates_once_on_401() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                {"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": 3600},
            ),
            _FakeResponse(401, {}),
            _FakeResponse(
                200,
                {"access_token": "tok-2", "refresh_token": "ref-2", "expires_in": 3600},
            ),
            _FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "result": [{"did": "111", "siid": 2, "piid": 1, "code": 0, "value": 88}]
                    },
                },
            ),
        ]
    )
    client = MovaCloudClient(
        session,  # type: ignore[arg-type]
        username="user@example.com",
        password="secret",
    )
    props = await client.async_get_properties(
        "111", "eu-iot.mova-tech.com", [{"did": "111", "siid": 2, "piid": 1}]
    )
    assert props == [{"did": "111", "siid": 2, "piid": 1, "code": 0, "value": 88}]
    assert session.calls[3]["headers"]["Dreame-Auth"] == "tok-2"


async def test_client_action_never_replays_and_raises_on_api_error() -> None:
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                {"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": 3600},
            ),
            _FakeResponse(200, {"code": 1002}),
        ]
    )
    client = MovaCloudClient(
        session,  # type: ignore[arg-type]
        username="user@example.com",
        password="secret",
    )
    with pytest.raises(MovaApiError) as exc_info:
        await client.async_call_action("111", "eu-iot.mova-tech.com", 2, 1)
    assert exc_info.value.code == 1002
    assert len(session.calls) == 2


async def test_client_reads_large_multichunk_and_enforces_size_limit() -> None:
    large_records = [
        {"did": str(i), "model": "mova.window.g2579", "note": "x" * 200}
        for i in range(60)
    ]
    oversized = "{" + '"pad":"' + ("a" * (MAX_CLOUD_RESPONSE_BYTES + 10)) + '"}'
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                {"access_token": "tok-1", "refresh_token": "ref-1", "expires_in": 3600},
            ),
            _FakeResponse(
                200,
                {"code": 0, "data": {"page": {"records": large_records}}},
            ),
            _FakeResponse(200, oversized),
        ]
    )
    client = MovaCloudClient(
        session,  # type: ignore[arg-type]
        username="user@example.com",
        password="secret",
    )
    devices = await client.async_get_devices()
    assert len(devices) == 60

    with pytest.raises(MovaConnectionError, match="exceeded size limit"):
        await client.async_get_devices()

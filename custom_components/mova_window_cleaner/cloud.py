"""Standalone async cloud client for MOVAhome / Dreamehome."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
import time
import zlib
from collections.abc import Mapping, Sequence
from typing import Any, Literal
from urllib.parse import quote, urlencode

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import ACCOUNT_TYPE_DREAME, ACCOUNT_TYPE_MOVA, DREAME_STRINGS, MOVA_STRINGS

DEVICE_INFO_PATH = "/dreame-user-iot/iotuserbind/device/info"
DEVICE_LIST_PATH = "/dreame-user-iot/iotuserbind/device/listV2"
APP_PLUGIN_PATH = "/dreame-product/upgrades/appplugin"

MetadataKind = Literal["features", "otc", "firmware"]
DEVICE_METADATA_PATHS: dict[MetadataKind, str] = {
    "features": "/dreame-user-iot/iotuserbind/queryDevicePermit",
    "otc": "/dreame-user-iot/iotstatus/devOTCInfo",
    "firmware": "/dreame-user-iot/iotuserbind/checkDeviceVersion",
}

MAX_CLOUD_RESPONSE_BYTES = 1024 * 1024


class MovaCloudError(Exception):
    """Base exception for MOVA/Dreame cloud errors."""


class MovaAuthError(MovaCloudError):
    """Authentication or credential error."""


class MovaConnectionError(MovaCloudError):
    """Network, timeout, or invalid server response error."""


class MovaApiError(MovaCloudError):
    """Cloud API returned a non-zero business error code."""

    def __init__(self, code: int, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or f"Cloud API error code {code}")


def decode_cloud_strings(account_type: str) -> tuple[str, ...]:
    """Decode account-specific protocol strings for MOVA or Dreame."""
    if account_type not in (ACCOUNT_TYPE_MOVA, ACCOUNT_TYPE_DREAME):
        raise MovaAuthError(f"Unsupported account type: {account_type}")
    encoded = MOVA_STRINGS if account_type == ACCOUNT_TYPE_MOVA else DREAME_STRINGS
    values = json.loads(
        zlib.decompress(base64.b64decode(encoded), zlib.MAX_WBITS | 32)
    )
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("Invalid cloud protocol constants")
    return tuple(values)


def build_cloud_headers(
    strings: Sequence[str],
    country: str | None,
    tenant: str | None = None,
) -> dict[str, str]:
    """Build shared HTTP headers for MOVA/Dreame cloud endpoints."""
    headers = {
        "Accept": "*/*",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept-Language": "en-US;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        strings[47]: strings[3],
        strings[49]: strings[5],
        strings[50]: tenant or strings[6],
    }
    if country == "cn":
        headers[strings[48]] = strings[4]
    return headers


def build_login_data(
    strings: Sequence[str],
    username: str | None,
    password: str | None,
    refresh_token: str | None = None,
) -> str:
    """Build URL-encoded OAuth login or refresh-token payload."""
    if refresh_token:
        return f"{strings[12]}{strings[13]}{quote(refresh_token, safe='')}"
    if username is None or password is None:
        raise MovaAuthError("Cloud login credentials are missing")
    digest = hashlib.md5((password + strings[2]).encode("utf-8")).hexdigest()
    return (
        f"{strings[12]}{strings[14]}{quote(username, safe='')}"
        f"{strings[15]}{digest}{strings[16]}"
    )


def build_rpc_path(strings: Sequence[str], host: str | None) -> str:
    """Build the device RPC endpoint path, preserving vendor host prefix."""
    suffix = f"-{host.split('.')[0]}" if host else ""
    return f"/{strings[37]}{suffix}/{strings[27]}/{strings[38]}"


def build_rpc_params(
    did: str,
    request_id: int,
    method: str,
    params: object,
) -> dict[str, object]:
    """Build the nested device RPC payload envelope."""
    return {
        "did": str(did),
        "id": request_id,
        "data": {
            "did": str(did),
            "id": request_id,
            "method": method,
            "params": params,
        },
    }


class MovaCloudClient:
    """Async HTTP cloud client for MOVAhome and Dreamehome accounts."""

    def __init__(
        self,
        session: ClientSession,
        *,
        username: str,
        password: str,
        country: str = "eu",
        account_type: str = ACCOUNT_TYPE_MOVA,
    ) -> None:
        country = country.lower()
        if re.fullmatch(r"[a-z]{2}", country) is None:
            raise MovaAuthError("Invalid cloud country code")
        self._session = session
        self._strings = decode_cloud_strings(account_type)
        self._account_type = account_type
        self._username = username
        self._password = password
        self._country = country
        self._token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at = 0.0
        self._tenant: str | None = None
        self._user_id: str | None = None
        self._region: str | None = None
        self._request_id = 0
        self._lock = asyncio.Lock()

    @property
    def account_type(self) -> str:
        return self._account_type

    @property
    def country(self) -> str:
        return self._country

    @property
    def region(self) -> str | None:
        return self._region

    @property
    def user_id(self) -> str | None:
        return self._user_id

    @property
    def _base_url(self) -> str:
        return f"https://{self._country}{self._strings[0]}:{self._strings[1]}"

    def _next_request_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def async_login(
        self, *, force: bool = False, timeout: float = 15.0
    ) -> None:
        """Authenticate against MOVAhome/Dreamehome OAuth endpoint."""
        async with self._lock:
            if force or self._token is None or time.time() >= self._expires_at:
                await self._login_locked(timeout)

    async def async_get_devices(
        self, *, page: int = 1, size: int = 50, timeout: float = 20.0
    ) -> list[dict[str, Any]]:
        """Fetch devices associated with the account."""
        body = json.dumps(
            {"current": page, "size": size}, separators=(",", ":")
        )
        data = await self._async_read_data(
            DEVICE_LIST_PATH, body, timeout=timeout
        )
        if not isinstance(data, Mapping):
            return []
        page_obj = data.get(self._strings[34], data)
        if not isinstance(page_obj, Mapping):
            raise MovaConnectionError("Cloud device list page is invalid")
        records = page_obj.get(self._strings[36], [])
        if not isinstance(records, list):
            raise MovaConnectionError("Cloud device records field is invalid")
        return [dict(item) for item in records if isinstance(item, Mapping)]

    async def async_get_device_info(
        self, did: str, *, language: str | None = None, timeout: float = 20.0
    ) -> dict[str, Any] | None:
        """Fetch metadata and online status for a single device."""
        payload_dict: dict[str, Any] = {"did": str(did)}
        if language:
            payload_dict["lang"] = language
        data = await self._async_read_data(
            DEVICE_INFO_PATH,
            json.dumps(payload_dict, separators=(",", ":")),
            timeout=timeout,
        )
        if data is None:
            return None
        if not isinstance(data, Mapping):
            raise MovaConnectionError("Cloud device info is invalid")
        return dict(data)

    async def async_get_device_metadata(
        self,
        did: str,
        kind: MetadataKind,
        *,
        language: str | None = None,
        timeout: float = 20.0,
    ) -> Any:
        """Fetch optional device metadata ('features', 'otc', or 'firmware')."""
        payload_dict: dict[str, Any] = {"did": str(did)}
        if language:
            payload_dict["lang"] = language
        response = await self._async_read_response(
            DEVICE_METADATA_PATHS[kind],
            json.dumps(payload_dict, separators=(",", ":")),
            timeout=timeout,
        )
        if response.get("code") == 0 and "data" in response:
            return response["data"]
        return response if kind == "firmware" else None

    async def async_get_app_plugin(
        self,
        model: str | None,
        *,
        app_version_code: int = 2050300,
        os_type: int = 1,
        timeout: float = 20.0,
    ) -> Any:
        """Fetch plugin version/package metadata for a device model."""
        params: dict[str, str | int] = {
            "appVer": app_version_code,
            "os": os_type,
        }
        if model:
            params["model"] = model
        query = urlencode(params)
        response = await self._async_read_response(
            f"{APP_PLUGIN_PATH}?{query}",
            None,
            timeout=timeout,
            http_method="GET",
        )
        return response.get("data") if response.get("code") == 0 else None

    async def async_get_properties(
        self,
        did: str,
        host: str | None,
        properties: Sequence[Mapping[str, Any]],
        *,
        timeout: float = 20.0,
    ) -> list[dict[str, Any]]:
        """Read MIoT properties via cloud RPC."""
        result = await self._async_rpc(
            did,
            host,
            "get_properties",
            [dict(row) for row in properties],
            timeout=timeout,
            command=False,
        )
        if not isinstance(result, list):
            return []
        return [dict(item) for item in result if isinstance(item, Mapping)]

    async def async_set_property(
        self,
        did: str,
        host: str | None,
        siid: int,
        piid: int,
        value: Any,
        *,
        timeout: float = 20.0,
    ) -> Any:
        """Write a single MIoT property via cloud RPC without replay."""
        return await self._async_rpc(
            did,
            host,
            "set_properties",
            [{"did": str(did), "siid": siid, "piid": piid, "value": value}],
            timeout=timeout,
            command=True,
        )

    async def async_call_action(
        self,
        did: str,
        host: str | None,
        siid: int,
        aiid: int,
        params: Sequence[Any] | None = None,
        *,
        timeout: float = 20.0,
    ) -> Any:
        """Invoke a MIoT action via cloud RPC without replay."""
        return await self._async_rpc(
            did,
            host,
            "action",
            {
                "did": str(did),
                "siid": siid,
                "aiid": aiid,
                "in": list(params) if params is not None else [],
            },
            timeout=timeout,
            command=True,
        )

    async def _async_rpc(
        self,
        did: str,
        host: str | None,
        method: str,
        parameters: object,
        *,
        timeout: float,
        command: bool,
    ) -> Any:
        path = build_rpc_path(self._strings, host)
        body = json.dumps(
            build_rpc_params(did, self._next_request_id(), method, parameters),
            separators=(",", ":"),
        )
        if command:
            payload = await self._async_command_response(
                path, body, timeout=timeout
            )
            code = payload.get("code")
            if isinstance(code, bool) or not isinstance(code, int):
                raise MovaConnectionError("Cloud command response code is invalid")
            if code != 0:
                raise MovaApiError(code)
        else:
            payload = await self._async_read_response(
                path, body, timeout=timeout
            )
            code = payload.get("code")
            if code == 80001:
                return None
            if code != 0:
                raise MovaApiError(
                    code if isinstance(code, int) and not isinstance(code, bool) else -1,
                    "Device RPC read was rejected",
                )
        data = payload.get("data")
        return data.get("result") if isinstance(data, Mapping) else None

    async def _async_read_data(
        self, path: str, data: str | None, *, timeout: float
    ) -> Any:
        payload = await self._async_read_response(path, data, timeout=timeout)
        code = payload.get("code")
        if code != 0:
            raise MovaApiError(
                code if isinstance(code, int) and not isinstance(code, bool) else -1,
                "Cloud request was rejected",
            )
        return payload.get("data")

    async def _async_read_response(
        self,
        path: str,
        data: str | None,
        *,
        timeout: float,
        http_method: Literal["GET", "POST"] = "POST",
    ) -> dict[str, Any]:
        async with self._lock:
            if self._token is None or time.time() >= self._expires_at:
                await self._login_locked(timeout)
            for attempt in range(2):
                headers = self._authenticated_headers()
                status, payload = await self._request_json(
                    f"{self._base_url}{path}",
                    headers,
                    data,
                    timeout=timeout,
                    http_method=http_method,
                )
                if status == 401 and attempt == 0:
                    await self._login_locked(timeout)
                    continue
                if status != 200:
                    raise MovaConnectionError(
                        f"Cloud request failed with HTTP {status}"
                    )
                return payload
        raise MovaConnectionError("Cloud request failed")

    async def _async_command_response(
        self, path: str, data: str | None, *, timeout: float
    ) -> dict[str, Any]:
        """Never retry a mutating command after sending."""
        async with self._lock:
            if self._token is None or time.time() >= self._expires_at:
                await self._login_locked(timeout)
            headers = self._authenticated_headers()
            status, payload = await self._request_json(
                f"{self._base_url}{path}",
                headers,
                data,
                timeout=timeout,
                http_method="POST",
            )
            if status == 401:
                self._token = None
            if status != 200:
                raise MovaConnectionError(
                    f"Cloud command failed with HTTP {status}"
                )
            return payload

    def _authenticated_headers(self) -> dict[str, str]:
        headers = build_cloud_headers(self._strings, self._country, self._tenant)
        headers[self._strings[51]] = self._strings[52]
        if self._token is None:
            raise MovaAuthError("Cloud authentication token is missing")
        headers[self._strings[46]] = self._token
        return headers

    async def _login_locked(self, timeout: float) -> None:
        for attempt in range(2):
            status, payload = await self._request_json(
                f"{self._base_url}{self._strings[17]}",
                build_cloud_headers(self._strings, self._country, self._tenant),
                build_login_data(
                    self._strings,
                    self._username,
                    self._password,
                    self._refresh_token,
                ),
                timeout=timeout,
                http_method="POST",
            )
            if status != 200:
                description = payload.get("error_description")
                if (
                    attempt == 0
                    and self._refresh_token
                    and isinstance(description, str)
                    and "refresh token" in description.lower()
                ):
                    self._refresh_token = None
                    continue
                if status in (400, 401, 403):
                    raise MovaAuthError(
                        f"Cloud authentication failed with HTTP {status}"
                    )
                raise MovaConnectionError(
                    f"Cloud login failed with HTTP {status}"
                )

            token = payload.get(self._strings[18])
            expires = payload.get(self._strings[20])
            refresh = payload.get(self._strings[19])
            tenant = payload.get(self._strings[22], self._tenant)
            region = payload.get(self._strings[21], self._region)
            user_id = payload.get("uid")

            if (
                not isinstance(token, str)
                or not token
                or not isinstance(expires, int | float)
                or isinstance(expires, bool)
                or not math.isfinite(expires)
                or expires <= 0
            ):
                raise MovaAuthError("Cloud authentication response is invalid")

            self._token = token
            self._refresh_token = refresh if isinstance(refresh, str) else None
            self._expires_at = time.time() + float(expires) - min(120.0, float(expires) / 2.0)
            self._tenant = tenant if isinstance(tenant, str) else self._tenant
            self._region = region if isinstance(region, str) else self._region
            if user_id is not None and not isinstance(user_id, bool):
                self._user_id = str(user_id)
            return

        raise MovaAuthError("Cloud authentication failed")

    async def _request_json(
        self,
        url: str,
        headers: Mapping[str, str],
        data: str | None,
        *,
        timeout: float,
        http_method: Literal["GET", "POST"] = "POST",
    ) -> tuple[int, dict[str, Any]]:
        request_headers = dict(headers)
        if self._session.closed:
            raise MovaConnectionError("Cloud HTTP session is closed")
        try:
            async with self._session.request(
                http_method,
                url,
                headers=request_headers,
                data=data,
                timeout=ClientTimeout(total=timeout),
                allow_redirects=False,
                raise_for_status=False,
            ) as response:
                buf = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    buf.extend(chunk)
                    if len(buf) > MAX_CLOUD_RESPONSE_BYTES:
                        raise MovaConnectionError("Cloud response exceeded size limit")
                raw = bytes(buf)
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeError) as err:
                    if response.status >= 400:
                        return response.status, {}
                    content_type = response.headers.get("Content-Type", "unknown")
                    raise MovaConnectionError(
                        f"Cloud response is not valid JSON "
                        f"(HTTP {response.status}, content-type={content_type}, {len(raw)} bytes)"
                    ) from err
                if not isinstance(parsed, dict):
                    if response.status >= 400:
                        return response.status, {}
                    raise MovaConnectionError("Cloud response is not a JSON object")
                return response.status, parsed
        except TimeoutError as err:
            raise MovaConnectionError("Cloud request timed out") from err
        except ClientError as err:
            raise MovaConnectionError("Cloud network error") from err

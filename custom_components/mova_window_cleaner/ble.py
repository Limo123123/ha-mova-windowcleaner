"""Standalone local BLE protocol client for MOVA T1 Station."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
import json
import struct
from typing import Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice

try:
    from bleak_retry_connector import establish_connection
except ImportError:  # pragma: no cover - optional outside Home Assistant
    establish_connection = None  # type: ignore[assignment]

SERVICE_UUID_CONTROL = "0000fe00-0000-1000-8000-00805f9b34fb"
SERVICE_UUID_ADV = "0000fe98-0000-1000-8000-00805f9b34fb"

CHAR_UUID_WRITE = "00002a07-0000-1000-8000-00805f9b34fb"
CHAR_UUID_NOTIFY = "00002a08-0000-1000-8000-00805f9b34fb"
CHAR_UUID_TELEMETRY = "00002a0a-0000-1000-8000-00805f9b34fb"

FRAME_DELIMITER = 0xC0

METHOD_GET_PROPERTIES = 0
METHOD_SET_PROPERTIES = 1
METHOD_ACTION = 2


class MovaBleError(Exception):
    """Base exception for MOVA BLE communication errors."""


def encode_ble_frame(payload: bytes) -> bytes:
    """Wrap raw payload bytes in a 0xC0 + 2-byte big-endian length + 0xC0 frame."""
    return (
        bytes((FRAME_DELIMITER,))
        + struct.pack(">H", len(payload))
        + payload
        + bytes((FRAME_DELIMITER,))
    )


def encode_json_frame(obj: Mapping[str, Any]) -> bytes:
    """Serialize a JSON command dict into a framed BLE payload."""
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return encode_ble_frame(raw)


class BleFrameDecoder:
    """Incremental decoder for 0xC0-framed BLE notification chunks."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        """Feed a notification chunk and return any complete decoded payloads."""
        self._buf.extend(chunk)
        frames: list[bytes] = []
        while self._buf:
            if self._buf[0] != FRAME_DELIMITER:
                idx = self._buf.find(FRAME_DELIMITER)
                if idx == -1:
                    self._buf.clear()
                    break
                del self._buf[:idx]

            if len(self._buf) < 4:
                break

            length = struct.unpack(">H", self._buf[1:3])[0]
            total = 3 + length + 1
            if len(self._buf) < total:
                break

            if self._buf[total - 1] == FRAME_DELIMITER:
                frames.append(bytes(self._buf[3 : 3 + length]))
                del self._buf[:total]
            else:
                # Resync past malformed start delimiter
                del self._buf[:1]
        return frames


class MovaBleClient:
    """Async BLE client communicating via 0xFE00 JSON-over-GATT frames."""

    def __init__(
        self,
        address_or_device: str | BLEDevice | BleakClient,
        *,
        on_telemetry: Callable[[bytes], None] | None = None,
    ) -> None:
        self._ble_device: BLEDevice | None = (
            address_or_device if isinstance(address_or_device, BLEDevice) else None
        )
        self._client = (
            address_or_device
            if isinstance(address_or_device, BleakClient)
            else BleakClient(address_or_device)
        )
        self._on_telemetry = on_telemetry
        self._seq = 0
        self._rpc_decoder = BleFrameDecoder()
        self._telemetry_decoder = BleFrameDecoder()
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._latest_telemetry: bytes | None = None
        self._write_lock = asyncio.Lock()

    @property
    def latest_telemetry(self) -> bytes | None:
        """Return the most recently decoded 0x2A0A telemetry frame."""
        return self._latest_telemetry

    @property
    def is_connected(self) -> bool:
        """Return whether the underlying BleakClient is connected."""
        return self._client.is_connected

    async def __aenter__(self) -> MovaBleClient:
        await self.async_connect()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.async_disconnect()

    async def async_connect(self, *, subscribe_telemetry: bool = True) -> None:
        """Connect and subscribe to BLE RPC and optional telemetry notifications."""
        if not self._client.is_connected:
            if self._ble_device is not None and establish_connection is not None:
                self._client = await establish_connection(
                    BleakClient,
                    self._ble_device,
                    self._ble_device.name or self._ble_device.address,
                )
            else:
                await self._client.connect()
        await self._client.start_notify(CHAR_UUID_NOTIFY, self._handle_rpc_notify)
        if subscribe_telemetry:
            try:
                await self._client.start_notify(
                    CHAR_UUID_TELEMETRY, self._handle_telemetry_notify
                )
            except Exception:
                pass

    async def async_disconnect(self) -> None:
        """Fail pending futures and disconnect cleanly."""
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(MovaBleError("BLE disconnected"))
        self._pending.clear()
        if self._client.is_connected:
            await self._client.disconnect()

    def _handle_rpc_notify(self, _sender: Any, data: bytearray) -> None:
        for payload in self._rpc_decoder.feed(bytes(data)):
            try:
                msg = json.loads(payload.decode("utf-8"))
            except (ValueError, UnicodeError):
                continue
            if not isinstance(msg, dict):
                continue
            seq = msg.get("seq")
            if isinstance(seq, int) and seq in self._pending:
                fut = self._pending.pop(seq)
                if not fut.done():
                    fut.set_result(msg)

    def _handle_telemetry_notify(self, _sender: Any, data: bytearray) -> None:
        for payload in self._telemetry_decoder.feed(bytes(data)):
            self._latest_telemetry = payload
            if self._on_telemetry is not None:
                self._on_telemetry(payload)

    async def _async_send_command(
        self, method: int, params: list[dict[str, Any]], *, timeout: float
    ) -> dict[str, Any]:
        if not self._client.is_connected:
            raise MovaBleError("BLE client is not connected")
        async with self._write_lock:
            seq = self._seq
            self._seq += 1
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[dict[str, Any]] = loop.create_future()
            self._pending[seq] = fut
            frame = encode_json_frame(
                {"seq": seq, "method": method, "params": params}
            )
            try:
                await self._client.write_gatt_char(
                    CHAR_UUID_WRITE, frame, response=True
                )
                return await asyncio.wait_for(fut, timeout=timeout)
            except TimeoutError as err:
                self._pending.pop(seq, None)
                raise MovaBleError(
                    f"BLE command timed out (seq={seq}, method={method})"
                ) from err
            except Exception:
                self._pending.pop(seq, None)
                raise

    async def async_get_property(
        self, siid: int, piid: int, *, timeout: float = 5.0
    ) -> dict[str, Any]:
        """Read a single MIoT property over BLE."""
        resp = await self._async_send_command(
            METHOD_GET_PROPERTIES,
            [{"siid": siid, "piid": piid, "value": ""}],
            timeout=timeout,
        )
        result = resp.get("result")
        if isinstance(result, list) and result and isinstance(result[0], dict):
            return result[0]
        return resp

    async def async_get_properties(
        self,
        pairs: Sequence[tuple[int, int]],
        *,
        timeout: float = 4.0,
    ) -> list[dict[str, Any]]:
        """Read multiple (siid, piid) properties sequentially over the active BLE link."""
        results: list[dict[str, Any]] = []
        for siid, piid in pairs:
            results.append(
                await self.async_get_property(siid, piid, timeout=timeout)
            )
        return results

    async def async_set_property(
        self, siid: int, piid: int, value: Any, *, timeout: float = 5.0
    ) -> dict[str, Any]:
        """Write a single MIoT property over BLE."""
        resp = await self._async_send_command(
            METHOD_SET_PROPERTIES,
            [{"siid": siid, "piid": piid, "value": value}],
            timeout=timeout,
        )
        result = resp.get("result")
        if isinstance(result, list) and result and isinstance(result[0], dict):
            return result[0]
        return resp

    async def async_call_action(
        self,
        siid: int,
        aiid: int,
        params: list[Any] | None = None,
        *,
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        """Invoke a MIoT action over BLE."""
        resp = await self._async_send_command(
            METHOD_ACTION,
            [{"siid": siid, "aiid": aiid, "in": params or []}],
            timeout=timeout,
        )
        result = resp.get("result")
        if isinstance(result, list) and result and isinstance(result[0], dict):
            return result[0]
        return resp

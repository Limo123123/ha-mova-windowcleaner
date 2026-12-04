"""Unit tests for MOVA T1 Station BLE SLIP-JSON framing."""

from __future__ import annotations

import json

from custom_components.mova_window_cleaner.ble import (
    BleFrameDecoder,
    encode_ble_frame,
    encode_json_frame,
)


def test_encode_and_decode_exact_btsnoop_packet() -> None:
    # Real captured packet from Android btsnoop_hci.log (APP -> ROBOT 0x0037)
    captured_hex = (
        "c0003e7b22736571223a322c226d6574686f64223a302c22706172616d73223a"
        "5b7b2273696964223a312c2270696964223a352c2276616c7565223a22227d5d7dc0"
    )
    encoded = encode_json_frame(
        {"seq": 2, "method": 0, "params": [{"siid": 1, "piid": 5, "value": ""}]}
    )
    assert encoded.hex() == captured_hex

    decoder = BleFrameDecoder()
    # Feed split across arbitrary small chunks
    frames: list[bytes] = []
    for idx in range(0, len(encoded), 11):
        frames.extend(decoder.feed(encoded[idx : idx + 11]))

    assert len(frames) == 1
    assert json.loads(frames[0].decode("utf-8")) == {
        "seq": 2,
        "method": 0,
        "params": [{"siid": 1, "piid": 5, "value": ""}],
    }


def test_decoder_resyncs_past_garbage_and_handles_multiple_frames() -> None:
    f1 = encode_ble_frame(b'{"seq":0,"code":0}')
    f2 = encode_ble_frame(b'{"seq":1,"code":0}')
    stream = b"\x00\x11\x22" + f1 + b"\xff" + f2

    decoder = BleFrameDecoder()
    decoded = decoder.feed(stream[:10]) + decoder.feed(stream[10:])
    assert decoded == [b'{"seq":0,"code":0}', b'{"seq":1,"code":0}']

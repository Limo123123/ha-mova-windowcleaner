#!/usr/bin/env python3
"""Parse Android btsnoop_hci.log (or bugreport .zip) and print BLE ATT traffic."""

from __future__ import annotations

import argparse
from pathlib import Path
import struct
import zipfile

BTSNOOP_MAGIC = b"btsnoop\x00"
BTSNOOP_EPOCH_OFFSET_US = 0x00DCDDB30F2F8000

ATT_OPCODES: dict[int, str] = {
    0x0B: "Read Response",
    0x12: "Write Request",
    0x1B: "Notification",
    0x1D: "Indication",
    0x52: "Write Command",
}


def _read_btsnoop_bytes(path: Path) -> bytes:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            candidates = [
                name
                for name in zf.namelist()
                if name.lower().endswith("btsnoop_hci.log")
                or "btsnoop" in Path(name).name.lower()
            ]
            if not candidates:
                raise SystemExit(
                    f"Keine btsnoop-Datei in ZIP-Archiv gefunden: {path}"
                )
            chosen = candidates[0]
            print(f"Lese '{chosen}' aus ZIP-Archiv...")
            return zf.read(chosen)
    return path.read_bytes()


def _ascii_preview(data: bytes) -> str:
    return "".join(chr(b) if 32 <= b <= 126 else "." for b in data)


def parse_btsnoop(
    raw: bytes,
    *,
    handle_filter: int | None = None,
    limit: int | None = None,
) -> int:
    if len(raw) < 16 or raw[:8] != BTSNOOP_MAGIC:
        raise SystemExit("Ungültiger btsnoop_hci.log Header (Magic 'btsnoop\\0' fehlt).")

    _version, datalink = struct.unpack(">II", raw[8:16])
    # Datalink 1002 = HCI UART (H4, 1-byte packet type prefix); 1001 = HCI H1
    if datalink not in (1001, 1002):
        print(f"Hinweis: Ungewöhnlicher Datalink-Typ {datalink}, versuche H4-Parsing.")

    offset = 16
    first_ts_us: int | None = None
    printed = 0

    while offset + 24 <= len(raw):
        orig_len, incl_len, flags, _drops, ts_us = struct.unpack(
            ">IIIIQ", raw[offset : offset + 24]
        )
        offset += 24
        if offset + incl_len > len(raw):
            break
        pkt = raw[offset : offset + incl_len]
        offset += incl_len

        if first_ts_us is None:
            first_ts_us = ts_us

        # Expect H4 ACL Data packet (type == 0x02)
        if datalink == 1002:
            if not pkt or pkt[0] != 0x02:
                continue
            acl = pkt[1:]
        else:
            acl = pkt

        if len(acl) < 8:
            continue

        _acl_hdr, _acl_len, l2cap_len, cid = struct.unpack("<HHHH", acl[:8])
        if cid != 0x0004:  # ATT channel
            continue

        att = acl[8 : 8 + l2cap_len]
        if len(att) < 3:
            continue

        opcode = att[0]
        if opcode not in ATT_OPCODES:
            continue

        att_handle: int | None = None
        payload: bytes
        if opcode in (0x12, 0x52, 0x1B, 0x1D):
            att_handle = struct.unpack("<H", att[1:3])[0]
            payload = att[3:]
        else:  # 0x0B Read Response has no handle in PDU
            payload = att[1:]

        if handle_filter is not None and att_handle != handle_filter:
            continue

        # flags bit 0: 0 = sent (host -> controller / APP -> ROBOT), 1 = received
        direction = "ROBOT -> APP" if (flags & 0x01) else "APP -> ROBOT"
        rel_sec = (ts_us - first_ts_us) / 1_000_000.0
        handle_str = f"0x{att_handle:04x}" if att_handle is not None else "------"

        print(
            f"{rel_sec:8.3f}s | {direction:<12} | {handle_str} | "
            f"{ATT_OPCODES[opcode]:<14} | {payload.hex()} | {_ascii_preview(payload)}"
        )
        printed += 1
        if limit is not None and printed >= limit:
            break

    return printed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extrahiert BLE ATT Writes/Notifications aus Android btsnoop_hci.log"
    )
    parser.add_argument(
        "path",
        type=Path,
        help="Pfad zu btsnoop_hci.log oder Android Bugreport-.zip",
    )
    parser.add_argument(
        "--handle",
        type=lambda v: int(v, 0),
        help="Nur bestimmtes ATT-Handle anzeigen (z. B. 0x001a)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximale Anzahl angezeigter Pakete",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    raw = _read_btsnoop_bytes(args.path)
    count = parse_btsnoop(raw, handle_filter=args.handle, limit=args.limit)
    print(f"\nInsgesamt {count} ATT-Pakete ausgegeben.")


if __name__ == "__main__":
    main()

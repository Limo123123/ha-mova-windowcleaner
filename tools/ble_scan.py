#!/usr/bin/env python3
"""BLE scanner and GATT service/characteristic dumper using bleak."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from bleak import BleakClient, BleakScanner

HIGHLIGHT_KEYWORDS = ("mova", "dreame", "winbot", "g2579", "t1")


def _is_highlighted(name: str | None, address: str, target_address: str | None) -> bool:
    if target_address and address.lower() == target_address.lower():
        return True
    if not name:
        return False
    lower = name.lower()
    return any(kw in lower for kw in HIGHLIGHT_KEYWORDS)


def _format_mfg(mfg_data: dict[int, bytes]) -> dict[str, str]:
    return {f"0x{company_id:04x}": data.hex() for company_id, data in mfg_data.items()}


def _format_service_data(svc_data: dict[str, bytes]) -> dict[str, str]:
    return {uuid: data.hex() for uuid, data in svc_data.items()}


async def scan_devices(
    timeout: float, target_address: str | None
) -> list[dict[str, Any]]:
    """Scan for nearby BLE devices and return sorted summary records."""
    print(f"Scanne nach BLE-Geräten ({timeout:.1f}s)...")
    discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    records: list[dict[str, Any]] = []
    for device, adv in discovered.values():
        name = device.name or adv.local_name
        highlighted = _is_highlighted(name, device.address, target_address)
        records.append(
            {
                "address": device.address,
                "name": name or "",
                "rssi": adv.rssi,
                "highlighted": highlighted,
                "manufacturer_data": _format_mfg(adv.manufacturer_data),
                "service_data": _format_service_data(adv.service_data),
                "service_uuids": list(adv.service_uuids),
            }
        )
    records.sort(key=lambda r: (not r["highlighted"], -(r["rssi"] if r["rssi"] is not None else -999)))
    return records


async def dump_gatt(address: str) -> dict[str, Any]:
    """Connect to a BLE device and enumerate all GATT services and characteristics."""
    print(f"\nVerbinde mit {address}...")
    async with BleakClient(address) as client:
        print(f"Verbunden: {client.is_connected}. Lese GATT-Services...")
        services_out: list[dict[str, Any]] = []
        for service in client.services:
            print(f"\n[Service] {service.uuid} ({service.description})")
            chars_out: list[dict[str, Any]] = []
            for char in service.characteristics:
                props = list(char.properties)
                val_hex: str | None = None
                val_text: str | None = None
                read_error: str | None = None
                if "read" in props:
                    try:
                        raw = await client.read_gatt_char(char.uuid)
                        val_hex = raw.hex()
                        try:
                            decoded = raw.decode("utf-8")
                            if decoded.isprintable():
                                val_text = decoded
                        except UnicodeDecodeError:
                            pass
                    except Exception as err:
                        read_error = str(err)

                descs_out = [
                    {"uuid": d.uuid, "handle": d.handle, "description": d.description}
                    for d in char.descriptors
                ]
                print(
                    f"  [Char] handle=0x{char.handle:04x} uuid={char.uuid} "
                    f"props={','.join(props)}"
                    + (f" val=0x{val_hex}" if val_hex is not None else "")
                    + (f" ({val_text!r})" if val_text is not None else "")
                    + (f" [read err: {read_error}]" if read_error else "")
                )
                chars_out.append(
                    {
                        "uuid": char.uuid,
                        "handle": char.handle,
                        "description": char.description,
                        "properties": props,
                        "value_hex": val_hex,
                        "value_utf8": val_text,
                        "read_error": read_error,
                        "descriptors": descs_out,
                    }
                )
            services_out.append(
                {
                    "uuid": service.uuid,
                    "handle": service.handle,
                    "description": service.description,
                    "characteristics": chars_out,
                }
            )
        return {"address": address, "services": services_out}


async def async_main(args: argparse.Namespace) -> int:
    records = await scan_devices(args.timeout, args.address)

    print("\nGefundene BLE-Geräte:")
    for idx, rec in enumerate(records, start=1):
        marker = "*" if rec["highlighted"] else " "
        name_display = rec["name"] or "<kein Name>"
        print(
            f" {marker}[{idx:>2}] {rec['address']} | RSSI={rec['rssi']} | "
            f"{name_display}"
            + (f" | mfg={rec['manufacturer_data']}" if rec["manufacturer_data"] else "")
            + (f" | uuids={rec['service_uuids']}" if rec["service_uuids"] else "")
        )

    if args.scan_only:
        Path(args.output).write_text(
            json.dumps({"scan_results": records}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"\nScan-Ergebnis gespeichert unter: {args.output}")
        return 0

    target = args.address
    if not target:
        if not records:
            print("Keine BLE-Geräte gefunden.")
            return 1
        while True:
            choice = input(f"\nGerät für GATT-Dump wählen [1-{len(records)}]: ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(records):
                target = records[int(choice) - 1]["address"]
                break
            print("Ungültige Auswahl.")

    gatt = await dump_gatt(target)
    output = {"scan_results": records, "gatt": gatt}
    Path(args.output).write_text(
        json.dumps(output, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\nGATT-Dump gespeichert unter: {args.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="BLE-Scanner & GATT-Service-Dumper für MOVA T1 Station"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Scan-Dauer in Sekunden (Standard: 10.0)",
    )
    parser.add_argument(
        "--address",
        help="Direkte BLE-MAC-Adresse (z. B. 94:a9:90:74:f5:80)",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Nur scannen, keine GATT-Verbindung aufbauen",
    )
    parser.add_argument(
        "--output",
        default="ble_dump.json",
        help="Ausgabedatei (Standard: ble_dump.json)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    raise SystemExit(asyncio.run(async_main(args)))


if __name__ == "__main__":
    main()

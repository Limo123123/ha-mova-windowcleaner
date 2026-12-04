#!/usr/bin/env python3
"""Probe all readable SIID/PIID properties and telemetry frames via BLE."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import types
from typing import Any

from bleak import BleakScanner

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = REPO_ROOT / "custom_components" / "mova_window_cleaner"


def _bootstrap_component_package() -> None:
    for pkg_name, pkg_path in (
        ("custom_components", REPO_ROOT / "custom_components"),
        ("custom_components.mova_window_cleaner", COMPONENT_DIR),
    ):
        if pkg_name not in sys.modules:
            mod = types.ModuleType(pkg_name)
            mod.__path__ = [str(pkg_path)]  # type: ignore[attr-defined]
            sys.modules[pkg_name] = mod


_bootstrap_component_package()

from custom_components.mova_window_cleaner.ble import (  # noqa: E402
    MovaBleClient,
    MovaBleError,
)

DEFAULT_ADDRESS = "94:A9:90:74:F5:82"


async def _find_mova_address(timeout: float = 8.0) -> str:
    print(f"Scanne nach movabc-* Gerät ({timeout:.1f}s)...")
    devices = await BleakScanner.discover(timeout=timeout)
    for dev in devices:
        if dev.name and "movabc" in dev.name.lower():
            print(f"Gefunden: {dev.name} ({dev.address})")
            return dev.address
    raise SystemExit("Kein movabc-* BLE-Gerät gefunden.")


async def async_main(args: argparse.Namespace) -> int:
    address = await _find_mova_address() if args.scan else args.address
    siids = [int(part.strip()) for part in args.siids.split(",") if part.strip()]

    telemetry_frames: list[str] = []

    def _on_telemetry(frame: bytes) -> None:
        if len(telemetry_frames) < 3:
            telemetry_frames.append(frame.hex())

    valid_props: list[dict[str, Any]] = []
    print(f"Verbinde per BLE mit {address}...")
    async with MovaBleClient(address, on_telemetry=_on_telemetry) as client:
        print(
            f"Verbunden! Scanne SIIDs {siids}, PIIDs 1..{args.max_piid}..."
        )
        for siid in siids:
            for piid in range(1, args.max_piid + 1):
                try:
                    res = await client.async_get_property(
                        siid, piid, timeout=args.timeout
                    )
                except MovaBleError as err:
                    print(f"  [timeout] siid={siid} piid={piid}: {err}")
                    continue

                if res.get("code") == 0 and "value" in res:
                    entry = {
                        "siid": siid,
                        "piid": piid,
                        "value": res["value"],
                    }
                    valid_props.append(entry)
                    print(
                        f"  siid={siid:>2} piid={piid:>2} -> {res['value']!r}"
                    )

        if not telemetry_frames:
            await asyncio.sleep(1.0)

    report = {
        "address": address,
        "probed_siids": siids,
        "max_piid": args.max_piid,
        "valid_properties": valid_props,
        "telemetry_frames_hex": telemetry_frames,
    }
    Path(args.output).write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"\nFertig: {len(valid_props)} gültige Properties & "
        f"{len(telemetry_frames)} Telemetrie-Frames gespeichert unter: {args.output}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-Only BLE Property-Prober für MOVA T1 Station"
    )
    parser.add_argument(
        "--address",
        default=DEFAULT_ADDRESS,
        help=f"BLE-MAC-Adresse (Standard: {DEFAULT_ADDRESS})",
    )
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Automatisch nach movabc-* scannen statt --address zu nutzen",
    )
    parser.add_argument(
        "--siids",
        default="1,2,3,4,5,6",
        help="Kommagetrennte SIIDs (Standard: 1,2,3,4,5,6)",
    )
    parser.add_argument(
        "--max-piid",
        type=int,
        default=45,
        help="Maximale PIID je SIID (Standard: 45)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0,
        help="Timeout je Property in Sekunden (Standard: 2.0)",
    )
    parser.add_argument(
        "--output",
        default="ble_probe_dump.json",
        help="Ausgabedatei (Standard: ble_probe_dump.json)",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(async_main(args)))


if __name__ == "__main__":
    main()

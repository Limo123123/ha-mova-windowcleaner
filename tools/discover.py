#!/usr/bin/env python3
"""Standalone CLI to inspect MOVAhome/Dreamehome devices and probe MIoT properties."""

from __future__ import annotations

import argparse
import asyncio
from getpass import getpass
import json
import os
from pathlib import Path
import re
import sys
import types
from typing import Any

import aiohttp

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = REPO_ROOT / "custom_components" / "mova_window_cleaner"


def _bootstrap_component_package() -> None:
    """Register component package namespace without importing Home Assistant."""
    for pkg_name, pkg_path in (
        ("custom_components", REPO_ROOT / "custom_components"),
        ("custom_components.mova_window_cleaner", COMPONENT_DIR),
    ):
        if pkg_name not in sys.modules:
            mod = types.ModuleType(pkg_name)
            mod.__path__ = [str(pkg_path)]  # type: ignore[attr-defined]
            sys.modules[pkg_name] = mod


_bootstrap_component_package()

from custom_components.mova_window_cleaner.cloud import (  # noqa: E402
    MovaApiError,
    MovaCloudClient,
    MovaCloudError,
)
from custom_components.mova_window_cleaner.const import (  # noqa: E402
    ACCOUNT_TYPE_DREAME,
    ACCOUNT_TYPE_MOVA,
    DEFAULT_COUNTRY,
    SUPPORTED_COUNTRIES,
)

MIOT_SPEC_INSTANCES_URL = "https://miot-spec.org/miot-spec-v2/instances?status=all"
MIOT_SPEC_INSTANCE_URL = "https://miot-spec.org/miot-spec-v2/instance?type={urn}"

REDACTED_KEYS = {
    "uid",
    "masterUid",
    "masterUid2UUID",
    "masterName",
    "token",
    "access_token",
    "refresh_token",
    "key",
    "deviceKey",
    "bindKey",
    "mac",
    "bssid",
    "ssid",
    "ip",
    "localip",
    "lanIp",
}


def sanitize_data(obj: Any) -> Any:
    """Recursively redact sensitive user/account identifiers before saving."""
    if isinstance(obj, dict):
        sanitized: dict[str, Any] = {}
        for key, value in obj.items():
            if key in REDACTED_KEYS:
                sanitized[key] = "**REDACTED**"
            elif key == "sn" and isinstance(value, str):
                sanitized[key] = (
                    f"{value[:6]}{'*' * (len(value) - 6)}"
                    if len(value) > 6
                    else "**REDACTED**"
                )
            else:
                sanitized[key] = sanitize_data(value)
        return sanitized
    if isinstance(obj, list):
        return [sanitize_data(item) for item in obj]
    return obj


async def fetch_miot_spec(
    session: aiohttp.ClientSession, model: str
) -> dict[str, Any] | None:
    """Look up a device model on the public miot-spec.org registry."""
    if not model:
        return None
    try:
        async with session.get(
            MIOT_SPEC_INSTANCES_URL,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json()
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None

    instances = payload.get("instances") if isinstance(payload, dict) else None
    if not isinstance(instances, list):
        return None

    matched = [
        item
        for item in instances
        if isinstance(item, dict) and item.get("model") == model
    ]
    if not matched:
        return None

    latest = matched[-1]
    urn = latest.get("type")
    if not isinstance(urn, str) or not urn:
        return {"instance": latest}

    try:
        async with session.get(
            MIOT_SPEC_INSTANCE_URL.format(urn=urn),
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                return {"instance": latest}
            spec = await resp.json()
            return {"instance": latest, "spec": spec}
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return {"instance": latest}


async def probe_siids(
    client: MovaCloudClient,
    did: str,
    host: str | None,
    *,
    max_siid: int = 15,
    max_piid: int = 20,
    chunk_size: int = 15,
) -> list[dict[str, Any]]:
    """Read-only scan across SIID/PIID pairs using get_properties."""
    queries = [
        {"did": str(did), "siid": siid, "piid": piid}
        for siid in range(1, max_siid + 1)
        for piid in range(1, max_piid + 1)
    ]
    valid_properties: list[dict[str, Any]] = []
    for offset in range(0, len(queries), chunk_size):
        chunk = queries[offset : offset + chunk_size]
        try:
            results = await client.async_get_properties(did, host, chunk)
        except MovaApiError as err:
            print(
                f"  [warn] Chunk offset {offset} rejected by device (code {err.code})"
            )
            continue
        except MovaCloudError as err:
            print(f"  [warn] Chunk offset {offset} failed: {err}")
            continue
        for item in results:
            if item.get("code") == 0 and "value" in item:
                valid_properties.append(
                    {
                        "siid": item.get("siid"),
                        "piid": item.get("piid"),
                        "value": item.get("value"),
                    }
                )
    return valid_properties


def _choose_device(devices: list[dict[str, Any]], did_arg: str | None) -> dict[str, Any]:
    if did_arg:
        for dev in devices:
            if str(dev.get("did")) == did_arg:
                return dev
        raise SystemExit(f"Gerät mit did={did_arg} nicht im Account gefunden.")

    print("\nGefundene Geräte:")
    for idx, dev in enumerate(devices, start=1):
        info = dev.get("deviceInfo")
        display = (
            dev.get("customName")
            or (info.get("displayName") if isinstance(info, dict) else None)
            or dev.get("model")
            or "Unbekannt"
        )
        online = "online" if dev.get("online") else "offline"
        print(
            f"  [{idx}] {display} | model={dev.get('model')} | "
            f"did={dev.get('did')} | {online}"
        )

    if len(devices) == 1:
        print("\nWähle automatisch Gerät [1].")
        return devices[0]

    while True:
        choice = input(f"\nGerät wählen [1-{len(devices)}]: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(devices):
            return devices[int(choice) - 1]
        print("Ungültige Auswahl.")


async def async_main(args: argparse.Namespace) -> int:
    username = args.username or os.environ.get("MOVA_USERNAME") or input("MOVAhome Benutzername / E-Mail: ").strip()
    password = args.password or os.environ.get("MOVA_PASSWORD") or getpass("Passwort: ")

    async with aiohttp.ClientSession() as session:
        client = MovaCloudClient(
            session,
            username=username,
            password=password,
            country=args.country,
            account_type=args.account_type,
        )
        print(f"Melde an ({args.account_type}, Region {args.country})...")
        await client.async_login(force=True)
        print("Login erfolgreich. Lade Geräteliste...")
        devices = await client.async_get_devices()
        if not devices:
            print("Keine Geräte im Account gefunden.")
            return 1

        selected = _choose_device(devices, args.did)
        did = str(selected.get("did", ""))
        model = str(selected.get("model", ""))
        host = selected.get("bindDomain")

        print(f"\nLade Details für {model} (did={did})...")
        device_info = await client.async_get_device_info(did)
        if device_info and not host:
            host = device_info.get("bindDomain")

        metadata: dict[str, Any] = {}
        for kind in ("features", "otc", "firmware"):
            try:
                metadata[kind] = await client.async_get_device_metadata(did, kind)
            except MovaCloudError as err:
                metadata[kind] = {"error": str(err)}

        try:
            app_plugin = await client.async_get_app_plugin(model)
        except MovaCloudError as err:
            app_plugin = {"error": str(err)}

        miot_spec = None
        if args.fetch_miot_spec:
            print(f"Suche öffentliche MIoT-Spec für {model}...")
            miot_spec = await fetch_miot_spec(session, model)
            if miot_spec:
                print("  -> MIoT-Spec gefunden!")
            else:
                print("  -> Keine öffentliche MIoT-Spec gefunden.")

        probed_properties: list[dict[str, Any]] | None = None
        if args.probe_siids:
            if not (device_info or selected).get("online"):
                print("Warnung: Gerät meldet offline – SIID/PIID-Scan wird übersprungen.")
            else:
                print(
                    f"Starte Read-Only SIID/PIID-Scan (siid 1..{args.max_siid}, "
                    f"piid 1..{args.max_piid})..."
                )
                probed_properties = await probe_siids(
                    client,
                    did,
                    host,
                    max_siid=args.max_siid,
                    max_piid=args.max_piid,
                )
                print(f"  -> {len(probed_properties)} gültige Properties gefunden.")
                for prop in probed_properties:
                    print(
                        f"     siid={prop['siid']:>2} piid={prop['piid']:>2} -> {prop['value']!r}"
                    )

        report = {
            "account_type": args.account_type,
            "country": args.country,
            "selected_device_summary": sanitize_data(selected),
            "device_info": sanitize_data(device_info),
            "metadata": sanitize_data(metadata),
            "app_plugin": sanitize_data(app_plugin),
            "miot_spec": miot_spec,
            "probed_properties": probed_properties,
        }

        safe_model = re.sub(r"[^a-zA-Z0-9._-]+", "_", model or "device")
        output_path = Path(args.output or f"discovery_dump_{safe_model}.json")
        output_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"\nBereinigter Discovery-Dump gespeichert unter: {output_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MOVAhome/Dreamehome Device Discovery & Read-Only MIoT Probing CLI"
    )
    parser.add_argument(
        "--account-type",
        choices=(ACCOUNT_TYPE_MOVA, ACCOUNT_TYPE_DREAME),
        default=ACCOUNT_TYPE_MOVA,
        help="Cloud-Account-Typ (Standard: mova)",
    )
    parser.add_argument(
        "--country",
        choices=SUPPORTED_COUNTRIES,
        default=DEFAULT_COUNTRY,
        help="Server-Region (Standard: eu)",
    )
    parser.add_argument(
        "--username",
        help="Account-Benutzername (alternativ MOVA_USERNAME)",
    )
    parser.add_argument(
        "--password",
        help="Account-Passwort (alternativ MOVA_PASSWORD)",
    )
    parser.add_argument(
        "--did",
        help="Geräte-ID direkt auswählen (überspringt Auswahlmenü)",
    )
    parser.add_argument(
        "--probe-siids",
        action="store_true",
        help="Read-Only get_properties-Scan über SIID/PIID-Bereiche ausführen",
    )
    parser.add_argument(
        "--max-siid",
        type=int,
        default=15,
        help="Maximale SIID für --probe-siids (Standard: 15)",
    )
    parser.add_argument(
        "--max-piid",
        type=int,
        default=20,
        help="Maximale PIID für --probe-siids (Standard: 20)",
    )
    parser.add_argument(
        "--fetch-miot-spec",
        action="store_true",
        help="Öffentliche MIoT-Spec auf miot-spec.org abfragen",
    )
    parser.add_argument(
        "--output",
        help="Ausgabepfad für den JSON-Dump (Standard: discovery_dump_<model>.json)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(async_main(args)))
    except MovaCloudError as err:
        print(f"Fehler: {err}", file=sys.stderr)
        raise SystemExit(2) from err


if __name__ == "__main__":
    main()

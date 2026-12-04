# MOVA Window Cleaner – Home Assistant Integration (Grundgerüst)

Dieses Repository enthält das **Grundgerüst für eine HACS-kompatible Home-Assistant-Integration** für **MOVA-Fensterputzroboter** (Zielgerät: **MOVA T1 Station**, Modellnummer `G2579`) sowie ein **eigenständiges Discovery- & Probing-CLI (`tools/discover.py`)**.

> **Projektstatus:** Das Cloud-Client-, Config-Flow-, Coordinator- und Entity-Grundgerüst ist fertig vorbereitet. Da die **MOVA T1 Station** noch nicht physisch vorliegt, sind die gerätespezifischen MIoT-Mappings (`siid` / `piid` / `aiid`) in [`protocol.py`](custom_components/mova_window_cleaner/protocol.py) noch als `None` hinterlegt und müssen nach Ankunft des Roboters einmalig mit `tools/discover.py` ermittelt werden.

---

## Projektstruktur

```text
mova/
├── custom_components/mova_window_cleaner/
│   ├── manifest.json       # HA-Integration (cloud_polling)
│   ├── const.py            # Konstanten & MOVA/Dreame Cloud-Strings
│   ├── cloud.py            # Asynchroner MOVAhome/Dreame-Cloud-Client (ohne HA-Abhängigkeit)
│   ├── protocol.py         # Geräteprofile, MIoT-Property/Action-Refs & State-Parser
│   ├── coordinator.py      # DataUpdateCoordinator & Steuerungsbefehle
│   ├── config_flow.py      # UI-Einrichtung (Login + Geräteauswahl)
│   ├── entity.py           # Gemeinsame Basis-Entity & DeviceInfo
│   ├── sensor.py           # Akku, Status, Reinigungsmodus, Sprühmodus, Fehler
│   ├── binary_sensor.py    # Online, Lädt, Problem
│   ├── button.py           # Start, Pause, Stopp, Zur Station
│   ├── switch.py           # Warmwasser (40 °C), Auto-Sprühen
│   ├── select.py           # Reinigungsmodus, Sprühmodus
│   ├── strings.json
│   └── translations/       # Deutsch & Englisch
├── tools/
│   └── discover.py         # Eigenständiges CLI für Account-Login, Dump & SIID/PIID-Scan
├── tests/
│   ├── test_cloud.py
│   └── test_protocol.py
├── hacs.json
├── pyproject.toml
└── requirements-dev.txt
```

---

## 1. Discovery-Skript (`tools/discover.py`) verwenden

`tools/discover.py` benötigt **kein** Home Assistant – es nutzt direkt `cloud.py` und `aiohttp`.

### Vorbereitung

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
```

### Schon jetzt testen (mit VIAX 500 / Z60 im MOVAhome-Account)

Du kannst den Login und die Geräteliste bereits vor Ankunft der T1 Station testen:

```powershell
.\.venv\Scripts\python tools/discover.py --account-type mova --country eu
```

Zugangsdaten können auch über Umgebungsvariablen (`MOVA_USERNAME`, `MOVA_PASSWORD`) oder `--username` / `--password` übergeben werden.

### Sobald die MOVA T1 Station in der MOVAhome-App eingerichtet ist

Führe den vollständigen Scan inklusive Read-Only-`siid`/`piid`-Probe und MIoT-Spec-Abruf aus:

```powershell
.\.venv\Scripts\python tools/discover.py --probe-siids --fetch-miot-spec
```

Das Skript:
1. Meldet sich am MOVAhome-Cloud-Endpunkt an und listet alle Geräte (mit `did`, `model`, `bindDomain`, `online`, `ver`) auf.
2. Lädt für das ausgewählte Gerät `device/info`, `features`, `otc`, `firmware` und `appplugin`-Metadaten.
3. Fragt optional die öffentliche MIoT-Spec (`miot-spec.org`) für den exakten `model`-String ab.
4. Scannt mit `--probe-siids` lesend `siid` `1..15` / `piid` `1..20` über `get_properties` und speichert alle gültigen (`code == 0`) Live-Werte.
5. Schreibt einen bereinigten (sensible Felder wie Token, UID, MAC, Seriennummer-Ende geschwärzt) JSON-Report als `discovery_dump_<model>.json`.

---

## 2. Gefundene Mappings in `protocol.py` eintragen

Nach dem Dump trägst du die ermittelten `siid`/`piid`/`aiid`-Werte in [`custom_components/mova_window_cleaner/protocol.py`](custom_components/mova_window_cleaner/protocol.py) im Profil `MOVA_T1_STATION_PROFILE` ein:

- **`model_prefixes`**: Exakter Modell-Prefix aus dem Dump (z. B. `"mova.window."` oder der genaue Modellstring).
- **Properties (`PropertyRef(siid, piid)`)**: `status`, `battery`, `charging`, `error_code`, `cleaning_mode`, `spray_mode`, `warm_water`, `auto_spray`, `water_level`, `cleaning_progress`, `cleaning_time`.
- **Wertetabellen**: `status_map`, `cleaning_mode_map`, `spray_mode_map`, `error_map`.
- **Actions (`ActionRef(siid, aiid)`)**: `start`, `pause`, `stop`, `return_to_base`.

Solange ein Feld noch `None` ist, bleiben die zugehörigen Sensoren schlicht unbekannt/unverfügbar und Aktionen werfen eine klare Hinweismeldung statt falscher Cloud-Befehle.

---

## 3. Tests ausführen

```powershell
.\.venv\Scripts\python -m pytest -v
```

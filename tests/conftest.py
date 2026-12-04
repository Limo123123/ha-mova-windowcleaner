"""Pytest configuration allowing standalone tests without Home Assistant installed."""

from __future__ import annotations

from pathlib import Path
import sys
import types

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = REPO_ROOT / "custom_components" / "mova_window_cleaner"

for pkg_name, pkg_path in (
    ("custom_components", REPO_ROOT / "custom_components"),
    ("custom_components.mova_window_cleaner", COMPONENT_DIR),
):
    if pkg_name not in sys.modules:
        mod = types.ModuleType(pkg_name)
        mod.__path__ = [str(pkg_path)]  # type: ignore[attr-defined]
        sys.modules[pkg_name] = mod

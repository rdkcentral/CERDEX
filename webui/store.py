"""Tiny JSON-backed persistence for devices and job history.

Kept deliberately simple (a lock + a JSON file) so there is no database to run.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

_lock = threading.RLock()


def _read(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_devices(path: Path) -> list[dict]:
    with _lock:
        return _read(path, [])


def save_devices(path: Path, devices: list[dict]) -> None:
    with _lock:
        _write(path, devices)


def load_jobs(path: Path) -> list[dict]:
    with _lock:
        return _read(path, [])


def save_jobs(path: Path, jobs: list[dict]) -> None:
    with _lock:
        _write(path, jobs)

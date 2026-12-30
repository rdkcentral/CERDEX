##########################################################################
# If not stated otherwise in this file or this component's LICENSE
# file the following copyright and licenses apply:
#
# Copyright 2026 RDK Management
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
##########################################################################

"""Runtime configuration for the CERDEX web UI.

All paths and behaviour can be overridden with environment variables so the same
app runs on the Ubuntu VM (where `tdk` is installed) and on a dev machine in
demo mode.
"""
from __future__ import annotations

import os
from pathlib import Path


def _truthy(value: str | None) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _first_existing(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-1]


# --- Directories -----------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent          # .../webui
REPO_ROOT = BASE_DIR.parent                          # repo root
DATA_DIR = Path(os.environ.get("CERDEX_UI_DATA", BASE_DIR / "data"))
RUNS_DIR = Path(os.environ.get("CERDEX_UI_RUNS", BASE_DIR / "runs"))

DEVICES_FILE = DATA_DIR / "devices.json"
JOBS_FILE = DATA_DIR / "jobs.json"

# Where suites and the module catalogue live. Prefer the installed location,
SUITES_DIR = Path(
    os.environ.get(
        "CERDEX_SUITES_DIR",
        _first_existing(
            [
                Path("/opt/tdk-runner/suites"),
                Path("/opt/cerdex/suites"),
                REPO_ROOT / "suites",
            ]
        ),
    )
)
MODULES_JSON = Path(
    os.environ.get(
        "CERDEX_MODULES_JSON",
        _first_existing(
            [
                Path("/opt/tdk-runner/tdk_modules.json"),
                Path("/opt/cerdex/tdk_modules.json"),
                REPO_ROOT / "tdk_modules.json",
            ]
        ),
    )
)

# --- tdk invocation --------------------------------------------------------
TDK_BIN = os.environ.get("TDK_BIN", "tdk")
USE_SUDO = _truthy(os.environ.get("CERDEX_UI_SUDO"))
# Demo mode: don't call the real tdk CLI, generate fake logs + a sample report.
FAKE = _truthy(os.environ.get("CERDEX_UI_FAKE"))

# Installed framework tree used to discover the scripts inside a module.
SCRIPTS_DIR = Path(os.environ.get("CERDEX_SCRIPTS_DIR", "/opt/tdkv_repo"))

# Device config files offered in the "Add device" dropdown.
DEVICE_CONFIG_DIR = Path(
    os.environ.get(
        "CERDEX_DEVICE_CONFIG_DIR",
        SCRIPTS_DIR / "framework" / "fileStore" / "tdkvRDKServiceConfig",
    )
)

# --- Web server ------------------------------------------------------------
HOST = os.environ.get("CERDEX_UI_HOST", "0.0.0.0")
PORT = int(os.environ.get("CERDEX_UI_PORT", "8700"))


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

##########################################################################
# If not stated otherwise in this file or this component's Licenses.txt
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

"""Discovery of the test catalogue: suites (suites/*.xml) and modules.

Names are validated against this catalogue before they are ever passed to the
`tdk` CLI, which prevents arbitrary values reaching the command line.
"""
from __future__ import annotations

import json
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from . import config

# One-off suites holding a subset of a real suite use this prefix so they are
# hidden from the suite list and can be cleaned up after the run.
TEMP_PREFIX = "_cerdex_tmp_"


def list_suites() -> list[dict]:
    """Return suites discovered from SUITES_DIR as {name, description, count}."""
    suites: list[dict] = []
    if not config.SUITES_DIR.exists():
        return suites
    for xml_path in sorted(config.SUITES_DIR.glob("*.xml")):
        if xml_path.stem.startswith(TEMP_PREFIX):
            continue
        description = ""
        count = 0
        try:
            root = ET.parse(xml_path).getroot()
            desc_el = root.find(".//description")
            if desc_el is not None and desc_el.text:
                description = desc_el.text.strip()
            count = len(root.findall(".//script_name"))
        except ET.ParseError:
            pass
        suites.append(
            {"name": xml_path.stem, "description": description, "count": count}
        )
    return suites


def suite_names() -> set[str]:
    return {s["name"] for s in list_suites()}


def suite_xml_path(name: str) -> Path | None:
    path = config.SUITES_DIR / f"{name}.xml"
    return path if path.exists() else None


def suite_scripts(name: str) -> list[str]:
    """Return the ordered list of script names inside a suite."""
    path = suite_xml_path(name)
    if path is None:
        return []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return []
    return [e.text.strip() for e in root.findall(".//script_name") if e.text and e.text.strip()]


def write_temp_suite(base_name: str, scripts: list[str]) -> str:
    """Create a one-off suite XML with only `scripts`; return its name.

    Reuses the suite mechanism `tdk` already supports, so running a subset is
    just running a (temporary) suite. The caller must delete it afterwards.
    """
    base = suite_xml_path(base_name)
    if base is None:
        raise ValueError(f"Unknown suite: {base_name}")
    tree = ET.parse(base)
    root = tree.getroot()
    keep = set(scripts)
    for scripts_el in root.iter("scripts"):
        for sn in list(scripts_el.findall("script_name")):
            if (sn.text or "").strip() not in keep:
                scripts_el.remove(sn)
    temp_name = f"{TEMP_PREFIX}{uuid.uuid4().hex[:8]}"
    tree.write(config.SUITES_DIR / f"{temp_name}.xml", encoding="UTF-8", xml_declaration=True)
    return temp_name


def remove_temp_suite(name: str) -> None:
    if not name.startswith(TEMP_PREFIX):
        return
    try:
        (config.SUITES_DIR / f"{name}.xml").unlink()
    except OSError:
        pass


def list_modules() -> list[dict]:
    """Return modules from tdk_modules.json as {name, config_files}."""
    if not config.MODULES_JSON.exists():
        return []
    try:
        data = json.loads(config.MODULES_JSON.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    return list(data.get("modules", []))


def module_names() -> set[str]:
    return {m["name"] for m in list_modules()}


# Discovered module scripts are cached per module for the process lifetime; the
# installed framework tree does not change while the app is running.
_module_scripts_cache: dict[str, list[str]] = {}


def module_scripts(module: str) -> list[str]:
    """Discover the .py scripts belonging to a module in the framework tree.

    Looks under SCRIPTS_DIR for files whose path contains a directory named
    after the module; falls back to a substring match. Returns sorted unique
    file names. Empty if the framework tree isn't present or nothing matches
    (the UI then offers manual entry).
    """
    if module not in module_names():
        return []
    if module in _module_scripts_cache:
        return _module_scripts_cache[module]

    base = config.SCRIPTS_DIR
    found: dict[str, bool] = {}
    if base.exists():
        target = module.lower()
        for path in base.rglob("*.py"):
            if path.name.startswith("_"):
                continue
            if target in {part.lower() for part in path.parts}:
                found[path.name] = True
        if not found:
            for path in base.rglob("*.py"):
                if path.name.startswith("_"):
                    continue
                if target in str(path).lower():
                    found[path.name] = True

    result = sorted(found)
    _module_scripts_cache[module] = result
    return result


# Reverse lookup (script name -> module), built from the framework tree. Lets a
# suite subset run via `--module/--script` instead of a temp suite XML.
_script_module_cache: dict[str, str] | None = None


def norm_script(name: str) -> str:
    """Normalise a script name for matching: drop a .py suffix, upper-case."""
    name = name.strip()
    if name.lower().endswith(".py"):
        name = name[:-3]
    return name.upper()


def script_module_map() -> dict[str, str]:
    """Map normalised script name -> owning module, discovered from the tree."""
    global _script_module_cache
    if _script_module_cache is not None:
        return _script_module_cache
    mapping: dict[str, str] = {}
    for module in module_names():
        for script in module_scripts(module):
            mapping.setdefault(norm_script(script), module)
    _script_module_cache = mapping
    return mapping


def module_for_script(name: str) -> str | None:
    return script_module_map().get(norm_script(name))

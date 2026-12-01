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

"""Read the .xlsx execution reports produced by `tdk run` for display.

Generic on purpose: it renders whatever rows/columns the first worksheet holds,
so it keeps working even if the report schema changes.
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from . import config


def find_reports(work_dir: Path) -> list[Path]:
    """Return all .xlsx reports produced inside a run's working directory."""
    reports_root = work_dir / "CSV_reports"
    if not reports_root.exists():
        return []
    return sorted(reports_root.rglob("*.xlsx"))


def _is_safe(path: Path) -> bool:
    """Guard against path traversal: only files inside RUNS_DIR are allowed."""
    try:
        path.resolve().relative_to(config.RUNS_DIR.resolve())
    except ValueError:
        return False
    return True


def read_report(path: Path) -> dict:
    """Parse an .xlsx into {headers, rows, summary} for the viewer template."""
    if not _is_safe(path) or not path.exists():
        raise ValueError("Report path is not allowed")

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows: list[list[str]] = []
    for row in ws.iter_rows(values_only=True):
        cells = ["" if c is None else str(c) for c in row]
        if any(cell.strip() for cell in cells):
            rows.append(cells)
    wb.close()

    headers: list[str] = rows[0] if rows else []
    body = rows[1:] if len(rows) > 1 else []

    # Best-effort pass/fail tally by scanning for a status-like column.
    passed = failed = 0
    status_idx = None
    for i, h in enumerate(headers):
        if "status" in h.strip().lower():
            status_idx = i
            break
    for r in body:
        value = (r[status_idx] if status_idx is not None and status_idx < len(r) else "").upper()
        if value in {"SUCCESS", "PASS", "PASSED"}:
            passed += 1
        elif value in {"FAILURE", "FAIL", "FAILED"}:
            failed += 1

    return {
        "headers": headers,
        "rows": body,
        "summary": {"total": len(body), "passed": passed, "failed": failed},
        "status_idx": status_idx,
    }

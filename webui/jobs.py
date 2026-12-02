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

"""Background job manager.

This is the part that answers the two hard questions:

* "What happens when the browser closes?"  Each run is executed as a detached
  server-side subprocess tracked by a JobManager thread. The browser only polls
  status, so closing (or reopening) it never affects a run.
* "How do I run several devices at once?"  Every job gets its own isolated
  working directory and its own OS process, so runs are naturally parallel and
  their logs/reports never collide.

Job state is persisted to jobs.json so history and reports survive a restart.
Process groups are stopped on server shutdown and recovered before interrupted
jobs release their device reservations.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from . import catalog, config, reports, store

_IP_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
# Matches ANSI/VT100 escape sequences (colours etc.) so logs display as plain text.
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# Verdict tokens on a script's result line.
_FAIL_RE = re.compile(r"\b(?:FAILURE|FAILED|FAIL)\b", re.IGNORECASE)
_PASS_RE = re.compile(r"\b(?:SUCCESS|PASSED|PASS)\b", re.IGNORECASE)
# tdk prints these after each script; its verdict is then final in Summary_<id>.txt.
_SCRIPT_DONE_RE = re.compile(r"(Successfully executed|Error executing)\s+(\S+)", re.IGNORECASE)
_SCRIPT_START_RE = re.compile(r"^⏳\s*(\S+)")
_XLSX_CELL_MAX = 32767  # Excel's per-cell character limit
_STEP_FAIL_RE = re.compile(r"\[STEP\s+\S+\s+END\]\s*Result:\s*FAILURE", re.IGNORECASE)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def valid_ip(ip: str) -> bool:
    if not _IP_RE.match(ip or ""):
        return False
    return all(0 <= int(p) <= 255 for p in ip.split("."))


def valid_port(port: str) -> bool:
    return str(port).isdigit() and 1 <= int(port) <= 65535


_PROCESS_TERM_TIMEOUT = 5
_PROCESS_KILL_TIMEOUT = 5
_ACTIVE_STATUSES = {"pending", "running", "stopping"}


class _ShutdownRequested(Exception):
    """Raised when a worker is prevented from launching another tdk command."""


class _ProcessGroupStillRunning(Exception):
    """Raised when a tdk process group could not be confirmed stopped."""


def _read_proc_stat(pid: int) -> tuple[str, int, str] | None:
    """Return state, process group, and start time for a Linux process."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    fields = stat[stat.rfind(")") + 2 :].split()
    if len(fields) < 20:
        return None
    return fields[0], int(fields[2]), fields[19]


def _read_process_identity(pid: int) -> tuple[int, str] | None:
    if sys.platform.startswith("linux"):
        stat = _read_proc_stat(pid)
        return (stat[1], stat[2]) if stat else None
    if os.name != "posix":
        return None
    try:
        result = subprocess.run(
            ["ps", "-o", "pgid=,lstart=", "-p", str(pid)],
            capture_output=True,
            check=False,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError("Could not verify process identity with ps.") from exc
    if result.returncode != 0:
        if result.stdout.strip() or result.stderr.strip():
            raise OSError("Could not verify process identity with ps.")
        return None
    if not result.stdout.strip():
        return None
    fields = result.stdout.strip().split(None, 1)
    if len(fields) != 2:
        raise OSError("Could not parse process identity from ps.")
    try:
        return int(fields[0]), fields[1]
    except ValueError as exc:
        raise OSError("Could not parse process identity from ps.") from exc


def _read_boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def _process_group_exists(pgid: int) -> bool:
    """Check for live group members, treating only zombies as already stopped."""
    if sys.platform.startswith("linux"):
        try:
            entries = os.scandir("/proc")
        except OSError:
            entries = None
        if entries is not None:
            with entries:
                for entry in entries:
                    if not entry.name.isdigit():
                        continue
                    try:
                        stat = _read_proc_stat(int(entry.name))
                    except (OSError, ValueError):
                        return True
                    if stat and stat[1] == pgid and stat[0] != "Z":
                        return True
            return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_for_process_group(pgid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while _process_group_exists(pgid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def _terminate_process_group(pgid: int, *, trusted: bool) -> bool:
    """Stop a process group and return only after it has no live members."""
    if not _process_group_exists(pgid):
        return True
    if not trusted and os.name != "posix":
        return False
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    if _wait_for_process_group(pgid, _PROCESS_TERM_TIMEOUT):
        return True
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return _wait_for_process_group(pgid, _PROCESS_KILL_TIMEOUT)


def _terminate_process(proc: subprocess.Popen, *, trusted: bool) -> bool:
    if os.name == "posix":
        return _terminate_process_group(proc.pid, trusted=trusted)
    if proc.poll() is not None:
        return True
    try:
        proc.terminate()
        proc.wait(timeout=_PROCESS_TERM_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=_PROCESS_KILL_TIMEOUT)
        except subprocess.TimeoutExpired:
            return False
    except OSError:
        return False
    return proc.poll() is not None


class DeviceBusyError(Exception):
    """Raised when a run is requested for a device that already has one active."""

    def __init__(self, job: dict) -> None:
        super().__init__("Device is busy")
        self.job = job


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, dict] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._cancelled: set[str] = set()
        self._shutdown_jobs: set[str] = set()
        self._shutting_down = False
        self._load()

    # -- persistence --------------------------------------------------------
    def _load(self) -> None:
        changed = False
        for job in store.load_jobs(config.JOBS_FILE):
            if job.get("status") in _ACTIVE_STATUSES:
                if job.get("status") == "pending":
                    self._mark_interrupted(job)
                    changed = True
                elif self._recover_process(job):
                    self._mark_interrupted(job)
                    changed = True
                else:
                    job["status"] = "stopping"
                    job["recovery_error"] = (
                        "Could not confirm the previous process stopped; "
                        "the device remains reserved."
                    )
                    self._log_recovery_issue(job, job["recovery_error"])
                    changed = True
            self._jobs[job["id"]] = job
        if changed:
            self._persist()

    @staticmethod
    def _mark_interrupted(job: dict) -> None:
        job["status"] = "interrupted"
        job["finished_at"] = job.get("finished_at") or _now()
        job.pop("process", None)
        job["process_starting"] = False
        job.pop("recovery_error", None)

    @staticmethod
    def _log_recovery_issue(job: dict, message: str) -> None:
        try:
            with Path(job["log_file"]).open("a", encoding="utf-8") as fh:
                fh.write(f"\n[cerdex-ui] WARNING: {message}\n")
        except OSError as exc:
            print(f"cerdex: could not record process recovery warning: {exc}", file=sys.stderr)

    def _recover_process(self, job: dict) -> bool:
        process = job.get("process")
        if not process:
            # A current-format job with no launch in progress has no child process.
            return "process_starting" in job and not job["process_starting"]
        if os.name != "posix":
            return False

        pid = process.get("pid")
        pgid = process.get("pgid")
        start_time = process.get("start_time")
        if (
            type(pid) is not int
            or type(pgid) is not int
            or pid <= 1
            or pgid != pid
            or not start_time
        ):
            return False
        if sys.platform.startswith("linux"):
            try:
                if process.get("boot_id") != _read_boot_id():
                    return bool(process.get("boot_id"))
            except OSError:
                return False
        try:
            identity = _read_process_identity(pid)
        except OSError:
            return False
        if identity and identity != (pgid, start_time):
            return False
        return _terminate_process_group(pgid, trusted=False)

    def shutdown(self) -> None:
        """Stop active tdk process groups before the web server exits."""
        with self._lock:
            self._shutting_down = True
            job_ids = [
                job_id for job_id, job in self._jobs.items()
                if job.get("status") in _ACTIVE_STATUSES
            ]
            self._shutdown_jobs.update(job_ids)
            procs = [(job_id, self._procs.get(job_id)) for job_id in job_ids]
            threads = [self._threads[job_id] for job_id in job_ids if job_id in self._threads]

        for job_id, proc in procs:
            if not proc:
                continue
            if not _terminate_process(proc, trusted=True):
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job:
                        job["status"] = "stopping"
                        job["recovery_error"] = (
                            "Could not confirm the process group stopped during shutdown."
                        )
                        self._persist()

        for thread in threads:
            thread.join(_PROCESS_TERM_TIMEOUT + _PROCESS_KILL_TIMEOUT + 2)

        with self._lock:
            for job_id in job_ids:
                job = self._jobs.get(job_id)
                if job and job.get("status") in _ACTIVE_STATUSES:
                    process = job.get("process")
                    if process and os.name == "posix":
                        proc = self._procs.get(job_id)
                        stopped = (
                            _terminate_process(proc, trusted=True)
                            if proc
                            else self._recover_process(job)
                        )
                    elif process:
                        proc = self._procs.get(job_id)
                        stopped = bool(proc and _terminate_process(proc, trusted=True))
                    else:
                        stopped = (
                            "process_starting" in job
                            and not job["process_starting"]
                        )
                    if stopped:
                        self._mark_interrupted(job)
                    else:
                        job["status"] = "stopping"
                        job["recovery_error"] = (
                            "Could not confirm the process group stopped during shutdown."
                        )
            self._persist()

    def _persist(self) -> None:
        ordered = sorted(
            self._jobs.values(), key=lambda j: j["created_at"], reverse=True
        )
        store.save_jobs(config.JOBS_FILE, ordered)

    # -- queries ------------------------------------------------------------
    def list_jobs(self) -> list[dict]:
        with self._lock:
            return sorted(
                (dict(j) for j in self._jobs.values()),
                key=lambda j: j["created_at"],
                reverse=True,
            )

    def get_job(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def read_log(self, job_id: str, offset: int = 0) -> tuple[str, int]:
        job = self.get_job(job_id)
        if not job:
            return "", offset
        log_path = Path(job["log_file"])
        if not log_path.exists():
            return "", offset
        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
            fh.seek(offset)
            chunk = fh.read()
            return strip_ansi(chunk), fh.tell()

    # -- lifecycle ----------------------------------------------------------
    def start_job(self, spec: dict) -> dict:
        """spec: device fields + run selection. Returns the created job.

        Raises DeviceBusyError if the device already has an active run, so two
        runs never collide on the same physical device.
        """
        ip = spec["ip"]
        port = str(spec["port"])
        with self._lock:
            if self._shutting_down:
                raise RuntimeError("The web server is shutting down.")
            key = f"{ip}:{port}"
            for job in self._jobs.values():
                if job["status"] in _ACTIVE_STATUSES and f"{job['ip']}:{job['port']}" == key:
                    raise DeviceBusyError(dict(job))
            job_id = uuid.uuid4().hex[:12]
            work_dir = config.RUNS_DIR / job_id
            log_file = work_dir / "run.log"
            job = {
                "id": job_id,
                "device_name": spec.get("device_name", ""),
                "ip": ip,
                "port": port,
                "conf_name": spec.get("conf_name", ""),
                "run_type": spec["run_type"],          # "suite" | "module"
                "target": spec["target"],              # suite name or module name
                "scripts": list(spec.get("scripts") or []),  # subset of a suite, if any
                "status": "pending",
                "created_at": _now(),
                "started_at": "",
                "finished_at": "",
                "return_code": None,
                "work_dir": str(work_dir),
                "log_file": str(log_file),
                "reports": [],
                "summary": {"total": 0, "passed": 0, "failed": 0},
                "process_starting": False,
            }
            self._jobs[job_id] = job
            self._persist()

        work_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if self._shutting_down:
                self._mark_interrupted(job)
                self._persist()
                return dict(job)
            thread = threading.Thread(target=self._run, args=(job_id,), daemon=True)
            self._threads[job_id] = thread
            thread.start()
        return dict(job)

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            proc = self._procs.get(job_id)
            job = self._jobs.get(job_id)
            if not job or job["status"] not in {"pending", "running"}:
                return False
            self._cancelled.add(job_id)  # remembered so _run marks it "cancelled"
        if not proc:
            return True
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            else:
                proc.terminate()
        except (ProcessLookupError, OSError):
            return False
        return True

    # -- worker -------------------------------------------------------------
    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            self._jobs[job_id].update(fields)
            self._persist()

    def _run(self, job_id: str) -> None:
        job = self.get_job(job_id)
        work_dir = Path(job["work_dir"])
        log_file = Path(job["log_file"])
        with self._lock:
            if self._shutting_down:
                self._shutdown_jobs.add(job_id)
                self._mark_interrupted(self._jobs[job_id])
                self._persist()
                self._shutdown_jobs.discard(job_id)
                return
        self._update(job_id, status="running", started_at=_now())

        counters = {"passed": 0, "failed": 0, "pos": 0, "buf": "",
                    "results": [], "counted": set(), "known_norm": [],
                    "work_dir": work_dir, "step_failed": False}
        try:
            if config.FAKE:
                rc = self._run_fake(job, work_dir, log_file)
            else:
                rc = self._run_tdk(job, work_dir, log_file, counters)
        except _ShutdownRequested:
            self._update(
                job_id,
                status="interrupted",
                finished_at=_now(),
                process_starting=False,
            )
            with self._lock:
                self._shutdown_jobs.discard(job_id)
            return
        except _ProcessGroupStillRunning as exc:
            message = str(exc)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"\n[cerdex-ui] WARNING: {message}\n")
            self._update(job_id, status="stopping", recovery_error=message)
            return
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"\n[cerdex-ui] ERROR: {exc}\n")
            with self._lock:
                was_cancelled = job_id in self._cancelled
                was_shutdown = job_id in self._shutdown_jobs
                process_active = bool(
                    self._jobs[job_id].get("process")
                    or self._jobs[job_id].get("process_starting")
                )
                if not process_active:
                    self._procs.pop(job_id, None)
                self._cancelled.discard(job_id)
            if process_active:
                self._update(
                    job_id,
                    status="stopping",
                    recovery_error=str(exc),
                )
                return
            found, summary = self._collect_reports(job, work_dir, counters, was_cancelled)
            self._update(
                job_id,
                status=(
                    "interrupted" if was_shutdown else
                    "cancelled" if was_cancelled else "error"
                ),
                finished_at=_now(),
                return_code=-1,
                reports=found,
                summary=summary,
            )
            with self._lock:
                self._shutdown_jobs.discard(job_id)
            return

        with self._lock:
            was_cancelled = job_id in self._cancelled
            was_shutdown = job_id in self._shutdown_jobs
            self._procs.pop(job_id, None)
            self._cancelled.discard(job_id)

        found, summary = self._collect_reports(job, work_dir, counters, was_cancelled)

        if was_shutdown:
            status = "interrupted"
        elif was_cancelled:
            # Preserve whatever completed before cancellation; don't call it an error.
            status = "cancelled"
        else:
            status = "passed" if rc == 0 and summary["failed"] == 0 else "failed"
            if rc != 0 and summary["total"] == 0:
                status = "error"
        self._update(
            job_id,
            status=status,
            finished_at=_now(),
            return_code=rc,
            reports=found,
            summary=summary,
        )
        with self._lock:
            self._shutdown_jobs.discard(job_id)

    def _scan_counts(self, job_id: str, log_path: Path, pos: int, counters: dict) -> int:
        """Read new log bytes from `pos`, tally PASS/FAIL lines, push live summary."""
        try:
            with open(log_path, "rb") as fh:
                fh.seek(pos)
                data = fh.read()
                new_pos = fh.tell()
        except OSError:
            return pos
        buf = counters.get("buf", "") + data.decode("utf-8", "replace")
        lines = buf.split("\n")
        counters["buf"] = lines.pop()  # keep the incomplete trailing line
        known = counters.get("known_norm") or []
        counted = counters["counted"]
        changed = False
        for raw in lines:
            clean = strip_ansi(raw).strip()
            if not clean:
                continue
            up = clean.upper()
            start = _SCRIPT_START_RE.match(clean)
            if start:
                counters["step_failed"] = False
                key = catalog.norm_script(start.group(1))
                counters["current"] = next((d for k, d in known if k == key), start.group(1))
                continue
            if _STEP_FAIL_RE.search(clean):
                counters["step_failed"] = True
                continue
            done = _SCRIPT_DONE_RE.search(clean)
            if done:
                # Per-script completion line: resolve the verdict now so counts
                # update as each script finishes, not only at the final table.
                key = catalog.norm_script(done.group(2))
                matched = next(((k, d) for k, d in known if k == key), None)
                if not matched or matched[0] in counted:
                    continue
                if done.group(1).lower().startswith("error"):
                    verdict = "FAILURE"
                else:
                    verdict = self._summary_verdict(counters["work_dir"], key) or (
                        "FAILURE" if counters["step_failed"] else "SUCCESS")
            elif _FAIL_RE.search(up):
                verdict = "FAILURE"
            elif _PASS_RE.search(up):
                verdict = "SUCCESS"
            else:
                continue
            if not done:
                # Only count a verdict on a line that also names a known script, once
                # per script. This ignores tdk's setup/connection SUCCESS lines.
                matched = next(((k, d) for k, d in known if k and k in up), None)
                if not matched or matched[0] in counted:
                    continue
            counted.add(matched[0])
            counters["results"].append((matched[1], verdict))
            if verdict == "SUCCESS":
                counters["passed"] += 1
            else:
                counters["failed"] += 1
            changed = True
        if changed:
            self._update(
                job_id,
                summary={
                    "total": counters["passed"] + counters["failed"],
                    "passed": counters["passed"],
                    "failed": counters["failed"],
                },
            )
        return new_pos

    @staticmethod
    def _summary_verdict(work_dir: Path | None, script_norm: str) -> str | None:
        """Read a script's verdict from tdk's in-progress Summary_<id>.txt, if present."""
        if not work_dir:
            return None
        try:
            files = sorted(Path(work_dir).glob("Summary_*.txt"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return None
        for path in files:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                name, sep, status = line.partition(":")
                if sep and catalog.norm_script(name) == script_norm:
                    return "FAILURE" if "FAIL" in status.upper() else "SUCCESS"
        return None

    def _spawn(self, job_id: str, argv: list[str], work_dir: Path, log_fh, log_path: Path,
               counters: dict) -> int:
        popen_kwargs = dict(cwd=str(work_dir), stdout=log_fh, stderr=subprocess.STDOUT)
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True  # own process group for cancel
        with self._lock:
            if self._shutting_down:
                raise _ShutdownRequested
            job = self._jobs[job_id]
            job["process_starting"] = True
            self._persist()
            try:
                proc = subprocess.Popen(argv, **popen_kwargs)
            except Exception:
                job["process_starting"] = False
                self._persist()
                raise
            self._procs[job_id] = proc
            try:
                identity = _read_process_identity(proc.pid) if os.name == "posix" else None
            except (OSError, ValueError):
                identity = None
            try:
                boot_id = _read_boot_id() if sys.platform.startswith("linux") else None
            except OSError:
                boot_id = None
            job["process"] = {
                "pid": proc.pid,
                "pgid": proc.pid if os.name == "posix" else None,
                "start_time": identity[1] if identity else None,
                "boot_id": boot_id,
            }
            job["process_starting"] = False
            self._persist()
        while proc.poll() is None:
            counters["pos"] = self._scan_counts(job_id, log_path, counters["pos"], counters)
            time.sleep(0.5)
        counters["pos"] = self._scan_counts(job_id, log_path, counters["pos"], counters)
        return_code = proc.wait()
        if not _terminate_process(proc, trusted=True):
            raise _ProcessGroupStillRunning(
                f"Could not confirm process group {proc.pid} stopped."
            )
        with self._lock:
            self._procs.pop(job_id, None)
            job = self._jobs[job_id]
            job.pop("process", None)
            job["process_starting"] = False
            self._persist()
        return return_code

    def _build_runs(self, job: dict, prefix: list[str]) -> tuple[list[list[str]], list[str], str | None]:
        """Build the tdk run command(s).

        Returns (list of argv, known script names, temp suite name or None).
        A suite subset is run via --module/--script by mapping each script to its
        module, which avoids writing a temp suite into the protected suites dir.
        """
        run_type = job["run_type"]
        target = job["target"]
        subset = job.get("scripts") or []

        if run_type == "module":
            argv = prefix + [config.TDK_BIN, "run", "--module", target]
            if subset:
                for script in subset:
                    argv += ["--script", script]
            else:
                argv += ["--all"]
            argv += ["--assume-yes"]
            return [argv], (subset or catalog.module_scripts(target)), None

        full = catalog.suite_scripts(target)
        if not subset or set(subset) == set(full):
            argv = prefix + [config.TDK_BIN, "run", "--suite", target, "--assume-yes"]
            return [argv], (subset or full), None

        # Suite subset: prefer --module/--script (no temp file, no write perms).
        groups: dict[str, list[str]] = {}
        unmapped: list[str] = []
        for script in subset:
            module = catalog.module_for_script(script)
            if module:
                groups.setdefault(module, []).append(script)
            else:
                unmapped.append(script)

        if groups and not unmapped:
            runs: list[list[str]] = []
            for module, scripts in groups.items():
                argv = prefix + [config.TDK_BIN, "run", "--module", module]
                for script in scripts:
                    argv += ["--script", script if script.lower().endswith(".py") else f"{script}.py"]
                argv += ["--assume-yes"]
                runs.append(argv)
            return runs, subset, None

        # Fallback when scripts can't be mapped: temporary suite (needs write access).
        temp = catalog.write_temp_suite(target, subset)
        return [prefix + [config.TDK_BIN, "run", "--suite", temp, "--assume-yes"]], subset, temp

    def _collect_reports(self, job: dict, work_dir: Path, counters: dict,
                         was_cancelled: bool) -> tuple[list[str], dict]:
        """Gather tdk's reports and add a partial one for anything they don't cover.

        tdk writes its report only when a run finishes, so after a cancel (or in
        a multi-module subset, for the module that was cut short) the completed
        and interrupted scripts would otherwise be missing from the job.
        """
        found = [str(p) for p in reports.find_reports(work_dir)]
        summary = dict(self.get_job(job["id"])["summary"])
        agg = {"total": 0, "passed": 0, "failed": 0}
        ok = False
        covered: set[str] = set()
        # A multi-module subset writes one report per module; sum them all.
        for report_path in found:
            try:
                data = reports.read_report(Path(report_path))
            except ValueError:
                continue
            for key in ("total", "passed", "failed"):
                agg[key] += data["summary"][key]
            ok = True
            name_idx = next((i for i, h in enumerate(data["headers"])
                             if "name" in h.strip().lower()), None)
            if name_idx is not None:
                covered.update(catalog.norm_script(r[name_idx]) for r in data["rows"]
                               if name_idx < len(r))

        pending = [(n, s) for n, s in counters["results"] if catalog.norm_script(n) not in covered]
        interrupted = counters.get("current") if was_cancelled else None
        if interrupted and (catalog.norm_script(interrupted) in covered
                            or any(catalog.norm_script(n) == catalog.norm_script(interrupted)
                                   for n, _ in counters["results"])):
            interrupted = None

        if pending or interrupted:
            synth = self._write_partial_report(job, work_dir, pending, interrupted)
            if synth:
                found.append(synth)
                for _, status in pending:
                    agg["total"] += 1
                    agg["passed" if status == "SUCCESS" else "failed"] += 1
                ok = ok or bool(pending)
        if ok:
            summary = agg
        return found, summary

    def _script_log(self, job: dict, work_dir: Path, name: str) -> str:
        """Return a script's log: tdk's per-script file, else its run.log section."""
        stem = catalog.norm_script(name)
        text = ""
        try:
            candidates = [p for p in (work_dir / "Logs").rglob("*.log")
                          if p.stem.upper().rsplit("_", 1)[0] == stem]
            if candidates:
                newest = max(candidates, key=lambda p: p.stat().st_mtime)
                text = newest.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if not text.strip():
            text = self._run_log_section(Path(job["log_file"]), stem)
        text = ILLEGAL_CHARACTERS_RE.sub("", strip_ansi(text))
        if len(text) > _XLSX_CELL_MAX:
            note = "[cerdex-ui] log truncated, showing the end; see Logs/ for the full file\n"
            text = note + text[-(_XLSX_CELL_MAX - len(note)):]
        return text

    @staticmethod
    def _run_log_section(log_path: Path, stem: str) -> str:
        try:
            lines = strip_ansi(log_path.read_text(encoding="utf-8", errors="replace")).splitlines()
        except OSError:
            return ""
        out: list[str] = []
        inside = False
        for line in lines:
            clean = line.strip()
            start = _SCRIPT_START_RE.match(clean)
            if start:
                if inside:
                    break
                inside = catalog.norm_script(start.group(1)) == stem
                continue
            if inside:
                if _SCRIPT_DONE_RE.search(clean) or "EXECUTION SUMMARY" in clean:
                    break
                out.append(line)
        return "\n".join(out).strip("\n=")

    def _write_partial_report(self, job: dict, work_dir: Path, results: list,
                              interrupted: str | None = None) -> str | None:
        """Write an .xlsx of finished (and interrupted) scripts, matching tdk's columns."""
        try:
            report_dir = work_dir / "CSV_reports" / job["target"]
            report_dir.mkdir(parents=True, exist_ok=True)
            wb = Workbook()
            ws = wb.active
            ws.title = "Test Results"
            ws.append(["Sl.No", "ScriptName", "Status", "Log"])
            rows = list(results) + ([(interrupted, "CANCELLED")] if interrupted else [])
            for i, (name, status) in enumerate(rows, 1):
                ws.append([i, name, status, self._script_log(job, work_dir, name)])
            path = report_dir / f"TDK_PartialResult_{job['id']}.xlsx"
            wb.save(path)
            return str(path)
        except OSError:
            return None

    def _run_tdk(self, job: dict, work_dir: Path, log_file: Path, counters: dict) -> int:
        prefix = ["sudo"] if config.USE_SUDO else []
        setup = prefix + [
            config.TDK_BIN, "setup",
            "--ip", job["ip"],
            "--port", job["port"],
            "--overwrite",
        ]
        if job.get("conf_name"):
            setup += ["--conf-name", job["conf_name"]]

        runs, known, temp_suite = self._build_runs(job, prefix)
        # Known script names let the live counter attribute verdicts to scripts.
        norm = [(catalog.norm_script(s), s) for s in known]
        norm.sort(key=lambda t: len(t[0]), reverse=True)
        counters["known_norm"] = norm

        try:
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(f"[cerdex-ui] $ {' '.join(setup)}\n")
                fh.flush()
                rc = self._spawn(job["id"], setup, work_dir, fh, log_file, counters)
                if rc != 0:
                    fh.write(f"\n[cerdex-ui] setup failed (rc={rc}); aborting run.\n")
                    return rc
                overall = 0
                for argv in runs:
                    fh.write(f"\n[cerdex-ui] $ {' '.join(argv)}\n")
                    fh.flush()
                    rc = self._spawn(job["id"], argv, work_dir, fh, log_file, counters)
                    if rc != 0:
                        overall = rc
                    if job["id"] in self._cancelled:
                        break
                return overall
        finally:
            if temp_suite:
                catalog.remove_temp_suite(temp_suite)

    def _run_fake(self, job: dict, work_dir: Path, log_file: Path) -> int:
        """Demo mode: simulate a run and emit a small sample .xlsx report."""
        names = job.get("scripts") or [
            "RDKV_CERT_AVS_AV_Input",
            "RDKV_CERT_AVS_Activity_Monitor",
            "RDKV_CERT_AVS_AppManager",
            "RDKV_CERT_AVS_AppStorageManager",
        ]
        names = names[:8]
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write("[cerdex-ui] DEMO MODE — no real tdk call\n")
            fh.write(f"[cerdex-ui] device {job['ip']}:{job['port']} "
                     f"target={job['run_type']}:{job['target']}\n\n")
            fh.flush()
            results = []
            passed = failed = 0
            for i, name in enumerate(names, 1):
                if job["id"] in self._cancelled or job["id"] in self._shutdown_jobs:
                    fh.write("\n[cerdex-ui] cancelled — stopping early.\n")
                    fh.flush()
                    break
                time.sleep(0.9)  # simulate work so parallelism is visible
                status = "FAILURE" if i == 2 else "SUCCESS"
                results.append((f"{i:02d}", name, status))
                icon = "PASS" if status == "SUCCESS" else "FAIL"
                fh.write(f"[{i}/{len(names)}] {name}\n  \x1b[32m{icon}\x1b[0m\n")
                fh.flush()
                if status == "SUCCESS":
                    passed += 1
                else:
                    failed += 1
                self._update(job["id"], summary={"total": passed + failed,
                                                 "passed": passed, "failed": failed})

        # Emit a report for whatever completed (even a partial, cancelled run).
        report_dir = work_dir / "CSV_reports" / job["target"]
        report_dir.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.append(["TESTCASE ID", "TESTCASE NAME", "STATUS"])
        for row in results:
            ws.append(list(row))
        wb.save(report_dir / f"TDK_ExecutionResult_{job['id']}.xlsx")
        return 0


manager = JobManager()

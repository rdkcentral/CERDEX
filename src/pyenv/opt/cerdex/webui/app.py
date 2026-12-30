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

"""Flask application for the CERDEX web UI.

Start it through the CERDEX launcher (see README.md, "Web UI"):

    ./cerdex.py --ui                         # against the real tdk CLI
    ./cerdex.py --ui --demo                  # demo mode (no tdk required)
"""
from __future__ import annotations

import signal
import uuid
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from . import catalog, config, reports, store
from .jobs import DeviceBusyError, manager, valid_ip, valid_port

app = Flask(__name__)
app.secret_key = "cerdex-ui-local"  # local tool; not exposed to the internet


@app.context_processor
def inject_globals() -> dict:
    return {"fake_mode": config.FAKE}


STATUS_LABELS = {"passed": "SUCCESS", "failed": "FAILURE"}


@app.template_filter("status_label")
def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, (status or "").upper())


# --- Devices ---------------------------------------------------------------
@app.route("/")
def index():
    return redirect(url_for("devices"))


def list_device_configs() -> list[str]:
    try:
        return sorted(
            p.name for p in config.DEVICE_CONFIG_DIR.iterdir()
            if p.is_file() and p.suffix == ".config"
        )
    except OSError:
        return []


@app.route("/devices")
def devices():
    return render_template(
        "devices.html",
        devices=store.load_devices(config.DEVICES_FILE),
        device_configs=list_device_configs(),
    )


@app.route("/devices/add", methods=["POST"])
def add_device():
    name = request.form.get("name", "").strip()
    ip = request.form.get("ip", "").strip()
    port = request.form.get("port", "9998").strip() or "9998"
    conf_name = request.form.get("conf_name", "").strip()

    if not name or not valid_ip(ip) or not valid_port(port):
        flash("Enter a name, a valid IPv4 address and a port (1-65535).", "error")
        return redirect(url_for("devices"))
    if conf_name and conf_name not in list_device_configs():
        flash(f"Unknown device config file '{conf_name}'.", "error")
        return redirect(url_for("devices"))

    items = store.load_devices(config.DEVICES_FILE)
    items.append(
        {
            "id": uuid.uuid4().hex[:8],
            "name": name,
            "ip": ip,
            "port": port,
            "conf_name": conf_name,
        }
    )
    store.save_devices(config.DEVICES_FILE, items)
    flash(f"Device '{name}' added.", "ok")
    return redirect(url_for("devices"))


@app.route("/devices/<device_id>/delete", methods=["POST"])
def delete_device(device_id: str):
    items = [d for d in store.load_devices(config.DEVICES_FILE) if d["id"] != device_id]
    store.save_devices(config.DEVICES_FILE, items)
    return redirect(url_for("devices"))


# --- Run -------------------------------------------------------------------
@app.route("/run")
def run_form():
    return render_template(
        "run.html",
        devices=store.load_devices(config.DEVICES_FILE),
        suites=catalog.list_suites(),
        modules=catalog.list_modules(),
    )


@app.route("/run", methods=["POST"])
def run_submit():
    device_id = request.form.get("device_id", "")
    run_type = request.form.get("run_type", "suite")
    target = request.form.get("target", "").strip()

    device = next(
        (d for d in store.load_devices(config.DEVICES_FILE) if d["id"] == device_id),
        None,
    )
    if not device:
        flash("Select a device first.", "error")
        return redirect(url_for("run_form"))

    if run_type == "suite" and target not in catalog.suite_names():
        flash("Unknown suite selected.", "error")
        return redirect(url_for("run_form"))
    if run_type == "module" and target not in catalog.module_names():
        flash("Unknown module selected.", "error")
        return redirect(url_for("run_form"))

    # Optional subset of scripts to run.
    scripts: list[str] = []
    if run_type == "suite" and request.form.get("scripts_present") == "1":
        valid = set(catalog.suite_scripts(target))
        selected = [s for s in request.form.getlist("scripts") if s in valid]
        if not selected:
            flash("Select at least one script to run.", "error")
            return redirect(url_for("run_form"))
        if set(selected) != valid:
            scripts = selected  # a genuine subset; full selection runs the whole suite
    elif run_type == "module":
        discovered = set(catalog.module_scripts(target))
        selected = [
            "".join(ch for ch in s.strip() if ch.isalnum() or ch in "._-")
            for s in request.form.getlist("module_scripts_sel")
        ]
        selected = [s for s in selected if s]
        if discovered:
            # A picker was shown: require a choice; all selected means run everything.
            chosen = [s for s in selected if s in discovered]
            if not chosen:
                flash("Select at least one script to run.", "error")
                return redirect(url_for("run_form"))
            if set(chosen) != discovered:
                scripts = chosen
        else:
            # No picker available: free-text names (one per line or comma-separated).
            raw = request.form.get("module_scripts", "")
            for part in raw.replace(",", "\n").splitlines():
                cleaned = "".join(ch for ch in part.strip() if ch.isalnum() or ch in "._-")
                if cleaned:
                    scripts.append(cleaned)

    try:
        job = manager.start_job(
            {
                "device_name": device["name"],
                "ip": device["ip"],
                "port": device["port"],
                "conf_name": device.get("conf_name", ""),
                "run_type": run_type,
                "target": target,
                "scripts": scripts,
            }
        )
    except DeviceBusyError as busy:
        active = busy.job
        flash(
            f"A run is already in progress on {device['name']} "
            f"({active['run_type']}: {active['target']}). "
            f"Wait for it to finish or cancel it before starting another.",
            "error",
        )
        return redirect(url_for("job_detail", job_id=active["id"]))

    if scripts:
        source = "suite" if run_type == "suite" else "module"
        label = f"{len(scripts)} script(s) from {source} '{target}'"
    else:
        label = f"{run_type} '{target}'"
    flash(f"Started {label} on {device['name']}.", "ok")
    return redirect(url_for("job_detail", job_id=job["id"]))


@app.route("/api/suites/<name>/scripts")
def api_suite_scripts(name: str):
    if name not in catalog.suite_names():
        abort(404)
    return jsonify(catalog.suite_scripts(name))


@app.route("/api/modules/<name>/scripts")
def api_module_scripts(name: str):
    if name not in catalog.module_names():
        abort(404)
    return jsonify(catalog.module_scripts(name))



# --- Jobs ------------------------------------------------------------------
@app.route("/jobs")
def jobs_list():
    return render_template("jobs.html", jobs=manager.list_jobs())


@app.route("/jobs/<job_id>")
def job_detail(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        abort(404)
    return render_template("job_detail.html", job=job)


@app.route("/jobs/<job_id>/cancel", methods=["POST"])
def job_cancel(job_id: str):
    manager.cancel_job(job_id)
    return redirect(url_for("job_detail", job_id=job_id))


@app.route("/api/jobs")
def api_jobs():
    return jsonify(manager.list_jobs())


@app.route("/api/jobs/<job_id>")
def api_job(job_id: str):
    job = manager.get_job(job_id)
    if not job:
        abort(404)
    return jsonify(job)


@app.route("/api/jobs/<job_id>/log")
def api_job_log(job_id: str):
    offset = request.args.get("offset", default=0, type=int)
    chunk, new_offset = manager.read_log(job_id, offset)
    return jsonify({"chunk": chunk, "offset": new_offset})


# --- Reports ---------------------------------------------------------------
@app.route("/reports")
def reports_list():
    items = []
    for job in manager.list_jobs():
        for path in job.get("reports", []):
            items.append(
                {
                    "job_id": job["id"],
                    "device_name": job.get("device_name", ""),
                    "target": job.get("target", ""),
                    "created_at": job.get("created_at", ""),
                    "path": path,
                    "name": Path(path).name,
                }
            )
    return render_template("reports.html", items=items)


def _validated_report_path(raw: str) -> Path:
    path = Path(raw).resolve()
    try:
        path.relative_to(config.RUNS_DIR.resolve())
    except ValueError:
        abort(403)
    if not path.exists():
        abort(404)
    return path


@app.route("/reports/view")
def report_view():
    path = _validated_report_path(request.args.get("path", ""))
    try:
        data = reports.read_report(path)
    except ValueError:
        abort(403)
    return render_template("report_detail.html", report=data, path=str(path), name=path.name)


@app.route("/reports/download")
def report_download():
    path = _validated_report_path(request.args.get("path", ""))
    return send_file(path, as_attachment=True, download_name=path.name)


def main() -> None:
    config.ensure_dirs()

    def stop_on_sigterm(signum, _frame):
        raise SystemExit(128 + signum)

    previous_sigterm = signal.signal(signal.SIGTERM, stop_on_sigterm)
    try:
        try:
            app.run(host=config.HOST, port=config.PORT, threaded=True)
        finally:
            manager.shutdown()
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()

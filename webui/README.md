# CERDEX Web UI

A lightweight web front‑end for CERDEX. It is a small Flask app that **wraps the
existing `tdk` command‑line tool** — no Java, no microservices, no database. You
add devices, launch a suite or module, watch progress live, and view the `.xlsx`
reports, all from a browser.

## Why it behaves like the old Java tool

The two things you were unsure about are handled on the **server**, not in the
browser:

* **Closing the browser does not stop a run.** When you click *Start run*, the
  server launches `tdk` as a background process and returns immediately. The
  browser only *polls* for status. Close the tab, reboot your laptop, come
  back later — the run keeps going and the Jobs page shows its live state.
* **Multiple devices at once.** Every run gets its own isolated working
  directory and its own OS process, so you can start runs on many devices and
  they execute in parallel without their logs or reports colliding.

Job history is saved to `data/jobs.json`, so finished runs and their reports
survive a restart of the web server. (A server restart does stop any *in‑flight*
runs — those are marked `interrupted`.)

## Requirements

* The machine where CERDEX/`tdk` is installed (the Ubuntu VM), or any machine
  for demo mode.
* Python 3.10+.

## Install

On modern Ubuntu (Python 3.11+ enforces PEP 668), install into a virtual
environment so you don't touch the system Python:

```bash
# from the repository root
python3 -m venv .venv
source .venv/bin/activate
pip install -r webui/requirements.txt      # flask + openpyxl
```

> Re-activate the venv (`source .venv/bin/activate`) in each new shell before
> starting the app.

## Important: where to run it from

Always start the app from the **repository root** (the folder that *contains*
`webui/`) — never from inside `webui/`. `webui` is a Python package, so:

```bash
cd ~/Downloads/CERDEX-main      # the folder that contains webui/
python -m webui.app
```

If you run it from inside `webui/` you'll get
`ModuleNotFoundError: No module named 'webui'`. Check with `pwd` — it must end
in the repo folder, not `/webui`.

## Run against the real tdk CLI (on the Ubuntu VM)

```bash
# from the repository root, with the venv activated
python -m webui.app
```

Then open `http://<vm-ip>:8700`.

If your `tdk run` needs root, either run the app with enough privileges or set:

```bash
CERDEX_UI_SUDO=1 python -m webui.app
```

> **Suite files:** the app looks for suite XMLs in `/opt/tdk-runner/suites`,
> then `/opt/cerdex/suites`, then this repo's `suites/`. Make sure the suites
> are in one of those locations and are readable by the user running the app
> (or point `CERDEX_SUITES_DIR` at your own folder).


## Try it on your laptop first (demo mode)

Demo mode never calls `tdk`; it simulates a run and writes a small sample
report, so you can click through Devices → Run → Jobs → Reports and see how it
feels (including parallel runs and browser‑close behaviour).

Run from the repository root:

```bash
CERDEX_UI_FAKE=1 python -m webui.app
```

Open `http://localhost:8700`, add a couple of devices, and start runs on each.

## Configuration (environment variables)

| Variable | Default | Purpose |
|----------|---------|---------|
| `CERDEX_UI_HOST` | `0.0.0.0` | Bind address |
| `CERDEX_UI_PORT` | `8700` | Web UI port |
| `CERDEX_UI_FAKE` | off | Demo mode (no real `tdk`) |
| `CERDEX_UI_SUDO` | off | Prefix `tdk` calls with `sudo` |
| `TDK_BIN` | `tdk` | Path to the `tdk` binary |
| `CERDEX_SCRIPTS_DIR` | `/opt/tdkv_repo` | Framework tree scanned to list a module's scripts |
| `CERDEX_SUITES_DIR` | `/opt/tdk-runner/suites`, `/opt/cerdex/suites`, or repo `suites/` | Suite XML files |
| `CERDEX_MODULES_JSON` | `/opt/tdk-runner/tdk_modules.json`, `/opt/cerdex/tdk_modules.json`, or repo copy | Module catalogue |
| `CERDEX_UI_DATA` | `webui/data` | Devices + job history |
| `CERDEX_UI_RUNS` | `webui/runs` | Per‑run working dirs, logs, reports |

## How a run maps to `tdk`

For each run the server creates `runs/<job-id>/` and executes, inside it:

```bash
tdk setup --ip <ip> --port <port> [--conf-name <file>] --overwrite
tdk run --suite <suite> --assume-yes          # or: --module <name> --all --assume-yes
```

Reports land in `runs/<job-id>/CSV_reports/**/*.xlsx` and are listed in the UI.

### Running a subset of a suite's scripts

When you select a suite the UI lists its scripts as a checklist. If you uncheck
some, the server runs the chosen scripts **directly through their modules** —
it maps each script to its module (using the framework tree) and runs
`tdk run --module <m> --script a.py --script b.py --assume-yes`, grouping by
module when a subset spans several. This needs **no write access** to the suites
directory.

If a script can't be mapped (the framework tree isn't available), it falls back
to writing a temporary suite file (`_cerdex_tmp_*.xml`) into the suites
directory, which then requires that directory to be writable. Selecting every
script simply runs `tdk run --suite <name>`.

### Running individual scripts of a module

When you pick **Full module**, the UI tries to list the module's scripts (from
the framework tree) as a checklist with a filter box — uncheck any to run a
subset, or keep all checked to run everything:

```bash
tdk run --module <name> --all --assume-yes                       # all selected
tdk run --module <name> --script A.py --script B.py --assume-yes  # a subset
```

Script discovery scans `CERDEX_SCRIPTS_DIR` (default `/opt/tdkv_repo`) for
`.py` files under a directory named after the module. If that tree isn't present
or the layout differs, the picker falls back to a text box where you type the
names manually. Point `CERDEX_SCRIPTS_DIR` at the correct folder if needed.

### Live progress

Passed/Failed counters update live as each script reports its result in the log.
A verdict (`SUCCESS`/`FAILURE`) is only counted when the line also names a known
script, so `tdk`'s setup/connection messages don't inflate the count. The final
figures are reconciled against the generated Excel report, and ANSI colour codes
are stripped from the log shown in the UI.

If a run is **cancelled** part-way, its status becomes `cancelled` (not error)
and a partial report (`TDK_PartialResult_<job>.xlsx`) is generated for every
script not already covered by a tdk report: finished scripts with their verdict,
plus the interrupted script as `CANCELLED`. Each row carries that script's log
(from `Logs/<module>/`, or its section of `run.log`), viewable in the report page.


## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `ModuleNotFoundError: No module named 'webui'` | You're inside `webui/`. `cd` up to the repo root (the folder containing `webui/`) and run `python -m webui.app`. |
| Port already in use | Set another port: `CERDEX_UI_PORT=8085 python -m webui.app`. |
| Suite list empty | Suites weren't found — point `CERDEX_SUITES_DIR` at the folder with your `*.xml` suites. |
| Module picker shows a text box | Module scripts couldn't be listed — set `CERDEX_SCRIPTS_DIR` to your framework tree, or just type the script names. |


## Security note

This is an internal operations tool. Suite/module names are validated against
the catalogue and arguments are passed to `tdk` as a list (never through a
shell), and report downloads are restricted to the runs directory. Run it on a
trusted network, not on the public internet.

# CERDEX — User Guide

## Table of Contents

1. [What is CERDEX?](#1-what-is-cerdex)
2. [Before You Begin](#2-before-you-begin)
3. [Installation](#3-installation)
4. [Prepare Config Files](#4-prepare-config-files)
5. [Starting CERDEX: CLI or Web UI](#5-starting-cerdex-cli-or-web-ui)
6. [Add a Device](#6-add-a-device)
7. [Run Tests](#7-run-tests)
8. [View Results](#8-view-results)
9. [Web UI Reference](#9-web-ui-reference)
10. [Uninstalling](#10-uninstalling)
11. [Troubleshooting](#11-troubleshooting)
12. [Quick Reference](#12-quick-reference)

---

## 1. What is CERDEX?

CERDEX lets you run automated tests against RDK (Reference Design Kit) devices without needing the full TDK TestManager UI.

It is **one app with two ways to use it**:

- **CLI** — the `tdk` command in a terminal.
- **Web UI** — the same tool in a browser, started from `tdk`.

Both use the same test framework, config files and suites, and produce the same Excel reports. The Web UI simply runs the `tdk` CLI for you in the background.

```
Install ──► Prepare config files ──► Add a device ──► Run tests ──► View results
            (same for both)          CLI: tdk setup   CLI: tdk run   CLI: tdk report
                                     UI:  Devices     UI:  Run       UI:  Jobs / Reports
```

### CLI or Web UI — at a glance

| Task | CLI | Web UI |
|------|-----|--------|
| Start | `sudo tdk run` → answer **n** | `sudo tdk run` → answer **y** (or `sudo tdk --ui`) |
| Add a device | `tdk setup` in a working directory | **Devices** page → **Add device** |
| Give the device config file | `tdk setup` prompt or `--conf-name` | **Device config file** field |
| Change device details | `tdk setup --overwrite` | **Delete** the device and add it again |
| Run tests | `sudo tdk run` (interactive or with options) | **Run** page → **Start run** |
| Watch progress | Terminal output | **Jobs** page (live log, pass/fail counters) |
| View reports | `tdk report` | **Download report** button on the **Jobs** list or job page |
| Several devices | One working directory and terminal per device | Start a run per device; they run in parallel |
| Closing the session | Stops the run | Closing the browser does **not** stop the run |

Sections 2, 3 and 5 are the same for both. Sections 6–8 have a **From the CLI** and a **From the Web UI** part — follow the one you use.

---

## 2. Before You Begin

### What you need

| Item | Details |
|------|---------|
| A Linux machine | Ubuntu 20.04 or later recommended |
| The CERDEX Debian package | Build it from `src/pyenv/` as described below, or use a supplied package |
| A device config file | A device specific `.config` file for your device for certification tests |
| Module config files | Variable files for the test modules you want to run |

### Install system dependencies

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl
```

### Verify you can reach GitHub

```bash
curl -I https://github.com
```

You should see `200` response (for example, `HTTP/2 200` or `HTTP/1.1 200`). If you get an error, the installer will not be able to download required components.

---

## 3. Installation

### 3.1 Build and install the Debian package

Open a terminal in the repository root (the directory containing `src/`) and build the package:

```bash
dpkg-deb --build --root-owner-group src/pyenv pyenv.deb
```

This command packages the `src/pyenv/` directory and writes the resulting file as `pyenv.deb` in the current directory. No `sudo` is needed to build it. The file is named `pyenv.deb`; its Debian package name is `tdk`, as set in `src/pyenv/DEBIAN/control`. Only files inside `src/pyenv/` are included.

Install the package with `dpkg`:

```bash
sudo dpkg -i ./pyenv.deb
```

To pin the TDK framework version during installation:

```bash
sudo TDK_VERSION=M149 dpkg -i ./pyenv.deb
```

`apt` is not needed for a normal install. If `dpkg` reports missing dependencies, run `sudo apt -f install` to resolve them, then retry `sudo dpkg -i ./pyenv.deb`.

The package post-install script downloads version-matched configuration files when available; the files bundled in `src/pyenv/opt/cerdex/` are fallbacks if those downloads fail. The bundled module catalogue is `src/pyenv/opt/cerdex/tdk_modules.json`. To inspect the built package, run `dpkg-deb --info pyenv.deb` or `dpkg-deb --contents pyenv.deb`.

#### What the installer does

The installer will clone the test framework and fetch configuration files from GitHub. You will see output like this:

```
ℹ️  No version specified — fetching latest tag from tdk-core...
ℹ️  Latest tag found: TDK_M149
ℹ️  Using cerdex tag: TDK_M149

📦 Cloning tdk-core at tag TDK_M149...
   Removing existing /opt/tdkv_repo
   ✅ tdk-core cloned → /opt/tdkv_repo

📥 Fetching config files from cerdex (TDK_M149)...
   ✅ requirements.txt
   ✅ tdk_modules.json
   Fetching test suites...
   ✅ suites/RDK8_RVS_Suite.xml
   ✅ suites/RDK8_PVS_Suite.xml

🐍 Setting up Python virtual environment...

✅ TDK installation complete! (tdk-core: TDK_M149  |  configs: TDK_M149)

Next steps:
  1. Update config files in: /opt/tdkv_repo/framework/fileStore/
  2. Run: tdk setup
  3. Run: tdk run
```

#### Fix dependency errors (if any)

If the install fails with dependency errors, run:

```bash
sudo apt -f install -y
sudo dpkg -i ./pyenv.deb
```

### 3.2 Web UI launcher

The package post-install script runs the bundled launcher installer automatically. This makes `tdk` ask whether to host the Web UI when run interactively. To enable it again manually after reinstalling the package, run:

```bash
sudo /opt/cerdex/install.sh
```

The original packaged command is moved aside to `/usr/local/bin/tdk.real` with `dpkg-divert`, so package upgrades keep updating it. To restore the plain CLI without the interactive Web UI question, run `sudo /opt/cerdex/install.sh --uninstall`. See [section 5](#5-starting-cerdex-cli-or-web-ui) for choosing a mode.

### 3.3 Verify the installation

```bash
tdk --version
```

Expected output:

```
tdk M149
```

---

## 4. Prepare Config Files

**Same for CLI and Web UI.** Before you can run any tests, copy your device-specific and module-specific configuration files into the framework's file store. The web UI doesn't upload files, so this step is always done on the machine where `tdk` is installed.

### Where config files go

All config files belong in:

```
/opt/tdkv_repo/framework/fileStore/
```

### Device config file

Your device config file (e.g., `mydevice.config`) must go into the `tdkvRDKServiceConfig/` subfolder:

```bash
sudo cp mydevice.config /opt/tdkv_repo/framework/fileStore/tdkvRDKServiceConfig/
```

When you add the device ([section 6](#6-add-a-device)), you give just this filename without the path — e.g., `mydevice.config` — either at the `tdk setup` prompt or by picking it from the web UI's **Device config file** dropdown (which lists the `*.config` files in this folder).

### Module config files

Depending on which test module you plan to run, copy the relevant variable files:

| Module | Required files |
|--------|---------------|
| `rdkv_performance` | `BrowserPerformanceVariables.py`, `IPChangeDetectionVariables.py`, `PerformanceTestVariables.py` |
| `rdkv_media` | `MediaValidationVariables.py` |
| `rdkv_stability` | `StabilityTestVariables.py` |
| `rdkservices` | No extra files needed |

The module catalogue is `tdk_modules.json`. Each module's `config_files` list contains **required** files, not alternatives: the runner reports an error if any listed file is missing. For the bundled fallback catalogue, `rdkv_performance` requires all three files shown above. The package build includes the staged catalogue at `src/pyenv/opt/cerdex/tdk_modules.json`; the post-install script may replace it with a version-matched catalogue downloaded from the CERDEX repository.

**Example** — setting up for the `rdkv_performance` module:

```bash
sudo cp BrowserPerformanceVariables.py /opt/tdkv_repo/framework/fileStore/
sudo cp IPChangeDetectionVariables.py /opt/tdkv_repo/framework/fileStore/
sudo cp PerformanceTestVariables.py  /opt/tdkv_repo/framework/fileStore/
```

### `rdkv_media` — Additional setup

The `rdkv_media` module uses a built-in media server (started automatically by `tdk run`) that serves test streams and Lightning app bundles directly from the `/opt/tdkv_repo` directory. You must place the required files in the correct locations before running.

#### Step A — Copy test streams

Extract the stream archive and copy the streams to:

```
/opt/tdkv_repo/streams/
```

The media server exposes these files at `http://<HOST_IP>:8080/streams/`.

#### Step B — Copy Lightning app build folders

The `TDK_LightningApps_RDK8` directory contains four apps, each with a `build/` subfolder. Copy the `build/` folder of each app into `/opt/tdkv_repo/framework/fileStore/lightning-apps/<appname>/`:

The media server exposes these at `http://<HOST_IP>:8080/rdk-test-tool/fileStore/lightning-apps/`.

#### Step C — Configure `MediaValidationVariables.py`

Open `MediaValidationVariables.py` and update the following variables. Replace `<HOST_IP>` with the IP address of your test machine (the machine running `tdk`):

| Variable | Required value |
|----------|---------------|
| `lightning_apps_loc` | `"http://<HOST_IP>:8080/rdk-test-tool/fileStore/lightning-apps/"` |
| `test_streams_base_path` | `"http://<HOST_IP>:8080/streams/"` |

Then copy the file to the framework file store:

```bash
sudo cp MediaValidationVariables.py /opt/tdkv_repo/framework/fileStore/
```

> **Note:** The media server starts automatically when you run `tdk run` with the `rdkv_media` module (from the CLI or the web UI). No manual server setup is required.

---

## 5. Starting CERDEX: CLI or Web UI

### 5.1 How the launcher chooses

When you start `tdk` in a terminal, it asks whether to host the web UI:

```bash
sudo tdk run
❓ Do you want to host the CERDEX web UI? [y/N]:
```

| Answer | Result |
|--------|--------|
| **n** (or Enter) | Continues in the CLI with the usual interactive `tdk run` menu. |
| **y** | Starts the web UI. |

The question is only asked for a bare `tdk` or `tdk run` in an interactive terminal. These never ask and go straight to the CLI:

- commands with arguments, such as `tdk run --suite RDK8_PVS_Suite` or `tdk setup --ip ...`
- non-interactive shells (CI, scripts, the Copilot agent)
- the web UI's own background runs

### 5.2 Choose a mode without the question

| Command | Mode |
|---------|------|
| `sudo tdk --cli` | CLI (same as answering **n**) |
| `sudo tdk --ui` | Web UI (same as answering **y**) |
| `sudo tdk --ui --ui-port 8085` | Web UI on another port (also `--ui-host`) |
| `sudo tdk --ui --demo` | Web UI demo mode: simulated runs, no test execution |

### 5.3 Using the CLI

Nothing needs to be started: answer **n** or run any `tdk` command. Continue with [6A](#6a-from-the-cli), [7A](#7a-from-the-cli) and [8A](#8a-from-the-cli).

### 5.4 Using the Web UI

1. Start it (answer **y**, or `sudo tdk --ui`).
2. Open `http://<vm-ip>:8700`, or `http://localhost:8700` on the same machine.
3. Continue with [6B](#6b-from-the-web-ui), [7B](#7b-from-the-web-ui) and [8B](#8b-from-the-web-ui).

**Stop:** press **Ctrl+C** in the terminal running the UI. Closing the browser tab does **not** stop the server.

**Restart:** run the start command again (`sudo tdk --ui`). Devices, job history and reports are kept.

> Runs still in progress when the server stops are marked `interrupted`. Let them finish, or cancel them, before stopping or restarting.

### 5.5 Web UI dependencies

The UI needs `flask` and `openpyxl`, which are included in the tdk virtualenv (`/opt/TDK_ENV`). The launcher uses that environment automatically.

---

## 6. Add a Device

A device is described by three values:

| Value | Example | Notes |
|-------|---------|-------|
| IP address | `192.168.1.100` | |
| Port | `9998` | Default `9998` |
| Device config file | `mydevice.config` | The filename you copied in [section 4](#device-config-file), without the path |

### 6A. From the CLI

Run `tdk setup` from the directory where you want logs and reports to be saved. It creates a small config file there that records the device details. Use one working directory per device.

#### Choose a working directory

```bash
mkdir ~/tdk_tests
cd ~/tdk_tests
```

#### Run setup (interactive)

```bash
tdk setup
```

You will be prompted for three values:

```
Device IP address: 192.168.1.100
Device port [9998]: 
DeviceConfigFile name: mydevice.config
```

- Press **Enter** to accept the default port (`9998`).
- For `DeviceConfigFile name`, enter the filename of the `.config` file (just the name, not the full path).

#### Run setup (non-interactive)

You can skip the prompts by passing values directly:

```bash
tdk setup --ip 192.168.1.100 --port 9998 --conf-name mydevice.config
```

#### What setup creates

A file named `tdk_runner_config.py` in your current directory:

```python
deviceIP="192.168.1.100"
Port="9998"
deviceConfFileName="mydevice.config"
```

#### Change device details later

Re-run setup with `--overwrite`:

```bash
tdk setup --ip 192.168.2.50 --overwrite
```

To use a different device for a single run without changing the setup, see [Override device details for a single run](#override-device-details-for-a-single-run).

### 6B. From the Web UI

No working directory or `tdk setup` is needed — the UI runs `tdk setup` for you in a separate directory for each run.

1. Open the **Devices** page.
2. Fill in the form:

   | Field | What to enter |
   |-------|---------------|
   | **Name** | Any label |
   | **IP address** | Device IP, e.g. `192.168.1.100` |
   | **Port** | Defaults to `9998` |
   | **Device config file** | Pick the config file from the dropdown (lists `*.config` files in `tdkvRDKServiceConfig/`) |

3. Click **Add device**. The device appears in the table below the form.

Add as many devices as you need; each one can be used for runs in parallel. Devices are saved to `/opt/cerdex/webui/data/devices.json` and kept across restarts.

#### Change device details later

Devices can't be edited. Click **Delete** next to the device and add it again with the new values. Past jobs and reports for that device are kept.

> The UI doesn't check that the config file exists. If a run fails at setup, make sure the file is in `/opt/tdkv_repo/framework/fileStore/tdkvRDKServiceConfig/` and the name matches exactly.

---

## 7. Run Tests

### 7A. From the CLI

Make sure you are in the same directory where `tdk_runner_config.py` was created.

```bash
cd ~/tdk_tests
sudo tdk run
```

#### Interactive mode (default)

Running `sudo tdk run` without arguments launches an interactive menu (after you answer **n** to the web UI question, if the launcher is installed).

**Step 1: Choose between a module or a suite**

```
1. Select module and scripts
2. Run a test suite

❓ Choose execution mode (1 or 2): 
```

**Step 2: Select a module**

```
Available modules:
  1. rdkservices
  2. rdkv_performance
  3. rdkv_media

Select module [1-3]: 1
```

**Step 3: Select scripts**

```
Available scripts (rdkv_performance):
 1. RDKV_CERT_AVS_AV_Input.py
 2. RDKV_CERT_AVS_Activity_Monitor.py
 3. RDKV_CERT_AVS_AppManager.py
 4. RDKV_CERT_AVS_AppStorageManager.py
  ... (20 shown, press Enter for next page)

Select scripts [1 2 3 or 'all']: 1 2
```

**Step 4: Confirm and run**

```
Running 2 script(s) against 192.168.1.100:9998...

[1/2] RDKV_CERT_AVS_AV_Input.py
  ✅ PASS

[2/2] RDKV_CERT_AVS_Activity_Monitor.py
  ❌ FAIL
```

**Step 5: Execution summary**

```
----------------------------------------
🟢 EXECUTION SUMMARY
----------------------------------------

| ------------- | ------------------------------ | ------- |
| TESTCASE ID   | TESTCASE NAME                  | STATUS  |
| ------------- | ------------------------------ | ------- |
| 01            | RDKV_CERT_AVS_AV_Input         | SUCCESS |
| 02            | RDKV_CERT_AVS_Activity_Monitor | FAILURE |
| ------------- | ------------------------------ | ------- |

Logs saved to:     Logs/rdkservices/
Report saved to:   CSV_reports/rdkservices/TDK_ExecutionResult_4521.xlsx
```

#### Common run scenarios

Passing options skips both the interactive menu and the web UI question.

##### Run a single specific script

```bash
sudo tdk run --module rdkv_performance --script RDKV_CERT_PVS_AppManager_TimeTo_Install_App.py
```

##### Run multiple specific scripts

```bash
sudo tdk run --module rdkv_performance \
    --script RDKV_CERT_PVS_AppManager_TimeTo_Install_App.py \
    --script RDKV_CERT_PVS_Apps_TimeTo_Video_PlayPause_4K_MKV.py
```

##### Run all scripts in a module

```bash
sudo tdk run --module rdkservices --all
```

##### Run a predefined test suite

Suites are curated lists of scripts across modules. To see what suites are available:

```bash
sudo tdk run --list-suites
```

Sample output:

```
Available suites:
  • <suite_1> — <description>
  • <suite_2> — <description>
```

Run a suite:

```bash
sudo tdk run --suite RDK8_PVS_Suite
```

##### Override device details for a single run

Useful if you want to test against a different device without re-running setup:

```bash
sudo tdk run --ip 192.168.2.50 --port 9998
```

##### Skip confirmation prompts (automated / CI use)

```bash
sudo tdk run --module rdkservices --all --assume-yes
```

### 7B. From the Web UI

1. Open the **Run** page.
2. Pick a **Device** (added in [6B](#6b-from-the-web-ui)).
3. Under **What to run**, choose one:
   - **Test suite** — pick a suite. Its scripts are listed with all of them selected; uncheck any to run a subset (**Select all** / **Clear** help).
   - **Full module** — pick a module. Its scripts are listed with a **Filter…** box; keep all checked to run the whole module, or uncheck some. If the scripts can't be listed, type script names into the text box instead (e.g. `RDKV_CERT_AVS_AppManager.py`).
4. Click **Start run**. You are taken to the job page.

#### Watch progress

- The job page shows the **live log** and **Passed** / **Failed** counters that update as each script finishes.
- The **Jobs** page lists every run with its device, target, status and counts. Click a job to open it.
- **Closing the browser does not stop a run.** Come back later and the Jobs page shows its current state.
- **Several devices at once:** start a run for each device. Each run has its own working directory and process, so they execute in parallel.

#### Cancel a run

Click **Cancel** on the job page. The run is marked `cancelled`, and a partial report (`TDK_PartialResult_<job>.xlsx`) is generated with each finished script's verdict and log, and the interrupted script as `CANCELLED`.

---

## 8. View Results

### 8A. From the CLI

#### Output files

Every test run produces two outputs in your working directory:

```
~/tdk_tests/
├── Logs/
│   └── rdkv_performance/
│       └── RDKV_CERT_PVS_Apps_TimeTo_Video_PlayPause_4K_MKV_4521.log   ← full execution log
└── CSV_reports/
    └── rdkv_performance/
        └── TDK_ExecutionResult_4521.xlsx        ← summary report
```

The number `4521` is a unique run ID assigned to that execution.

#### Open the report viewer

After a test run, launch the interactive HTML report viewer:

```bash
tdk report
```

This starts a local web server and opens the report in your browser automatically:

```
Serving report at http://192.168.1.10:8899
Opening browser...
```

The report viewer shows:

- A summary bar with **total / passed / failed** counts
- Per-script tabs
- Search and filter by test status
- Expandable log output for each test case
<img width="1358" height="636" alt="image" src="https://github.com/user-attachments/assets/190d6fd9-6625-48b5-8f38-6f85b4e6191b" />

View a specific report file:

```bash
tdk report --file CSV_reports/rdkv_performance/TDK_ExecutionResult_4521.xlsx
```

Use a different port (if 8899 is taken):

```bash
tdk report --port 9000
```

### 8B. From the Web UI

- **Jobs** page — once a run finishes, a **Download report** button appears next to **Open** in the jobs list and next to **Started** on the job page. It downloads the `.xlsx` report (runs that produce several reports show one numbered button per report).

The files are on disk in the run's own directory, with the same layout as the CLI:

```
/opt/cerdex/webui/runs/<job-id>/
├── run.log                   ← full output of tdk setup + tdk run
├── Logs/<module>/...
└── CSV_reports/<module>/TDK_ExecutionResult_<id>.xlsx
```

---

## 9. Web UI Reference

### How a run maps to `tdk`

For each run the server creates `/opt/cerdex/webui/runs/<job-id>/` and executes, inside it:

```bash
tdk setup --ip <ip> --port <port> [--conf-name <file>] --overwrite
tdk run --suite <suite> --assume-yes          # or: --module <name> --all --assume-yes
```

* **Subset of a suite:** each selected script is mapped to its module and run with `tdk run --module <m> --script a.py --script b.py --assume-yes`. If a script can't be mapped because the framework tree isn't available, the UI writes a temporary suite file (`_cerdex_tmp_*.xml`) into the suites directory, which must then be writable.
* **Scripts of a module:** listed from `CERDEX_SCRIPTS_DIR`. A subset runs as `tdk run --module <name> --script A.py --script B.py --assume-yes`.
* **Live progress:** a verdict is only counted when the log line names a known script, so setup messages don't inflate the counts. The final figures are checked against the Excel report.
* **Job history** is saved to `/opt/cerdex/webui/data/jobs.json` and survives a restart.

### Configuration (environment variables)

| Variable | Default | Purpose |
|----------|---------|---------|
| `CERDEX_UI_HOST` | `0.0.0.0` | Bind address (or `--ui-host`) |
| `CERDEX_UI_PORT` | `8700` | Web UI port (or `--ui-port`) |
| `CERDEX_UI_FAKE` | off | Demo mode (or `--demo`) |
| `CERDEX_UI_SUDO` | off | Prefix `tdk` calls with `sudo` |
| `TDK_BIN` | packaged `tdk` (`/usr/local/bin/tdk.real` once installed) | Path to the `tdk` binary the UI runs |
| `CERDEX_SCRIPTS_DIR` | `/opt/tdkv_repo` | Framework tree scanned to list a module's scripts |
| `CERDEX_DEVICE_CONFIG_DIR` | `$CERDEX_SCRIPTS_DIR/framework/fileStore/tdkvRDKServiceConfig` | Folder listed in the **Device config file** dropdown |
| `CERDEX_SUITES_DIR` | `/opt/tdk-runner/suites`, `/opt/cerdex/suites`, or repo `suites/` | Suite XML files |
| `CERDEX_MODULES_JSON` | `/opt/tdk-runner/tdk_modules.json` or `/opt/cerdex/tdk_modules.json` | Module catalogue |
| `CERDEX_UI_DATA` | `/opt/cerdex/webui/data` | Devices + job history |
| `CERDEX_UI_RUNS` | `/opt/cerdex/webui/runs` | Per‑run working dirs, logs, reports |

### Security note

This is an internal operations tool. Suite and module names are validated against the catalogue, arguments are passed to `tdk` as a list rather than through a shell, and report downloads are limited to the runs directory. Run it on a trusted network only, never on the public internet.

---

## 10. Uninstalling

To completely remove CERDEX and all its files:

```bash
sudo /opt/cerdex/install.sh --uninstall   # only if you enabled the Web UI (section 3.2)
sudo apt purge -y tdk
```

This removes:
- The `tdk` command
- The cloned test framework (`/opt/tdkv_repo`)
- The Python virtual environment (`/opt/TDK_ENV`)
- All fetched config files, and the web UI with its devices and job history (`/opt/cerdex`)

> **Note:** Your CLI working directory (`~/tdk_tests/`) and its logs/reports are **not** removed. Copy any web UI reports you want to keep out of `/opt/cerdex/webui/runs/` first.

---

## 11. Troubleshooting

### 11A. Installation and CLI

#### "tdk: command not found"

The package may not have installed correctly.

```bash
# Check if tdk is installed
dpkg -l | grep tdk

# Reinstall
sudo dpkg -i ./pyenv.deb
```

If this happens after `apt purge tdk` and a reinstall while the web UI launcher was enabled, run `sudo /opt/cerdex/install.sh` to restore it, or `sudo /opt/cerdex/install.sh --uninstall` for the plain CLI.

#### "tdk --version" shows "unknown"

The test framework was not cloned properly during install.

```bash
# Check if the directory exists
ls /opt/tdkv_repo

# Fix: reinstall
sudo dpkg -i ./pyenv.deb
```

#### "Setup not completed" when running `tdk run`

You are either in the wrong directory, or you have not run `tdk setup` yet.

```bash
# Check if the config file exists in your current directory
ls tdk_runner_config.py

# If not, run setup
tdk setup
```

#### "Setup file is incomplete"

The `tdk_runner_config.py` is missing required values. Re-run setup with `--overwrite`:

```bash
tdk setup --overwrite
```

#### Config file validation fails

Example error:

```
❌ Missing: BrowserPerformanceVariables.py
ℹ️  Please update them in: /opt/tdkv_repo/framework/fileStore/
```

Copy the missing file to the correct location and retry:

```bash
sudo cp BrowserPerformanceVariables.py /opt/tdkv_repo/framework/fileStore/
sudo tdk run
```

#### Install fails: "Could not determine latest tdk-core tag"

Your machine cannot reach GitHub. Check your network connection:

```bash
curl -I https://github.com
```

If you know which version you need, pin it explicitly:

```bash
sudo TDK_VERSION=M149 dpkg -i ./pyenv.deb
```

#### Install fails: dependency errors

```bash
sudo apt -f install -y
sudo dpkg -i ./pyenv.deb
```

#### pip install fails during postinst

Manually install the Python dependencies:

```bash
/opt/TDK_ENV/bin/pip install -r /opt/cerdex/requirements.txt
```

If that does not work, purge and reinstall:

```bash
sudo dpkg --purge tdk && sudo dpkg -i ./pyenv.deb
```

#### Report viewer does not open

Try running without auto-open and access the URL manually:

```bash
tdk report --no-open
# Open http://localhost:8899 in your browser
```

If port 8899 is in use:

```bash
tdk report --port 9000
# Open http://localhost:9000 in your browser
```

### 11B. Web UI

| Symptom | Cause / fix |
|---------|-------------|
| `tdk` doesn't ask about the web UI | Run `sudo /opt/cerdex/install.sh` (again after reinstalling `pyenv.deb`). Commands with arguments and non-interactive shells never ask. |
| `the web UI needs flask and openpyxl` | Install tdk; its virtualenv includes them. |
| Port already in use | `sudo tdk --ui --ui-port 8085` |
| Run fails at `tdk setup` | Check the device's **Device config file** name and that the file is in `/opt/tdkv_repo/framework/fileStore/tdkvRDKServiceConfig/` ([section 4](#device-config-file)). |
| Run fails with "Missing: …Variables.py" | Copy the module config files ([section 4](#module-config-files)). |
| Suite list empty | Suites weren't found. Point `CERDEX_SUITES_DIR` at the folder that contains your `*.xml` suites. |
| Module picker shows a text box | Module scripts couldn't be listed. Set `CERDEX_SCRIPTS_DIR` to your framework tree, or type the script names. |
| Runs fail with permission errors | Start the UI with `sudo tdk --ui`, or set `CERDEX_UI_SUDO=1`. |
| Job shows `interrupted` | The UI server stopped while it was running. Start the run again. |

---

## 12. Quick Reference

### Install

```bash
sudo dpkg -i ./pyenv.deb
sudo TDK_VERSION=M149 dpkg -i ./pyenv.deb # specific version
sudo /opt/cerdex/install.sh                # enable the web UI
tdk --version
```

### CLI

```bash
# Add a device (once per working directory)
tdk setup
tdk setup --ip 192.168.1.100 --port 9998 --conf-name mydevice.config

# Run tests (interactive — answer "n" to the web UI question)
sudo tdk run

# Run tests (non-interactive)
sudo tdk run --module rdkv_performance --script RDKV_PERF_BrowserMemory.py
sudo tdk run --module rdkservices --all
sudo tdk run --suite RDK8_PVS_Suite
sudo tdk run --list-suites

# View report
tdk report
tdk report --file CSV_reports/rdkv_performance/TDK_ExecutionResult_4521.xlsx
```

### Web UI

```bash
sudo tdk run                  # answer "y"
sudo tdk --ui                 # or start it directly
sudo tdk --ui --ui-port 8085  # different port
# Open http://<vm-ip>:8700 → Devices → Run → Jobs → Reports
# Stop: Ctrl+C in that terminal. Restart: run the command again.
```

### Uninstall

```bash
sudo /opt/cerdex/install.sh --uninstall
sudo apt purge -y tdk
```

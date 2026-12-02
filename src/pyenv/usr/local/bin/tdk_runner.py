#!/opt/TDK_ENV/bin/python3
# -*- coding: utf-8 -*-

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

"""
TDK Standalone python runner with 'setup' as prerequisite and 'run' as executor.

Subcommands:
    - tdk setup  : writes tdk_runner_config.py (args or interactive) and marks setup complete.
    - tdk run    : runs test execution using tdk_runner_config.py (args or interactive).
"""
import warnings
warnings.filterwarnings('ignore')

import argparse
import ast
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, Tuple, List
import csv
import random

# Global variable to hold the randomized summary filename
SUMMARY_RANDOM_ID = random.randint(1000, 9999)
SUMMARY_FILENAME = f"Summary_{SUMMARY_RANDOM_ID}.txt"

# Helper to get log file path for a script and module
def get_log_file_path(module, script_name):
    log_dir = os.path.join(os.getcwd(), 'Logs', module)
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, f"{script_name}_{SUMMARY_RANDOM_ID}.log")

import subprocess

# -----------------------------
# Global defaults / constants
# -----------------------------
APP_NAME = "tdk"
#VERSION = "1.1.0"
def _extract_version_from_tag(tag: str) -> Optional[str]:
    tag = (tag or "").strip()
    m = re.match(r"^TDK_M(\d+(?:\.\d+)*)$", tag)
    if m:
        return m.group(1)
    return None

def get_runtime_version() -> str:
    """Return version for CLI display, preferring installed tdk-core tag."""
    repo_dir = "/opt/tdkv_repo"

    # 0) Prefer the version file written by postinst (reliable across shallow clones)
    try:
        tag = Path(f"{repo_dir}/.tdk_installed_tag").read_text().strip()
        parsed = _extract_version_from_tag(tag)
        if parsed:
            return parsed
    except Exception:
        pass

    # 1) Prefer exact tag on current tdk-core HEAD (e.g., TDK_M147)
    try:
        result = subprocess.check_output(
            ["git", "-C", repo_dir, "tag", "--points-at", "HEAD"],
            stderr=subprocess.DEVNULL
        )
        for tag in result.decode().splitlines():
            parsed = _extract_version_from_tag(tag)
            if parsed:
                return parsed
    except Exception:
        pass

    # 2) Fallback to closest tag if repo exists but HEAD tag lookup returned none
    try:
        result = subprocess.check_output(
            ["git", "-C", repo_dir, "describe", "--tags", "--abbrev=0"],
            stderr=subprocess.DEVNULL
        )
        parsed = _extract_version_from_tag(result.decode().strip())
        if parsed:
            return parsed
    except Exception:
        pass

    # 3) Last fallback: Debian package version
    try:
        result = subprocess.check_output(
            ["dpkg-query", "-W", "-f=${Version}", APP_NAME],
            stderr=subprocess.DEVNULL
        )
        return result.decode().strip()
    except Exception:
        return "unknown"

VERSION = get_runtime_version()



#To mock the imports without installing them
from unittest.mock import MagicMock
sys.modules['tftpy'] = MagicMock()
sys.modules['MySQLdb'] = MagicMock()

# Compatibility shim: datetime.UTC was added in Python 3.11
import datetime as _dt
if not hasattr(_dt, 'UTC'):
    _dt.UTC = _dt.timezone.utc

TDK_DIR = "/opt/tdkv_repo"
FILESTORE_ROOT = f"{TDK_DIR}/framework/"
FILESTORE_PATH = f"{TDK_DIR}/framework/fileStore/"
LOG_PATH_DEFAULT = f"{TDK_DIR}/Logs"
MEDIA_SERVER_SCRIPT = "/opt/cerdex/Rest_API_Logging.py"
MEDIA_SERVER_PYTHON  = "/opt/TDK_ENV/bin/python3"

def get_host_ip() -> str:
    """Return the primary non-loopback IP of this machine."""
    import socket as _sock
    try:
        with _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"

_media_server_proc = None

def start_media_server():
    """Start the Flask media server on port 8080 for rdkv_media execution."""
    global _media_server_proc
    if _media_server_proc is not None and _media_server_proc.poll() is None:
        print("\nℹ️  Media server already running on port 8080")
        return  # already running
    if not os.path.exists(MEDIA_SERVER_SCRIPT):
        print(f"\n⚠️  Media server script not found: {MEDIA_SERVER_SCRIPT}")
        return
    python = MEDIA_SERVER_PYTHON if os.path.exists(MEDIA_SERVER_PYTHON) else sys.executable
    print(f"\nℹ️  Starting media server: {python} {MEDIA_SERVER_SCRIPT}")
    log_path = os.path.join(LOG_PATH_DEFAULT, "media_server.log")
    os.makedirs(LOG_PATH_DEFAULT, exist_ok=True)
    log_fh = open(log_path, "w")
    _media_server_proc = subprocess.Popen(
        [python, MEDIA_SERVER_SCRIPT],
        stdout=log_fh,
        stderr=log_fh
    )
    import socket as _sock
    ready = False
    for _ in range(20):
        if _media_server_proc.poll() is not None:
            print(f"\n❌  Media server exited unexpectedly. Check log: {log_path}")
            return
        try:
            with _sock.create_connection(("127.0.0.1", 8080), timeout=0.5):
                ready = True
                break
        except OSError:
            time.sleep(0.5)
    if ready:
        print(f"\n✅  Media server started on http://{get_host_ip()}:8080  (log: {log_path})")
    else:
        print(f"\n⚠️  Media server did not respond on port 8080 after 10s. Check log: {log_path}")

def stop_media_server():
    """Stop the Flask media server started by start_media_server()."""
    global _media_server_proc
    if _media_server_proc is not None and _media_server_proc.poll() is None:
        _media_server_proc.terminate()
        try:
            _media_server_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _media_server_proc.kill()
        print("\nℹ️  Media server stopped")
    _media_server_proc = None

#To import files from another folder
if FILESTORE_PATH not in sys.path:
    sys.path.insert(0, FILESTORE_PATH)

import StabilityTestUtility
import rdkv_performancelib
import tdkStandAlonelib
import tdklib
import rdkv_medialib

def _patch_websocket_event_listener() -> None:
    """Patch web_socket_util in the standalone runner without modifying tdk-core.

    The standalone Python 3.12 runner has two listener-specific problems:
    - createEventListener starts the connect thread before its state is initialized.
    - websocket-client may not invoke bound instance-method callbacks reliably.

    The runner fixes both by patching the listener class at import time.
    """
    try:
        import web_socket_util
    except Exception:
        return

    listener_cls = getattr(web_socket_util, "createEventListener", None)
    if listener_cls is None or getattr(listener_cls, "_runner_callback_patch", False):
        return

    def _runner_listener_init(self, deviceIP, devicePort, events, url, trace):
        self.ip = deviceIP
        self.port = devicePort
        self.events = events
        self.url = url
        self.trace = trace
        self.listen = True
        self.listenflag = False
        self.connStatus = True
        self.eventsbuffer = []
        self.eventsregisterinfo = []
        if not events:
            self.events = [
                '{"id":1,"method":"Inspector.enable"}',
                '{"id":22,"method":"Console.enable"}',
                '{"id":23,"method":"Inspector.initialized"}',
            ]
        self.firstElement = None

        thread = web_socket_util.threading.Thread(target=self.connect, args=())
        thread.daemon = True
        thread.start()

    def _runner_listener_connect(self):
        try:
            print("[INFO]: Opening websocket Connection")
            web_socket_util.websocket.enableTrace(self.trace)

            token = getattr(web_socket_util, "deviceToken", None)
            use_token = str(self.url) == "/jsonrpc" and token not in (None, "")
            if use_token:
                websocket_connection = (
                    "ws://" + self.ip + ":" + str(self.port) + str(self.url) + "?token=" + str(token)
                )
                headers = ["Authorization: Bearer " + str(token)]
            else:
                websocket_connection = "ws://" + self.ip + ":" + str(self.port) + str(self.url)
                headers = []

            def _on_message(ws, message):
                return listener_cls.on_message(self, ws, message)

            def _on_error(ws, error):
                return listener_cls.on_error(self, ws, error)

            def _on_close(ws, close_status_code=None, close_msg=None):
                return listener_cls.on_close(self, ws, close_status_code, close_msg)

            def _on_open(ws):
                return listener_cls.on_open(self, ws)

            self.ws = web_socket_util.websocket.WebSocketApp(
                websocket_connection,
                header=headers,
                on_message=_on_message,
                on_error=_on_error,
                on_close=_on_close,
                on_open=_on_open,
            )
            self.ws.keep_running = True
            print("[INFO]: Start Event Handler...")
            self.ws.run_forever()
        except Exception as e:
            print("\nException Occurred while connecting to target device\n")
            print(e)

    def _runner_listener_on_open(self, ws):
        def run(*args):
            print("[INFO]: Registering Events...")
            for event in self.events:
                count = 0
                register_response = ""
                if self.trace:
                    print("\n Register Event %s" % (event))
                self.clearEventsBuffer()
                self.ws.send(event)
                while count < 3:
                    if len(self.getEventsBuffer()) == 0:
                        time.sleep(2)
                        count += 1
                    else:
                        break

                if count < 3:
                    register_response = json.loads(self.getEventsBuffer().pop(0))
                    event_id = json.loads(event).get("id")
                    has_matching_id = register_response.get("id") == event_id
                    has_error = register_response.get("error") is not None
                    status = "SUCCESS" if has_matching_id and not has_error else "FAILURE"
                    self.clearEventsBuffer()
                else:
                    status = "FAILURE"

                eventinfo = {
                    "method": json.loads(event).get("method"),
                    "status": status,
                    "response": register_response,
                }
                self.eventsregisterinfo.append(eventinfo)

            print("[INFO]: Starting Event listener...")
            self.setListenerFlag()
            while self.listen:
                time.sleep(1)
            print("[INFO]: Stopped Event listener...")
            self.ws.close()

        web_socket_util._thread.start_new_thread(run, ())

    listener_cls.__init__ = _runner_listener_init
    listener_cls.connect = _runner_listener_connect
    listener_cls.on_open = _runner_listener_on_open
    listener_cls._runner_callback_patch = True


def _patch_rdkservices_event_handler_listener() -> None:
    """Patch tdkvRDKServicesEventHandlerlib listener with runner-safe callbacks."""
    try:
        import tdkvRDKServicesEventHandlerlib
    except Exception:
        return

    listener_cls = getattr(tdkvRDKServicesEventHandlerlib, "createEventListener", None)
    if listener_cls is None or getattr(listener_cls, "_runner_callback_patch", False):
        return

    original_on_message = listener_cls.on_message
    original_on_error = listener_cls.on_error
    original_on_close = listener_cls.on_close
    original_on_open = listener_cls.on_open

    def _runner_listener_init(self, deviceIP, devicePort, eventsInfo, trace):
        self.ip = deviceIP
        self.port = devicePort
        self.eventsregistercmds = eventsInfo.get("eventsRegisterJsonCmds")
        self.eventsunregistercmds = eventsInfo.get("eventsUnRegisterJsonCmds")
        self.trace = trace
        self.access_token = eventsInfo.get("token")
        self.listen = True
        self.listenflag = False
        self.eventsbuffer = []
        self.neweventflag = False
        self.neweventaction = None
        self.neweventcommand = None
        self.neweventresponse = None
        self.eventsregisterstatus = []
        self.eventsunregisterstatus = []
        self.eventsregisterinfo = []
        self.eventsunregisterinfo = []

        thread = tdkvRDKServicesEventHandlerlib.threading.Thread(target=self.connect, args=())
        thread.daemon = True
        thread.start()

    def _runner_listener_connect(self):
        try:
            print("[INFO]: Opening websocket Connection")
            tdkvRDKServicesEventHandlerlib.websocket.enableTrace(self.trace)

            token = self.access_token
            use_token = token not in (None, "", "None")
            if use_token:
                websocket_connection = (
                    "ws://" + self.ip + ":" + str(self.port) + "/jsonrpc?token=" + str(token)
                )
                headers = ["Authorization: Bearer " + str(token)]
            else:
                websocket_connection = "ws://" + self.ip + ":" + str(self.port) + "/jsonrpc"
                headers = []

            def _on_message(ws, message):
                return original_on_message(self, ws, message)

            def _on_error(ws, error):
                return original_on_error(self, ws, error)

            def _on_close(ws, close_status_code=None, close_msg=None):
                return original_on_close(self, ws, close_status_code, close_msg)

            def _on_open(ws):
                return original_on_open(self, ws)

            self.ws = tdkvRDKServicesEventHandlerlib.websocket.WebSocketApp(
                websocket_connection,
                header=headers,
                on_message=_on_message,
                on_error=_on_error,
                on_close=_on_close,
                on_open=_on_open,
            )
            self.ws.keep_running = True
            print("[INFO]: Start Event Handler...")
            self.ws.run_forever()
        except Exception as e:
            print(e)
            print("\nException Occurred while connecting to target device\n")

    listener_cls.__init__ = _runner_listener_init
    listener_cls.connect = _runner_listener_connect
    listener_cls._runner_callback_patch = True


_patch_websocket_event_listener()
_patch_rdkservices_event_handler_listener()

# Variables file (same as your shell flow)
DEFAULT_VARS_FILE = "tdk_runner_config.py"

# Ports UI helper (for prompts only; we still accept any)
DEFAULT_PORT_CHOICES = ["9998"]

# Modules configuration file
TDK_MODULES_CONFIG = "/opt/cerdex/tdk_modules.json"

# Test suites directory (XML suite definitions)
TDK_SUITES_DIR = "/opt/cerdex/suites"

# ANSI colors
RED = "\033[31m"; GREEN = "\033[32m"; YELLOW = "\033[33m"; BLUE = "\033[34m"
MAGENTA = "\033[35m"; CYAN = "\033[36m"; RESET = "\033[0m"

BANNER = f"""
{BLUE}{'*'*40}{RESET}
   TDK STANDALONE EXECUTION
{BLUE}{'*'*40}{RESET}
"""

# Ensure UTF-8 stdout (as in your code)
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# -----------------------------
# Small utilities
# -----------------------------
def is_tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()

def echo(s: str = ""): print(s, flush=True)
def info(s: str): print(f"{CYAN}{s}{RESET}", flush=True)
def warn(s: str): print(f"{YELLOW}{s}{RESET}", flush=True)
def success(s: str): print(f"{GREEN}{s}{RESET}", flush=True)
def error(s: str): print(f"{RED}{s}{RESET}", file=sys.stderr, flush=True)

def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)

# -----------------------------
# tdk_runner_config.py I/O
# -----------------------------
def load_cli_vars_file(path: str) -> Dict[str, str]:
    """Read simple lines like: key="value" into a dict."""
    cfg: Dict[str, str] = {}
    if not os.path.exists(path):
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception as e:
        warn(f"Could not read {path}: {e}")
        return cfg

    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip(); v = v.strip()
        try:
            value = ast.literal_eval(v)
            if not isinstance(value, (str, int, float, bool)):
                value = str(value)
        except Exception:
            value = v.strip('"').strip("'")
        cfg[k] = str(value)
    return cfg

def save_cli_vars_file(path: str, cfg: Dict[str, str]) -> None:
    """Write variables file in the same format your shell script used."""
    lines = []
    lines.append(f'deviceIP="{cfg.get("deviceIP","")}"')
    lines.append(f'Port="{cfg.get("Port","")}"')
    # Required device configuration files
    if cfg.get("deviceConfFileName"):
        lines.append(f'deviceConfFileName="{cfg["deviceConfFileName"]}"')

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def import_cli_variables_module(path: str):
    """Import cli_variables from a file path into a module named 'cli_variables'."""
    import importlib.util, types
    spec = importlib.util.spec_from_file_location("cli_variables", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot import cli_variables from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cli_variables"] = mod
    spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    return mod

# -----------------------------
# Prompt helpers
# -----------------------------
def prompt(label: str, default: Optional[str] = None, secret: bool = False) -> str:
    if not is_tty():
        raise RuntimeError(f"Missing required value: {label} (no TTY).")
    text = f"{label}"
    if default:
        text += f" [default: {default}]"
    print(f"{CYAN}{text}{RESET}", end=" ", flush=True)
    try:
        if secret:
            import getpass
            val = getpass.getpass("")
        else:
            val = input()
    except KeyboardInterrupt:
        echo(); error("Aborted by user."); sys.exit(130)
    val = (val or "").strip()
    if not val and default is not None:
        return default
    return val

def yes_no_prompt(label: str, default_no: bool = False) -> bool:
    if not is_tty():
        raise RuntimeError(f"No TTY to prompt: {label}")
    suffix = " (yes/no)"
    if default_no:
        suffix += " [default: no]"
    print(f"{CYAN}{label}{suffix}{RESET}", end=" ", flush=True)
    try:
        ans = input().strip().lower()
    except KeyboardInterrupt:
        echo(); error("Aborted by user."); sys.exit(130)
    if not ans and default_no:
        return False
    return ans in ("y", "yes")

# -----------------------------
# Setup subcommand
# -----------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tdk",
        description="TDK Standalone Python runner with 'setup' as prerequisite and 'run' as execution."
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} M{VERSION}")

    sub = parser.add_subparsers(dest="command", required=True)

    # setup
    p_setup = sub.add_parser("setup", help="Run setup (args or interactive)")
    p_setup.add_argument("--vars-file", default=DEFAULT_VARS_FILE, help="Variables file path where execution related configuration is stored.")
    p_setup.add_argument("--overwrite", action="store_true", help="Overwrite vars file if exists without asking")
    p_setup.add_argument("--no-overwrite", action="store_true", help="Never overwrite (ignore new values)")
    p_setup.add_argument("--non-interactive", action="store_true", help="Fail if required values missing in the arguments (no prompts)")
    p_setup.add_argument("--no-banner", action="store_true", help="Suppress banner")

    p_setup.add_argument("--ip", help="Device IP address")
    p_setup.add_argument("--port", help=f"Device Port (e.g., {', '.join(DEFAULT_PORT_CHOICES)})")
    p_setup.add_argument("--conf-name", help="DeviceConfigFile Name (required if --agent=no)")

    # run
    p_run = sub.add_parser("run", help="Run test execution (requires prior setup)")
    p_run.add_argument("--vars-file", default=DEFAULT_VARS_FILE, help="Variables file (default: tdk_runner_config.py)")
    p_run.add_argument("--module", help="Module to run (skips interactive module selection)")
    p_run.add_argument("--script", action="append", help="Script name(s) inside the module (can repeat)")
    p_run.add_argument("--page-size", type=int, default=20, help="Pagination size for script listing")
    p_run.add_argument("--assume-yes", action="store_true", help="Assume 'yes' for prompts during run")
    p_run.add_argument("--ip", help="Override device IP (overrides vars file)")
    p_run.add_argument("--port", help="Override device port (overrides vars file)")
    p_run.add_argument("--conf-name", help="Override DeviceConfigFile Name (if agent=no)")
    #p_run.add_argument("--dry-run", action="store_true", help="List what would run, without executing")
    p_run.add_argument("--no-banner", action="store_true", help="Suppress banner")
    p_run.add_argument("--all",action="store_true",help="Run all scripts present in the selected module")
    p_run.add_argument("--suite", help="Run a predefined test suite by name (from /opt/cerdex/suites/)")
    p_run.add_argument("--list-suites", action="store_true", help="List available test suites and exit")

    # report
    p_report = sub.add_parser("report", help="View test execution report in the browser")
    p_report.add_argument("--file", help="Path to a specific Excel/CSV report file")
    p_report.add_argument("--port", type=int, default=8899, help="Local server port (default: 8899)")
    p_report.add_argument("--no-open", action="store_true", help="Don't auto-open browser")

    return parser

def resolve_setup_config(args: argparse.Namespace) -> Dict[str, str]:
    existing = load_cli_vars_file(args.vars_file)
    env = {
        "deviceIP": os.getenv("TDK_DEVICE_IP"),
        "Port": os.getenv("TDK_PORT"),
        "deviceConfFileName": os.getenv("TDK_DEVICE_CONF_FILE_NAME"),
    }
    cli = {
        "deviceIP": args.ip,
        "Port": args.port,
        "deviceConfFileName": args.conf_name,
    }

    cfg: Dict[str, Optional[str]] = {}
    for k in ["deviceIP","Port","deviceConfFileName"]:
        cfg[k] = cli.get(k) or env.get(k) or existing.get(k)

    # Required fields
    if not cfg["deviceIP"]:
        if args.non_interactive or not is_tty():
            raise SystemExit("Missing required: --ip and no TTY available.")
        info("❓ Enter device IP address")
        cfg["deviceIP"] = prompt("")

    default_port = DEFAULT_PORT_CHOICES[0] if DEFAULT_PORT_CHOICES else "9998"
    if not cfg["Port"]:
        if args.non_interactive or not is_tty():
            warn(f"Port not provided. Using default port {default_port}.")
            cfg["Port"] = default_port
        else:
            info(f"❓ Enter device Port ({' / '.join(DEFAULT_PORT_CHOICES)})")
            cfg["Port"] = prompt("", default=default_port)

    if not cfg["Port"] or (DEFAULT_PORT_CHOICES and cfg["Port"] not in DEFAULT_PORT_CHOICES):
        warn(f"Invalid or unsupported port '{cfg['Port']}'. Using default port {default_port}.")
        cfg["Port"] = default_port

    # Device configuration files (always required)
    if not cfg["deviceConfFileName"]:
        if args.non_interactive or not is_tty():
            raise SystemExit("Missing required: --conf-name (non-interactive).")
        info("❓ DeviceConfigFile Name")
        cfg["deviceConfFileName"] = prompt("")
    return {k: ("" if v is None else str(v)) for k, v in cfg.items()}

def show_config_update_notice(device_conf_file_name: str) -> None:
    """Show post-setup notice to update module config files in filestore manually."""
    config = load_modules_config()
    print("\n\033[33m" + "-" * 30 + "\033[0m")
    print("\033[35m🟢 CONFIGURATION REMINDER \033[0m")
    print("\033[33m" + "-" * 30 + "\033[0m")
    print("\nDevice Configuration File:")
    print(f"  - {device_conf_file_name}")
    print(f"  - Update it in: {os.path.join(FILESTORE_PATH, 'tdkvRDKServiceConfig')}")

    print(f"\nℹ️  Before running tests, update required module config files manually in:")
    print(f"   {FILESTORE_PATH}\n")

    for mod in config.get("modules", []):
        files = mod.get("config_files", [])
        if not files:
            continue
        print(f"{mod.get('name', 'unknown_module')}:")
        for conf in files:
            print(f"  - {conf}")
        print()
    success("✅ Setup completed successfully.Proceed with tdk run after updating files")
    echo()

def show_existing_vars(path: str) -> None:
    echo()
    info("ℹ️ The execution variables are already present!!")
    print(f"{YELLOW}{'-'*60}{RESET}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            print(f"{GREEN}{f.read().rstrip()}{RESET}")
    except Exception as e:
        warn(f"Could not display {path}: {e}")
    print(f"{YELLOW}{'-'*60}{RESET}")

def cmd_setup(args: argparse.Namespace) -> int:
    if not args.no_banner:
        print(BANNER)

    cfg = resolve_setup_config(args)

    if os.path.exists(args.vars_file):
        show_existing_vars(args.vars_file)
        if args.no_overwrite:
            pass
        else:
            overwrite = args.overwrite
            if not overwrite:
                if args.non_interactive or not is_tty():
                    warn("Not overwriting existing variables file (non-interactive and no --overwrite).")
                    show_config_update_notice(cfg.get("deviceConfFileName", ""))
                    return 0
                overwrite = yes_no_prompt("❓ Do you want to overwrite?", default_no=False)
            if overwrite:
                os.remove(args.vars_file)
                cfg = resolve_setup_config(args)

                save_cli_vars_file(args.vars_file, cfg)
                success("✅ Successfully saved all the configurations")
                echo()
    else:
        save_cli_vars_file(args.vars_file, cfg)
        success("✅ Successfully saved all the configurations")
        echo()

    show_config_update_notice(cfg.get("deviceConfFileName", ""))
    return 0

# -----------------------------
# EXECUTOR 
# -----------------------------
# Mock external modules (as in your executor)
from unittest.mock import MagicMock
sys.modules['tftpy'] = MagicMock()
sys.modules['MySQLdb'] = MagicMock()

# Make filestore importable as in your executor
if FILESTORE_PATH not in sys.path:
    sys.path.insert(0, FILESTORE_PATH)


try:
    import StabilityTestUtility  # noqa: F401
    import rdkv_performancelib  # noqa: F401
    import tdkStandAlonelib
    import tdklib
    import rdkv_medialib  # noqa: F401
except Exception as e:
    # Defer hard failure until actual usage; warn early
    warn(f"Warning importing support libs from filestore: {e}")

ScriptName = ""

class Tee:
    def __init__(self, *streams):
        self.streams = streams
    def write(self, data):
        for s in self.streams:
            s.write(data); s.flush()
    def flush(self):
        for s in self.streams:
            s.flush()

def read_file_with_encoding_fallback(file_path: str) -> str:
    """Read file content with fallback to alternate encodings if UTF-8 fails."""
    encodings = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']
    for enc in encodings:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
    # Last resort: read as binary and decode with errors='replace'
    try:
        with open(file_path, 'rb') as f:
            return f.read().decode('utf-8', errors='replace')
    except Exception as e:
        raise RuntimeError(f"Could not read {file_path} with any encoding: {e}")

def get_json_msg_data(primitive_test: str) -> Dict:
    """Parses primitive details directly from moduleXML files to build JSON."""
    import xml.etree.ElementTree as ET

    module_xml_root = Path(TDK_DIR) / "moduleXML"
    if not module_xml_root.exists():
        print(f"moduleXML directory not found: {module_xml_root}")
        return {}

    def _child_text(parent, tag_name: str) -> str:
        node = parent.find(tag_name)
        return (node.text or "").strip() if node is not None and node.text is not None else ""

    try:
        for xml_file in module_xml_root.rglob("*.xml"):
            try:
                root = ET.parse(xml_file).getroot()
            except Exception:
                continue

            module_name = ""
            module_elem = root.find(".//module")
            if module_elem is not None:
                module_name = (module_elem.attrib.get("name") or "").strip() or _child_text(module_elem, "moduleName")
            if not module_name:
                module_name = xml_file.stem

            primitive_nodes = root.findall(".//primitivetest") + root.findall(".//primitiveTest")
            for primitive in primitive_nodes:
                primitive_name = (primitive.attrib.get("name") or "").strip() or _child_text(primitive, "name")
                if primitive_name != primitive_test:
                    continue

                method = _child_text(primitive, "funName") or _child_text(primitive, "function") or primitive_name
                if not method:
                    continue

                params: Dict = {}

                # Newer moduleXML schema.
                for p in primitive.findall(".//primitiveTestParameter"):
                    key = _child_text(p, "parameterName") or (p.attrib.get("name") or "").strip()
                    if not key:
                        continue
                    ptype = (_child_text(p, "parameterType") or p.attrib.get("parameterType") or "STRING").upper()
                    value = _child_text(p, "value")
                    if value == "" and p.attrib.get("value") is not None:
                        value = p.attrib.get("value")

                    if ptype == "INTEGER":
                        try:
                            params[key] = int(value)
                        except Exception:
                            params[key] = 0 if value in (None, "") else value
                    else:
                        params[key] = value

                # Legacy primitive schema fallback.
                if not params:
                    for p in primitive.findall(".//parameter"):
                        key = (p.attrib.get("name") or p.attrib.get("parameterName") or "").strip()
                        if not key:
                            continue
                        ptype = (p.attrib.get("parameterType") or "STRING").upper()
                        value = p.attrib.get("value")
                        if ptype == "INTEGER":
                            try:
                                params[key] = int(value)
                            except Exception:
                                params[key] = 0 if value in (None, "") else value
                        else:
                            params[key] = value

                return {"module": module_name, "method": method, "params": params}

        print(f"No primitive found in moduleXML for: {primitive_test}")
        return {}
    except Exception as e:
        print("Please ensure valid module XML files are present in the moduleXML folder.")
        print("Error:", e)
        return {}

# --- Networking mocks using cli_variables (populated at runtime) ---
_original_urlopen = urllib.request.urlopen
def mock_urlopen(url):
    import json as _json
    mod = sys.modules.get("cli_variables")
    if mod is None:
        return _original_urlopen(url)
    if "/primitiveTest/getJson" in url:
        testName = url.split("testName=")[1].split("&")[0]
        data = get_json_msg_data(testName)
        return io.BytesIO(_json.dumps(data).encode('utf-8'))
    elif "/execution/getClientPort" in url:
        data = {"logTransferPort": "8090", "statusPort": "8088"}
        return io.BytesIO(_json.dumps(data).encode('utf-8'))
    elif "/deviceGroup/getDeviceDetails" in url:
        deviceName = getattr(mod, "deviceConfFileName", "device.config").split(".config")[0]
        data = {'status': 'SUCCESS', 'devicename': deviceName, 'deviceip': getattr(mod, "deviceIP", ""), 'category': 'RDKV', 'boxtype': '', 'mac': ''}
        return io.BytesIO(_json.dumps(data).encode('utf-8'))
    return _original_urlopen(url)
urllib.request.urlopen = mock_urlopen

import requests
_original_requests_get = getattr(requests, "get")
def mock_requests_get(url, *a, **kw):
    if "/execution/saveLoadModuleStatus" in url: return None
    if "execution/saveResultDetails" in url: return None
    return _original_requests_get(url, *a, **kw)
requests.get = mock_requests_get

# Monkeypatch functions to use cli_variables at runtime
def dummy_getThunderPortDetails(*args, **kwargs):
    mod = sys.modules.get("cli_variables")
    thunder_port = getattr(mod, "Port", "8088")
    return {'thunderPort': thunder_port}

def dummy_getDeviceDetails(*args, **kwargs):
    mod = sys.modules.get("cli_variables")
    deviceName = getattr(mod, "deviceConfFileName", "device.config").split(".config")[0]
    return {'status': 'SUCCESS', 'devicename': deviceName, 'deviceip': getattr(mod, "deviceIP",""),
            'category': 'RDKV', 'boxtype': '', 'mac': ''}

def dummy_getDeviceConfigElements(*args, **kwargs):
    return "SUCCESS"

def dummy_setResultStatus(self_or_status, status=None):
    """If called as method, signature is (self, status). As function, it's (status)."""
    if status is None:
        status = self_or_status
    status_str = str(status).upper()
    if "FAILURE" in status_str:
        new_status = "FAILURE"
    elif "SUCCESS" in status_str:
        new_status = "SUCCESS"
    else:
        return
    updated_lines = []
    summary_file = os.path.join(os.getcwd(), SUMMARY_FILENAME)
    try:
        with open(summary_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        for line in lines:
            if line.startswith(f"{ScriptName}:"):
                current_status = line.split(":", 1)[1].strip().upper() if ":" in line else ""
                # Keep FAILURE sticky for a script once seen.
                final_status = "FAILURE" if current_status == "FAILURE" or new_status == "FAILURE" else "SUCCESS"
                updated_lines.append(f"{ScriptName}:{final_status}\n")
            else:
                updated_lines.append(line)
        with open(summary_file, 'w', encoding='utf-8') as f:
            f.writelines(updated_lines)
    except Exception:
        pass
    return

# Apply monkeypatches (if modules imported successfully)
try:
    tdkStandAlonelib.getThunderPortDetails = dummy_getThunderPortDetails
    tdkStandAlonelib.getDeviceDetails = dummy_getDeviceDetails
    tdklib.getDeviceConfigElements = dummy_getDeviceConfigElements
    tdklib.PrimitiveTestCase.setResultStatus = dummy_setResultStatus
except Exception:
    pass

def dummy_setLoadModuleStatus(self_or_status, status=None):
    """If called as method, signature is (self, status). As function, it's (status)."""
    if status is None:
        status = self_or_status
    status_str = str(status).upper()
    if "FAILURE" in status_str:
        new_status = "FAILURE"
    elif "SUCCESS" in status_str:
        new_status = "SUCCESS"
    else:
        return
    updated_lines = []
    summary_file = os.path.join(os.getcwd(), SUMMARY_FILENAME)
    try:
        with open(summary_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        for line in lines:
            if line.startswith(f"{ScriptName}:"):
                current_status = line.split(":", 1)[1].strip().upper() if ":" in line else ""
                # Keep FAILURE sticky for a script once seen.
                final_status = "FAILURE" if current_status == "FAILURE" or new_status == "FAILURE" else "SUCCESS"
                updated_lines.append(f"{ScriptName}:{final_status}\n")
            else:
                updated_lines.append(line)
        with open(summary_file, 'w', encoding='utf-8') as f:
            f.writelines(updated_lines)
    except Exception:
        pass
    return

# Apply monkeypatches (if modules imported successfully)
try:
    tdklib.TDKScriptingLibrary.setLoadModuleStatus = dummy_setLoadModuleStatus
except Exception:
    pass

# -----------------------------
# Executor helpers (interactive + args)
# -----------------------------

def load_modules_config() -> Dict:
    """Load module definitions from JSON config file.
    
    Returns a dict with 'modules' key containing a list of module definitions.
    Each module has 'name' and 'config_files' (list of config file names).
    """
    try:
        if os.path.exists(TDK_MODULES_CONFIG):
            with open(TDK_MODULES_CONFIG, 'r') as f:
                return json.load(f)
    except Exception as e:
        print(f"\n⚠️  Warning: Could not load modules config from {TDK_MODULES_CONFIG}: {e}")
        print("    Using fallback hardcoded modules.\n")
    
    # Fallback hardcoded config if file not found or invalid
    return {
        "modules": [
            {"name": "vendor_test_suite", "config_files": []},
            {"name": "rdkservices", "config_files": []},
            {"name": "rdkv_media", "config_files": ["MediaValidationVariables.py"]},
            {"name": "rdkv_performance", "config_files": [
                "BrowserPerformanceVariables.py",
                "IPChangeDetectionVariables.py",
                "PerformanceTestVariables.py"
            ]},
            {"name": "rdkv_stability", "config_files": ["StabilityTestVariables.py"]},
            {"name": "RFC", "config_files": []},
            {"name": "rdkv_firecertapp", "config_files": ["FireCertAppTestVariables.py"]},
            {"name": "WebAudio", "config_files": ["WebAudioVariables.py"]},
            {"name": "DAB", "config_files": []}
        ]
    }

def available_modules() -> List[str]:
    """Get list of available module names from config."""
    config = load_modules_config()
    return [m["name"] for m in config.get("modules", [])]

def get_module_config_files(module_name: str) -> List[str]:
    """Get list of required config files for a specific module."""
    config = load_modules_config()
    for mod in config.get("modules", []):
        if mod["name"] == module_name:
            return mod.get("config_files", [])
    return []


# -----------------------------
# Test Suite helpers
# -----------------------------
def list_available_suites() -> List[str]:
    """Return list of suite names (filenames without .xml) from suites directory."""
    if not os.path.isdir(TDK_SUITES_DIR):
        return []
    return sorted(
        os.path.splitext(f)[0]
        for f in os.listdir(TDK_SUITES_DIR)
        if f.endswith(".xml")
    )

def parse_suite_xml(suite_name: str) -> Dict:
    """Parse a test suite XML file and return category, description and script list.

    Script names have '.py' appended automatically if not present.

    Returns dict with keys: name, category, description, scripts
    """
    import xml.etree.ElementTree as ET

    suite_file = os.path.join(TDK_SUITES_DIR, f"{suite_name}.xml")
    if not os.path.exists(suite_file):
        raise FileNotFoundError(f"Suite file not found: {suite_file}")

    tree = ET.parse(suite_file)
    root = tree.getroot()

    result = {
        "name": suite_name,
        "category": "",
        "description": "",
        "scripts": [],
    }

    # Find <test_suite> element (may be root or child of <xml>)
    if root.tag == "test_suite":
        test_suite = root
    else:
        test_suite = root.find("test_suite")
        if test_suite is None:
            raise ValueError(f"Suite '{suite_name}': no <test_suite> element found.")

    # Category (informational only)
    category_elem = test_suite.find("category")
    if category_elem is not None and category_elem.text:
        result["category"] = category_elem.text.strip()

    # Description
    desc_elem = test_suite.find("description")
    if desc_elem is not None and desc_elem.text:
        result["description"] = desc_elem.text.strip()

    # Scripts
    scripts_elem = test_suite.find("scripts")
    if scripts_elem is not None:
        for script_elem in scripts_elem.findall("script_name"):
            if script_elem.text and script_elem.text.strip():
                name = script_elem.text.strip()
                if not name.endswith(".py"):
                    name += ".py"
                result["scripts"].append(name)

    if not result["scripts"]:
        raise ValueError(f"Suite '{suite_name}' has no scripts defined.")

    return result


def locate_script(script_name: str) -> Optional[str]:
    """Search for a script file in TDK_DIR. Returns full path or None."""
    for root, dirs, files in os.walk(TDK_DIR):
        if script_name in files:
            return os.path.join(root, script_name)
    return None


def execute_suite(suite: Dict, cli_mod, assume_yes: bool = False) -> int:
    """Locate and execute all scripts in a parsed suite. Returns exit code."""
    scripts = suite["scripts"]
    suite_name = suite["name"]

    print("\n\033[33m" + "-" * 40 + "\033[0m")
    print(f"\033[35m🟢 RUNNING SUITE: {suite_name} \033[0m")
    print("\033[33m" + "-" * 40 + "\033[0m")
    if suite.get("description"):
        info(f"   {suite['description']}")
    if suite.get("category"):
        info(f"   Category: {suite['category']}")
    info(f"   Scripts : {len(scripts)}")
    echo()

    # Locate all scripts first
    info("Locating scripts...")
    script_paths: List[Tuple[str, str]] = []  # (script_name, full_path)
    missing = []
    for s in scripts:
        path = locate_script(s)
        if path:
            script_paths.append((s, path))
        else:
            missing.append(s)

    if missing:
        warn(f"Could not locate {len(missing)} script(s) in {TDK_DIR}:")
        for m in missing:
            print(f"  ✗ {m}")
        echo()

    if not script_paths:
        error("No scripts could be located. Aborting.")
        return 2

    info(f"Found {len(script_paths)} of {len(scripts)} scripts")
    for s, p in script_paths:
        print(f"  ✓ {s}")
    echo()

    # Determine modules involved (parent dir names) for config check
    modules_involved = set()
    for _, p in script_paths:
        parent = os.path.basename(os.path.dirname(p))
        modules_involved.add(parent)

    # Check configs for each module involved
    for mod in modules_involved:
        if not check_configs(cli_mod, mod, assume_yes=assume_yes):
            return 4

    pvs_apps_in_perf = (
        "rdkv_performance" in modules_involved and
        any(s.startswith("RDKV_CERT_PVS_Apps_") for s, _ in script_paths)
    )
    if "rdkv_media" in modules_involved or pvs_apps_in_perf:
        start_media_server()

    # Create summary and execute
    script_names_only = [s for s, _ in script_paths]
    create_summary_file(script_names_only)

    # Execute scripts - each from its own directory
    global ScriptName
    execID = random.randint(1, 100)
    execDevID = random.randint(1000, 9999)
    resultID = random.randint(1, 50)

    print("\n\033[33m" + "-" * 30 + "\033[0m")
    print("\033[35m🟢 SCRIPT EXECUTION \033[0m")
    print("\033[33m" + "-" * 30 + "\033[0m\n")

    IP = getattr(cli_mod, "deviceIP", "")
    Port = getattr(cli_mod, "Port", "")
    filestore_path = FILESTORE_ROOT
    LogPath = LOG_PATH_DEFAULT
    pid = os.getpid()

    for script_name, script_full_path in script_paths:
        ScriptName = script_name.replace(".py", "")
        module_dir = os.path.basename(os.path.dirname(script_full_path))
        log_file = None
        
        try:
            print("\n\033[34m" + "=" * 80 + "\033[0m")
            print("\033[34m⏳ " + ScriptName + "\033[0m")
            print("\033[34m" + "=" * 80 + "\033[0m\n")
            temp_script = f"{ScriptName}_script_temp_{pid}.py"

            # Read script content
            try:
                script_content = read_file_with_encoding_fallback(script_full_path)
            except Exception as e:
                error(f"Failed to read script {script_full_path}: {e}")
                dummy_setResultStatus("FAILURE")
                continue

            # Replace placeholders
            modified_script = re.sub(r"<ipaddress>", f"'{IP}'", script_content)
            modified_script = re.sub(r"<port>", "8087", modified_script)

            # Patch configureTestCase
            replacement = (
                r"\1.configureTestCase("
                r"'http://{host_ip}:8080/', "
                r"'{filestore}', "
                r"'{logpath}', "
                r"{execID}, {execDevID}, {resultID}, ip, port, 69, 8088, 55, 66, "
                r"'false', 'false', 'false', '{scriptname}')"
            ).format(host_ip=get_host_ip(), filestore=filestore_path, logpath=LogPath, execID=execID,
                     execDevID=execDevID, resultID=resultID, scriptname=ScriptName)
            modified_script = re.sub(r"([a-zA-Z0-9_]+)\.configureTestCase\([^)]*\)", replacement, modified_script)

            # Log file under suite name folder
            log_file_execute = get_log_file_path(suite_name, ScriptName)
            log_file = open(log_file_execute, "w", encoding='utf-8')

            original_stdout, original_stderr = sys.stdout, sys.stderr
            sys.stdout = Tee(sys.stdout, log_file)
            sys.stderr = Tee(sys.stderr, log_file)

            with open(temp_script, 'w', encoding='utf-8') as tf:
                tf.write(modified_script)

            try:
                script_globals = {}
                exec(compile(open(temp_script, "rb").read(), temp_script, "exec"), script_globals)
                sys.stdout = original_stdout
                sys.stderr = original_stderr
                dummy_setResultStatus("SUCCESS")
                print("\033[33m" + "=" * 80 + "\033[0m")
                print("\n✅ \033[32mSuccessfully executed", ScriptName, "\033[0m")
            except Exception as e:
                sys.stdout = original_stdout
                sys.stderr = original_stderr
                print(f"\n❌ \033[31mError executing {ScriptName}\033[0m")
                print(e)
                dummy_setResultStatus("FAILURE")
                print("\033[33m" + "=" * 80 + "\033[0m")

        except Exception as e:
            # Catch any exception during script setup or processing
            sys.stdout = original_stdout if 'original_stdout' in locals() else sys.stdout
            sys.stderr = original_stderr if 'original_stderr' in locals() else sys.stderr
            print(f"\n❌ \033[31mFailed to process script {ScriptName}\033[0m")
            print(e)
            dummy_setResultStatus("FAILURE")
            print("\033[33m" + "=" * 80 + "\033[0m")
        finally:
            # Ensure cleanup always happens
            sys.stdout = original_stdout if 'original_stdout' in locals() else sys.stdout
            sys.stderr = original_stderr if 'original_stderr' in locals() else sys.stderr
            if log_file is not None:
                try:
                    log_file.close()
                except Exception:
                    pass
            try:
                os.remove(temp_script)
            except Exception:
                pass

    if "rdkv_media" in modules_involved:
        stop_media_server()

    print_summary_table()

    # Generated files display
    print("\n\033[36m" + "=" * 60 + "\033[0m")
    print("\033[35m📁 GENERATED FILES - EXECUTION ID: {} \033[0m".format(SUMMARY_RANDOM_ID))
    print("\033[36m" + "=" * 60 + "\033[0m")

    print("\n\033[33m Log Files:\033[0m")
    for script_name, _ in script_paths:
        sn = script_name.replace(".py", "")
        log_path = get_log_file_path(suite_name, sn)
        print(f"   {log_path}")

    csv_file_path = create_csv_report(suite_name)
    print("\n\033[33m📊 Excel Report:\033[0m")
    print(f"   {csv_file_path}")

    print("\n\033[36m" + "=" * 60 + "\033[0m")
    print("\033[32m✅ All files saved successfully!\033[0m")
    print("\033[36m" + "=" * 60 + "\033[0m\n")

    # Clean up Summary file
    summary_file = os.path.join(os.getcwd(), SUMMARY_FILENAME)
    try:
        os.remove(summary_file)
    except Exception:
        pass

    if "rdkv_media" in modules_involved:
        stop_media_server()

    return 0

def select_suite_interactive() -> Optional[str]:
    """Interactively prompt user to select a test suite. Returns suite name or None."""
    suites = list_available_suites()
    if not suites:
        warn(f"No test suites found in {TDK_SUITES_DIR}")
        return None

    print("\n\033[33m" + "-" * 30 + "\033[0m")
    print("\033[35m🟢 SUITE SELECTION \033[0m")
    print("\033[33m" + "-" * 30 + "\033[0m\n")
    for i, s in enumerate(suites, 1):
        # Try to show description inline
        try:
            info_dict = parse_suite_xml(s)
            desc = f" - {info_dict['description']}" if info_dict.get("description") else ""
            print(f"{i}. {s}{desc}")
        except Exception:
            print(f"{i}. {s}")

    if not is_tty():
        error("No suite specified and no TTY available. Use --suite <name>.")
        return None

    while True:
        selection = input("\n❓ Enter the number or name of the suite: ").strip()
        if selection.isdigit():
            idx = int(selection) - 1
            if 0 <= idx < len(suites):
                return suites[idx]
            else:
                print("\n ❌ \033[33mInvalid selection. Please try again.\033[0m")
        elif selection in suites:
            return selection
        else:
            print("\n ❌ \033[33mInvalid input. Please enter a valid number or name.\033[0m")


def display_paginated(items: List[str], page_size=20):
    for i in range(0, len(items), page_size):
        for j, item in enumerate(items[i:i+page_size], i + 1):
            print(f"{j}. {item}")
        if i + page_size < len(items):
            cont = input("\n\033[33mPress Enter to see more, or type 'q' to stop: \033[0m")
            if cont.lower() == 'q':
                break

def validate_conf_files(file_list: List[str]) -> bool:
    """Validate that required config files exist in FILESTORE_PATH."""
    if not file_list:
        return True

    print("\n\033[33m" + "-" * 25 + "\033[0m")
    print("\033[35m🟢 VALIDATING CONFIGURATION FILES \033[0m")
    print("\033[33m" + "-" * 25 + "\033[0m\n")

    missing = []
    for conf_file in file_list:
        conf_path = os.path.join(FILESTORE_PATH, conf_file)
        if os.path.exists(conf_path):
            print(f"✅ Found: {conf_file}")
        else:
            missing.append(conf_file)
            print(f"❌ Missing: {conf_file}")

    if missing:
        print("\n⚠️  \033[31mThe following required configuration files are missing:\033[0m")
        for f in missing:
            print(f"  - {f}")
        print(f"\nℹ️  Please update them in: {FILESTORE_PATH}")
        return False

    print("\n✅ \033[32mAll required configuration files are present.\033[0m")
    return True

def check_configs(cli_mod, module: str, assume_yes: bool) -> bool:
    """Validate required configuration files exist in FILESTORE_PATH."""
    conf_file_list = get_module_config_files(module)

    if not conf_file_list:
        # No special conf requirements for this module
        return True

    return validate_conf_files(conf_file_list)

def update_or_append_cli_var(key: str, value: str, vars_file: Optional[str] = None):
    """Replace existing key in tdk_runner_config.py, else append."""
    vf = vars_file or find_vars_file()
    lines = []
    if os.path.exists(vf):
        with open(vf, "r", encoding="utf-8") as f:
            lines = f.readlines()
    found = False
    for i, ln in enumerate(lines):
        # Check if this line defines the variable (handle whitespace and assignment)
        stripped = ln.strip()
        if stripped.startswith(f"{key}") and ("=" in stripped):
            # Make sure it's actually the variable assignment and not a substring match
            var_part = stripped.split("=")[0].strip()
            if var_part == key:
                lines[i] = f'{key} = "{value}"\n'
                found = True
                break
    if not found:
        lines.append(f'{key} = "{value}"\n')
    with open(vf, "w", encoding="utf-8") as f:
        f.writelines(lines)

def append_cli_var(key: str, value: str, vars_file: Optional[str] = None):
    vf = vars_file or find_vars_file()
    with open(vf, "a", encoding="utf-8") as f:
        f.write(f'{key} = "{value}"\n')

def find_vars_file() -> str:
    return os.path.abspath(DEFAULT_VARS_FILE)

def select_scripts_for_module(module: str, page_size: int) -> Tuple[List[str], str]:
    """Interactive selection of scripts within the module directory; returns (selected, script_path)."""
    print("\n\033[33m" + "-" * 30 + "\033[0m")
    print("\033[35m🟢 SCRIPT SELECTION \033[0m")
    print("\033[33m" + "-" * 30 + "\033[0m\n")
    selected: List[str] = []
    script_path = ""
    for root, dirs, _ in os.walk(TDK_DIR):
        dirs[:] = [d for d in dirs if d != 'docs']
        if module in dirs:
            script_path = os.path.join(root, module)
            scripts = sorted(f for f in os.listdir(script_path) if f.endswith('.py'))
            display_paginated(scripts, page_size=page_size)
            entries = input("\n❓ Enter the number(s) or name(s) of scripts (separated by space): ").strip()
            if entries.lower() == "all":
                print("\n✅ Running ALL scripts")
                return scripts, script_path
            for entry in entries.split():
                if entry.isdigit():
                    idx = int(entry) - 1
                    if 0 <= idx < len(scripts):
                        selected.append(scripts[idx])
                elif entry in scripts:
                    selected.append(entry)
            break
    if selected:
        print("\n✅ \033[32mYou selected : \033[0m", selected)
    else:
        print("❌ \033[33mYou have not selected any valid script to execute.")
        print("🚫 \033[31mExiting!!\033[0m")
    return selected, script_path

def create_summary_file(scripts: List[str]):
    summary_file = os.path.join(os.getcwd(), SUMMARY_FILENAME)
    with open(summary_file, 'w', encoding='utf-8') as f:
        for script in scripts:
            script_name = os.path.basename(script).replace(".py", "")
            # Start as PENDING; final state is set during execution callbacks.
            f.write(f"{script_name}:PENDING\n")

def extract_pre_reqs(log_text):
    pre_reqs = []

    plugin_pre_req_section = re.search(
    r"#-+\s*Plugin Pre-requisite\s*-+#(.*?)Plugin Pre-requisite Status\s*:\s*\w+",
    log_text,
    re.DOTALL
)
    if plugin_pre_req_section:
        section_text = plugin_pre_req_section.group(1)
        pre_req_pattern = re.compile(
        r"(Pre Requisite\s*:\s*(.+?)\n"          # name
        r"(.*?)"                                 # full log
        r"#--------- \[Pre-requisite Status\] : (\w+) ----------#)",
        re.DOTALL
    )
        for match in pre_req_pattern.finditer(section_text):
            full_log = match.group(1).strip()
            name = match.group(2).strip()
            status = match.group(4).strip()
            pre_reqs.append((name, status, full_log))
    return pre_reqs

def extract_post_reqs(log_lines):
    post_reqs = []

    pattern_post = re.compile(
    r"Post Requisite\s*:\s*(.+?)\n"  # capture post-requisite name
    r"(.*?)"                         # capture all log in non-greedy mode
    r"#--------- \[Post-requisite Status\] : (\w+) ----------#",  # capture status
    re.DOTALL
)
    for match in pattern_post.finditer(log_lines):
        post_req_name = match.group(1).strip()
        post_req_log = match.group(2).strip()
        post_req_status = match.group(3).strip()

        full_log = f"Post Requisite : {post_req_name}\n{post_req_log}\n#--------- [Post-requisite Status] : {post_req_status} ----------#"
    
        post_reqs.append((post_req_name, post_req_status, full_log))
    
    return post_reqs

def extract_test_cases(log_lines):
    test_cases = []

    pattern_tc = re.compile(
    r"(#=+.*?\n"                                  # start delimiter
    r"TEST CASE NAME\s*:\s*(.+?)\n"               # test case name
    r".*?"                                        # everything in between
    r"\[TEST EXECUTION STATUS\]\s*:\s*([^\s\]]+)" # test execution status (allows N/A)
    r".*?##\n)",                                  # end delimiter
    re.DOTALL
)
    for match in pattern_tc.finditer(log_lines):
        full_log = match.group(1).strip()
        tc_name = match.group(2).strip()
        tc_status = match.group(3).strip()

        test_cases.append((tc_name, tc_status, full_log))
    return test_cases

def parse_log_file(log_file_path):
    if not os.path.exists(log_file_path):
        return [], [], [], "Log file not found"

    with open(log_file_path, "r", encoding="utf-8") as f:
       # log_lines = [line.rstrip() for line in f]
       log_lines = f.read()

    pre_reqs = extract_pre_reqs(log_lines)
    test_cases = extract_test_cases(log_lines)
    post_reqs = extract_post_reqs(log_lines)

    return pre_reqs, test_cases, post_reqs, None

def create_csv_report(selected_module: str):
    output_dir = os.path.join("CSV_reports", selected_module)
    os.makedirs(output_dir, exist_ok=True)

    # Read randomized summary file
    summary_data = []
    with open(SUMMARY_FILENAME, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or ':' not in line:
                continue
            script_name, status = line.split(":", 1)
            summary_data.append((script_name.strip(), status.strip()))

    try:
        import openpyxl
        from openpyxl import Workbook
        
        excel_file_name = f"TDK_ExecutionResult_{SUMMARY_RANDOM_ID}.xlsx"
        excel_file_path = os.path.join(output_dir, excel_file_name)
        
        wb = Workbook()
        wb.remove(wb.active)  # Remove default sheet
        
        if selected_module.lower() in ("rdkservices", "vendor_test_suite"):
            # Create separate sheets for each script
            for script_name, _ in summary_data:
                log_file_path = get_log_file_path(selected_module, script_name)
                pre_reqs, test_cases, post_reqs, error = parse_log_file(log_file_path)
                if error:
                    continue
                
                # Create a new sheet for each script
                ws = wb.create_sheet(title=script_name)
                row_num = 1
                
                # Pre-Requisites section
                if pre_reqs:
                    ws.append(["PRE-REQUISITES"])
                    ws.append(["Sl. No.", "Pre-Requisite Name", "Status", "Log"])
                    for idx, (name, status, log) in enumerate(pre_reqs, 1):
                        ws.append([idx, name, status, log])
                    ws.append([])  # Empty row
                
                # Test Cases section
                ws.append(["TEST CASES"])
                ws.append(["Sl. No.", "TestCase Name", "Status", "Log"])
                for idx, (name, status, log) in enumerate(test_cases, 1):
                    ws.append([idx, name, status, log])
                ws.append([])  # Empty row
                
                # Post-Requisites section
                if post_reqs:
                    ws.append(["POST-REQUISITES"])
                    ws.append(["Sl. No.", "Post-Requisite Name", "Status", "Log"])
                    for idx, (name, status, log) in enumerate(post_reqs, 1):
                        ws.append([idx, name, status, log])
        else:
            # Single sheet for other modules
            ws = wb.create_sheet(title="Test Results")
            ws.append(["Sl.No", "ScriptName", "Status", "Log"])
            for idx, (script_name, status) in enumerate(summary_data, start=1):
                log_file_path = get_log_file_path(selected_module, script_name)
                if os.path.exists(log_file_path):
                    with open(log_file_path, "r", encoding="utf-8") as logf:
                        log_content = logf.read()
                else:
                    log_content = "Log file not found"
                ws.append([idx, script_name, status, log_content])
        
        wb.save(excel_file_path)
        return excel_file_path
        
    except ImportError as e:
        print(f"Error importing openpyxl: {e}")
        # Fallback to CSV if openpyxl not available
        print("⚠️ openpyxl not available, falling back to CSV format")
        print("   Install with: pip install openpyxl")
        
        csv_file_name = f"TDK_ExecutionResult_{SUMMARY_RANDOM_ID}.csv"
        csv_file_path = os.path.join(output_dir, csv_file_name)
        
        with open(csv_file_path, 'w', newline="", encoding="utf-8") as csvfile:
            writer = csv.writer(csvfile)
            
            if selected_module.lower() in ("rdkservices", "vendor_test_suite"):
                # --- Pre-Requisites ---
                pre_counter = 1
                pre_written = False
                for script_name, _ in summary_data:
                    log_file_path = get_log_file_path(selected_module, script_name)
                    pre_reqs, test_cases, post_reqs, error = parse_log_file(log_file_path)
                    if error:
                        continue
                    if pre_reqs and not pre_written:
                        writer.writerow(["Sl. No.", "Pre-Requisite Name", "Status", "Log"])
                        pre_written = True
                    for name, status, log in pre_reqs:
                        writer.writerow([pre_counter, name, status, log])
                        pre_counter += 1
                if pre_written:
                    writer.writerow([])

                # --- Test Cases ---
                writer.writerow(["Sl. No.", "TestCase Name", "Status", "Log"])
                test_counter = 1
                for script_name, _ in summary_data:
                    log_file_path = get_log_file_path(selected_module, script_name)
                    pre_reqs, test_cases, post_reqs, error = parse_log_file(log_file_path)
                    if error:
                        continue
                    for name, status, log in test_cases:
                        writer.writerow([test_counter, name, status, log])
                        test_counter += 1
                writer.writerow([])

                # --- Post-Requisites ---
                post_counter = 1
                post_written = False
                for script_name, _ in summary_data:
                    log_file_path = get_log_file_path(selected_module, script_name)
                    pre_reqs, test_cases, post_reqs, error = parse_log_file(log_file_path)
                    if error:
                        continue
                    if post_reqs and not post_written:
                        writer.writerow(["Sl. No.", "Post-Requisite Name", "Status", "Log"])
                        post_written = True
                    for name, status, log in post_reqs:
                        writer.writerow([post_counter, name, status, log])
                        post_counter += 1
            else:
                # Existing logic for other modules
                writer.writerow(["Sl.No", "ScriptName", "Status", "Log"])
                for idx, (script_name, status) in enumerate(summary_data, start=1):
                    log_file_path = get_log_file_path(selected_module, script_name)
                    if os.path.exists(log_file_path):
                        with open(log_file_path, "r", encoding="utf-8") as logf:
                            log_content = logf.read()
                    else:
                        log_content = "Log file not found"
                    writer.writerow([idx, script_name, status, log_content])
        
        return csv_file_path

def print_summary_table():
    GREEN = '\033[32m'; RED = '\033[31m'; BLUE = '\033[34m'; RESET = '\033[0m'
    tname, status, tid = [], [], []
    with open(SUMMARY_FILENAME, 'r', encoding='utf-8') as f:
        for idx, line in enumerate(f, start=1):
            line = line.strip()
            if not line or ':' not in line:
                continue
            name, stat = line.split(':', 1)
            tname.append(name.strip())
            status.append(stat.strip())
            tid.append(f"{idx:02d}")
    max_name_length = max(map(len, tname)) if tname else 12
    max_status_length = max(map(len, status)) if status else 6
    total_width = 13 + max_name_length + max_status_length + 4
    print("\n\033[33m" + "-" * 40 + "\033[0m")
    print("\033[35m🟢 EXECUTION SUMMARY \033[0m")
    print("\033[33m" + "-" * 40 + "\033[0m\n")
    print("|", '-' * total_width, "|")
    print(f'| {BLUE}%-11s{RESET} | {BLUE}%-*s{RESET} | {BLUE}%-*s{RESET} |' % ("TESTCASE ID", max_name_length, "TESTCASE NAME", max_status_length, "STATUS"))
    print("|", '-' * total_width, "|")
    for i in range(len(tid)):
        stat = status[i].upper()
        color = GREEN if stat == "SUCCESS" else (RED if stat == "FAILURE" else RESET)
        colored = f"{color}{status[i]}{RESET}"
        print(f'| %-11s | %-*s | %-*s |' % (tid[i], max_name_length, tname[i], max_status_length, colored))
    print("|", '-' * total_width, "|")

def execute_python_scripts(script_list: List[str], script_path: str, cli_mod, module: str) -> None:
    """Execute each script with IP/Port substitutions and configureTestCase patching."""
    global ScriptName
    execID = random.randint(1,100)
    execDevID = random.randint(1000,9999)
    resultID = random.randint(1,50)

    print("\n\033[33m" + "-" * 30 + "\033[0m")
    print("\033[35m🟢 SCRIPT EXECUTION \033[0m")
    print("\033[33m" + "-" * 30 + "\033[0m\n")

    IP = getattr(cli_mod, "deviceIP", "")
    Port = getattr(cli_mod, "Port", "")
    filestore_path = FILESTORE_ROOT
    LogPath = LOG_PATH_DEFAULT
    pid = os.getpid()

    needs_media_server = module == "rdkv_media" or (
        module == "rdkv_performance" and
        any(os.path.basename(s).startswith("RDKV_CERT_PVS_Apps_") for s in script_list)
    )
    if needs_media_server:
        start_media_server()

    for script in script_list:
        ScriptName = os.path.basename(script).replace(".py", "")
        log_file = None
        
        try:
            print("\n\033[34m" + "=" * 80 + "\033[0m")
            print("\033[34m⏳ " + ScriptName + "\033[0m")
            print("\033[34m" + "=" * 80 + "\033[0m\n")
            temp_script = f"{ScriptName}_script_temp_{pid}.py"
            Script = os.path.join(script_path, script)

            # Read script content
            try:
                script_content = read_file_with_encoding_fallback(Script)
            except Exception as e:
                error(f"Failed to read script {Script}: {e}")
                dummy_setResultStatus("FAILURE")
                continue

            # Replace placeholders
            modified_script = re.sub(r"<ipaddress>", f"'{IP}'", script_content)
            modified_script = re.sub(r"<port>", "8087", modified_script)

            # Patch configureTestCase call with your arguments
            replacement = (
                r"\1.configureTestCase("
                r"'http://{host_ip}:8080/', "
                r"'{filestore}', "
                r"'{logpath}', "
                r"{execID}, {execDevID}, {resultID}, ip, port, 69, 8088, 55, 66, "
                r"'false', 'false', 'false', '{scriptname}')"
            ).format(host_ip=get_host_ip(), filestore=filestore_path, logpath=LogPath, execID=execID,
                     execDevID=execDevID, resultID=resultID, scriptname=ScriptName)
            modified_script = re.sub(r"([a-zA-Z0-9_]+)\.configureTestCase\([^)]*\)", replacement, modified_script)

            # Set up logging with random and module folder
            log_file_execute = get_log_file_path(module, ScriptName)
            log_file = open(log_file_execute, "w", encoding='utf-8')

            # Tee stdout/stderr
            original_stdout, original_stderr = sys.stdout, sys.stderr
            sys.stdout = Tee(sys.stdout, log_file)
            sys.stderr = Tee(sys.stderr, log_file)

            # Write and exec temp script
            with open(temp_script, 'w', encoding='utf-8') as tf:
                tf.write(modified_script)

            try:
                script_globals = {}
                exec(compile(open(temp_script, "rb").read(), temp_script, "exec"), script_globals)
                sys.stdout = original_stdout
                sys.stderr = original_stderr
                dummy_setResultStatus("SUCCESS")
                print("\033[33m" + "=" * 80 + "\033[0m")
                print("\n✅ \033[32mSuccessfully executed", ScriptName, "\033[0m")
            except Exception as e:
                sys.stdout = original_stdout
                sys.stderr = original_stderr
                print(f"\n❌ \033[31mError executing {ScriptName}\033[0m")
                print(e)
                dummy_setResultStatus("FAILURE")
                print("\033[33m" + "=" * 80 + "\033[0m")

        except Exception as e:
            # Catch any exception during script setup or processing
            sys.stdout = original_stdout if 'original_stdout' in locals() else sys.stdout
            sys.stderr = original_stderr if 'original_stderr' in locals() else sys.stderr
            print(f"\n❌ \033[31mFailed to process script {ScriptName}\033[0m")
            print(e)
            dummy_setResultStatus("FAILURE")
            print("\033[33m" + "=" * 80 + "\033[0m")
        finally:
            # Ensure cleanup always happens
            sys.stdout = original_stdout if 'original_stdout' in locals() else sys.stdout
            sys.stderr = original_stderr if 'original_stderr' in locals() else sys.stderr
            if log_file is not None:
                try:
                    log_file.close()
                except Exception:
                    pass
            try:
                os.remove(temp_script)
            except Exception:
                pass

    if module == "rdkv_media":
        stop_media_server()

    print_summary_table()
    
    # Display all generated files in a user-friendly format
    print("\n\033[36m" + "=" * 60 + "\033[0m")
    print("\033[35m📁 GENERATED FILES - EXECUTION ID: {} \033[0m".format(SUMMARY_RANDOM_ID))
    print("\033[36m" + "=" * 60 + "\033[0m")
    
    print("\n\033[33m Log Files:\033[0m")
    for script in script_list:
        script_name = os.path.basename(script).replace(".py", "")
        log_path = get_log_file_path(module, script_name)
        print(f"   {log_path}")
    
    csv_file_path = create_csv_report(module)
    print("\n\033[33m📊 Excel Report:\033[0m")
    print(f"   {csv_file_path}")
    
    print("\n\033[36m" + "=" * 60 + "\033[0m")
    print("\033[32m✅ All files saved successfully!\033[0m")
    print("\033[36m" + "=" * 60 + "\033[0m\n")
    
    # Clean up Summary file
    summary_file = os.path.join(os.getcwd(), SUMMARY_FILENAME)
    try:
        os.remove(summary_file)
    except Exception:
        pass

# -----------------------------
# RUN command orchestration
# -----------------------------
def check_setup_or_fail(vars_file: str) -> str:
    resolved = os.path.abspath(vars_file)
    if os.path.exists(resolved):
        return resolved
    error("Setup not completed for the current context.")
    print(f"Expected variables file not found: {GREEN}{resolved}{RESET}")
    print(f"Current directory: {GREEN}{os.getcwd()}{RESET}")
    print(f"Please run: {GREEN}tdk setup{RESET}  (with arguments or interactively)")
    print("\nTip: You can specify a custom variables file:")
    print(f"    {GREEN}tdk setup --vars-file /path/to/tdk_runner_config.py{RESET}")
    sys.exit(3)

def cmd_run(args: argparse.Namespace) -> int:
    effective_vars = check_setup_or_fail(args.vars_file)
    if not args.no_banner:
        print(BANNER)

    # Import cli_variables and overlay overrides
    cli_mod = import_cli_variables_module(effective_vars)

    # Apply overrides (from CLI)
    if args.ip: setattr(cli_mod, "deviceIP", args.ip)
    if args.port: setattr(cli_mod, "Port", args.port)
    if args.conf_name: setattr(cli_mod, "deviceConfFileName", args.conf_name)

    # Validate minimal vars for run
    required = ["deviceIP", "Port", "deviceConfFileName"]
    missing = [k for k in required if not getattr(cli_mod, k, "")]
    if missing:
        error("Setup file is incomplete:")
        for k in missing: print(f"  - {k}")
        print(f"Please run: {GREEN}tdk setup{RESET} to complete the configuration, or pass overrides.")
        return 3

    # Handle --list-suites
    if getattr(args, "list_suites", False):
        suites = list_available_suites()
        if not suites:
            warn(f"No test suites found in {TDK_SUITES_DIR}")
            return 0
        echo()
        info("Available test suites:")
        print(f"{YELLOW}{'-'*50}{RESET}")
        for s in suites:
            try:
                sd = parse_suite_xml(s)
                desc = f" - {sd['description']}" if sd.get("description") else ""
                cat = f" [{sd['category']}]" if sd.get("category") else ""
                print(f"  {GREEN}{s}{RESET}{cat}{desc}")
            except Exception:
                print(f"  {s}")
        print(f"{YELLOW}{'-'*50}{RESET}")
        echo()
        info(f"Run a suite with: tdk run --suite <name>")
        return 0

    # Handle --suite (run a predefined test suite)
    if args.suite:
        suite_name = args.suite
        try:
            suite = parse_suite_xml(suite_name)
        except FileNotFoundError:
            error(f"Suite '{suite_name}' not found in {TDK_SUITES_DIR}")
            info("Available suites:")
            for s in list_available_suites():
                print(f"  - {s}")
            return 2
        except ValueError as e:
            error(str(e))
            return 2

        return execute_suite(suite, cli_mod, assume_yes=args.assume_yes)

    # If no module/script/suite specified interactively, offer suite selection
    if not args.module and not args.script and is_tty():
        suites = list_available_suites()
        if suites:
            print("\n\033[33m" + "-" * 30 + "\033[0m")
            print("\033[35m🟢 EXECUTION MODE \033[0m")
            print("\033[33m" + "-" * 30 + "\033[0m\n")
            print("1. Select module and scripts")
            print("2. Run a test suite")
            mode_choice = input("\n❓ Choose execution mode (1 or 2): ").strip()
            if mode_choice == "2":
                suite_name = select_suite_interactive()
                if not suite_name:
                    return 2
                try:
                    suite = parse_suite_xml(suite_name)
                except ValueError as e:
                    error(str(e))
                    return 2

                return execute_suite(suite, cli_mod, assume_yes=args.assume_yes)

    # Choose module
    if args.module:
        module = args.module
    else:
        # Interactive module selection
        modules_to_select = available_modules()
        print("\n\033[33m" + "-" * 30 + "\033[0m")
        print("\033[35m🟢 MODULE SELECTION \033[0m")
        print("\033[33m" + "-" * 30 + "\033[0m\n")
        for i, m in enumerate(modules_to_select, 1):
            print(f"{i}. {m}")
        if not is_tty():
            error("No module specified and no TTY available to prompt. Use --module <name>.")
            return 2
        while True:
            selection = input("\n❓ Enter the number or the name of the module : ").strip()
            if selection.isdigit():
                idx = int(selection) - 1
                if 0 <= idx < len(modules_to_select):
                    module = modules_to_select[idx]; break
                else:
                    print("\n ❌ \033[33mInvalid selection. Please try again.\033[0m")
            elif selection in modules_to_select:
                module = selection; break
            else:
                print("\n ❌ \033[33mInvalid input. Please enter a valid number or name.\033[0m")
        print("\n✅ \033[32mYou selected : \033[0m", module)

    # Validate required configuration files in filestore
    if not check_configs(cli_mod, module, assume_yes=args.assume_yes):
        return 4

    # Script selection
    if args.script:
        # Non-interactive list of scripts
        # Find module path
        script_path = ""
        for root, dirs, _ in os.walk(TDK_DIR):
            dirs[:] = [d for d in dirs if d != 'docs']
            if module in dirs:
                script_path = os.path.join(root, module)
                break
        if not script_path:
            error(f"Module directory not found for '{module}' under {TDK_DIR}")
            return 2
        scripts = args.script[:]  # use as provided
        print("\n✅ \033[32mYou selected : \033[0m", scripts)
    else:
        if not is_tty():
            error("No scripts provided and no TTY to select interactively. Use --script <name> (can repeat).")
            return 2
        scripts, script_path = select_scripts_for_module(module, args.page_size)
        if not scripts:
            return 2

    # Create Summary and run
    create_summary_file(scripts)
    # If scripts provided via args, ensure script_path resolved
    if not script_path:
        for root, dirs, _ in os.walk(TDK_DIR):
            dirs[:] = [d for d in dirs if d != 'docs']
            if module in dirs:
                script_path = os.path.join(root, module)
                break
    execute_python_scripts(scripts, script_path, cli_mod, module)
    return 0

# -----------------------------
# Report viewer
# -----------------------------
REPORT_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TDK Test Report</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh}
.header{background:#1e293b;border-bottom:1px solid #334155;padding:1.2rem 2rem;display:flex;align-items:center;gap:1rem}
.header h1{font-size:1.4rem;color:#f8fafc}
.header .badge{background:#3b82f6;color:#fff;padding:0.25rem 0.75rem;border-radius:99px;font-size:0.75rem;font-weight:600}
.container{max-width:1400px;margin:0 auto;padding:2rem}
.meta{display:flex;gap:2rem;margin-bottom:1.5rem;flex-wrap:wrap}
.meta-item{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:0.8rem 1.2rem}
.meta-item label{font-size:0.7rem;text-transform:uppercase;letter-spacing:0.05em;color:#94a3b8;display:block;margin-bottom:0.2rem}
.meta-item span{font-size:1rem;font-weight:600;color:#f1f5f9}
.tabs{display:flex;gap:0.5rem;margin-bottom:1rem;flex-wrap:wrap}
.tab{padding:0.5rem 1rem;border-radius:6px;cursor:pointer;font-size:0.85rem;background:#1e293b;border:1px solid #334155;color:#94a3b8;transition:all 0.2s}
.tab:hover{border-color:#3b82f6;color:#e2e8f0}
.tab.active{background:#3b82f6;border-color:#3b82f6;color:#fff}
.summary-bar{display:flex;gap:1.5rem;margin-bottom:1.5rem;padding:1rem;background:#1e293b;border-radius:8px;border:1px solid #334155}
.summary-bar .stat{text-align:center}
.summary-bar .stat .num{font-size:1.8rem;font-weight:700}
.summary-bar .stat .lbl{font-size:0.7rem;text-transform:uppercase;color:#94a3b8}
.stat.total .num{color:#f1f5f9}
.stat.pass .num{color:#10b981}
.stat.fail .num{color:#ef4444}
table{width:100%;border-collapse:collapse;background:#1e293b;border-radius:8px;overflow:hidden;border:1px solid #334155}
th{background:#334155;padding:0.75rem 1rem;text-align:left;font-size:0.75rem;text-transform:uppercase;letter-spacing:0.05em;color:#94a3b8}
td{padding:0.75rem 1rem;border-top:1px solid #1e293b;font-size:0.85rem;vertical-align:top}
tr:hover td{background:#334155}
.status-pass{color:#10b981;font-weight:600}
.status-fail{color:#ef4444;font-weight:600}
.log-toggle{cursor:pointer;color:#3b82f6;font-size:0.8rem;text-decoration:underline}
.log-content{display:none;margin-top:0.5rem;background:#0f172a;border:1px solid #334155;border-radius:6px;padding:0.75rem;font-family:'Fira Code',monospace;font-size:0.75rem;white-space:pre-wrap;max-height:400px;overflow-y:auto;color:#cbd5e1}
.log-content.open{display:block}
.search{margin-bottom:1rem}
.search input{background:#1e293b;border:1px solid #334155;border-radius:6px;padding:0.6rem 1rem;color:#e2e8f0;font-size:0.9rem;width:300px}
.search input:focus{outline:none;border-color:#3b82f6}
.filter-row{display:flex;gap:0.5rem;align-items:center;margin-bottom:1rem}
.filter-btn{padding:0.4rem 0.8rem;border-radius:6px;cursor:pointer;font-size:0.8rem;background:#1e293b;border:1px solid #334155;color:#94a3b8}
.filter-btn:hover,.filter-btn.active{border-color:#3b82f6;color:#e2e8f0}
.empty{text-align:center;padding:3rem;color:#64748b;font-size:1rem}
</style>
</head>
<body>
<div class="header">
  <h1>TDK Test Report</h1>
  <span class="badge">v""" + VERSION + """</span>
</div>
<div class="container">
  <div class="meta" id="meta"></div>
  <div class="summary-bar" id="summary"></div>
  <div class="search"><input type="text" id="searchInput" placeholder="Search test cases..."></div>
  <div class="filter-row">
    <span style="color:#94a3b8;font-size:0.8rem;">Filter:</span>
    <div class="filter-btn active" data-filter="all">All</div>
    <div class="filter-btn" data-filter="SUCCESS">Pass</div>
    <div class="filter-btn" data-filter="FAILURE">Fail</div>
  </div>
  <div class="tabs" id="tabs"></div>
  <div id="tableContainer"></div>
</div>
<script>
const DATA = __REPORT_DATA__;

let activeSheet = 0;
let activeFilter = 'all';

function init() {
  renderMeta();
  renderSummary();
  if (DATA.sheets.length > 1) renderTabs();
  renderTable();
  document.getElementById('searchInput').addEventListener('input', renderTable);
  document.querySelectorAll('.filter-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      activeFilter = btn.dataset.filter;
      renderTable();
    });
  });
}

function renderMeta() {
  const m = document.getElementById('meta');
  const items = [
    {label: 'Report File', value: DATA.filename},
    {label: 'Module', value: DATA.module || '-'},
    {label: 'Generated', value: DATA.generated || '-'},
    {label: 'Total Scripts', value: DATA.total_scripts || '-'},
  ];
  m.innerHTML = items.map(i => `<div class="meta-item"><label>${i.label}</label><span>${i.value}</span></div>`).join('');
}

function renderSummary() {
  const s = document.getElementById('summary');
  let total = 0, pass = 0, fail = 0;
  DATA.sheets.forEach(sheet => {
    sheet.rows.forEach(row => {
      const st = (row.status || '').toUpperCase();
      total++;
      if (st === 'SUCCESS') pass++;
      else if (st === 'FAILURE') fail++;
    });
  });
  s.innerHTML = `
    <div class="stat total"><div class="num">${total}</div><div class="lbl">Total</div></div>
    <div class="stat pass"><div class="num">${pass}</div><div class="lbl">Passed</div></div>
    <div class="stat fail"><div class="num">${fail}</div><div class="lbl">Failed</div></div>
  `;
}

function renderTabs() {
  const t = document.getElementById('tabs');
  t.innerHTML = DATA.sheets.map((s, i) =>
    `<div class="tab ${i===activeSheet?'active':''}" data-idx="${i}">${s.name}</div>`
  ).join('');
  t.querySelectorAll('.tab').forEach(tab => {
    tab.addEventListener('click', () => {
      activeSheet = parseInt(tab.dataset.idx);
      renderTabs(); renderTable();
    });
  });
}

function renderTable() {
  const c = document.getElementById('tableContainer');
  const sheet = DATA.sheets[activeSheet];
  if (!sheet || !sheet.rows.length) { c.innerHTML = '<div class="empty">No data</div>'; return; }
  const query = document.getElementById('searchInput').value.toLowerCase();
  let rows = sheet.rows.filter(r => {
    if (activeFilter !== 'all' && (r.status||'').toUpperCase() !== activeFilter) return false;
    if (query && !(r.name||'').toLowerCase().includes(query)) return false;
    return true;
  });
  let html = '<table><thead><tr><th>#</th><th>Test Case</th><th>Status</th><th>Log</th></tr></thead><tbody>';
  rows.forEach((r, i) => {
    const st = (r.status||'').toUpperCase();
    const cls = st === 'SUCCESS' ? 'status-pass' : (st === 'FAILURE' ? 'status-fail' : '');
    const logId = `log_${activeSheet}_${i}`;
    html += `<tr>
      <td>${i+1}</td>
      <td>${escHtml(r.name||'')}</td>
      <td class="${cls}">${escHtml(r.status||'')}</td>
      <td>${r.log ? `<span class="log-toggle" onclick="toggleLog('${logId}')">View Log</span><div class="log-content" id="${logId}">${escHtml(r.log)}</div>` : '-'}</td>
    </tr>`;
  });
  html += '</tbody></table>';
  c.innerHTML = html;
}

function toggleLog(id) {
  document.getElementById(id).classList.toggle('open');
}

function escHtml(s) {
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

init();
</script>
</body>
</html>"""


def _find_latest_report(base_dir: str = ".") -> Optional[str]:
    """Find the most recently modified Excel/CSV report file."""
    reports_dir = os.path.join(base_dir, "CSV_reports")
    if not os.path.isdir(reports_dir):
        return None
    candidates = []
    for root, dirs, files in os.walk(reports_dir):
        for f in files:
            if f.endswith((".xlsx", ".csv")):
                full = os.path.join(root, f)
                candidates.append((os.path.getmtime(full), full))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def _parse_report_file(filepath: str) -> Dict:
    """Parse an Excel or CSV report into a structured dict for the HTML viewer."""
    filename = os.path.basename(filepath)
    module = ""
    parts = filepath.replace("\\", "/").split("/")
    for i, p in enumerate(parts):
        if p == "CSV_reports" and i + 1 < len(parts):
            module = parts[i + 1]
            break

    result = {
        "filename": filename,
        "module": module,
        "generated": datetime.fromtimestamp(os.path.getmtime(filepath)).strftime("%Y-%m-%d %H:%M:%S"),
        "total_scripts": 0,
        "sheets": [],
    }

    if filepath.endswith(".xlsx"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows_data = []
                header_row = None
                for row in ws.iter_rows(values_only=True):
                    cells = [str(c) if c is not None else "" for c in row]
                    if not header_row:
                        # Detect header row
                        lower_cells = [c.lower() for c in cells]
                        if any("name" in c for c in lower_cells) and any("status" in c for c in lower_cells):
                            header_row = cells
                            continue
                        # Skip section headers
                        if cells[0] in ("PRE-REQUISITES", "TEST CASES", "POST-REQUISITES"):
                            continue
                        continue
                    if not any(cells):
                        header_row = None  # Reset for next section
                        continue
                    # Map columns
                    name_idx = next((i for i, h in enumerate(header_row) if "name" in h.lower()), 1)
                    status_idx = next((i for i, h in enumerate(header_row) if "status" in h.lower()), 2)
                    log_idx = next((i for i, h in enumerate(header_row) if "log" in h.lower()), 3)
                    name = cells[name_idx] if name_idx < len(cells) else ""
                    status = cells[status_idx] if status_idx < len(cells) else ""
                    log = cells[log_idx] if log_idx < len(cells) else ""
                    if name:
                        rows_data.append({"name": name, "status": status, "log": log})
                result["sheets"].append({"name": sheet_name, "rows": rows_data})
            wb.close()
        except ImportError:
            warn("openpyxl not available, trying CSV fallback...")
            return _parse_csv_report(filepath, result)
    elif filepath.endswith(".csv"):
        return _parse_csv_report(filepath, result)

    result["total_scripts"] = sum(len(s["rows"]) for s in result["sheets"])
    return result


def _parse_csv_report(filepath: str, result: Dict) -> Dict:
    """Parse CSV report file."""
    rows_data = []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = None
            for row in reader:
                if not row or not any(row):
                    header = None
                    continue
                if not header:
                    lower = [c.lower() for c in row]
                    if any("name" in c for c in lower) and any("status" in c for c in lower):
                        header = row
                        continue
                    continue
                name_idx = next((i for i, h in enumerate(header) if "name" in h.lower()), 1)
                status_idx = next((i for i, h in enumerate(header) if "status" in h.lower()), 2)
                log_idx = next((i for i, h in enumerate(header) if "log" in h.lower()), 3)
                name = row[name_idx] if name_idx < len(row) else ""
                status = row[status_idx] if status_idx < len(row) else ""
                log = row[log_idx] if log_idx < len(row) else ""
                if name:
                    rows_data.append({"name": name, "status": status, "log": log})
    except Exception as e:
        warn(f"Error reading CSV: {e}")

    result["sheets"] = [{"name": "Results", "rows": rows_data}]
    result["total_scripts"] = len(rows_data)
    return result


def cmd_report(args: argparse.Namespace) -> int:
    """Serve an interactive HTML report viewer in the browser."""
    import http.server
    import threading
    import webbrowser

    # Find report file
    report_file = getattr(args, "file", None)
    if not report_file:
        report_file = _find_latest_report()
        if not report_file:
            error("No report files found in ./CSV_reports/")
            info("Run some tests first with: tdk run")
            return 1

    if not os.path.exists(report_file):
        error(f"Report file not found: {report_file}")
        return 1

    info(f"Loading report: {report_file}")
    report_data = _parse_report_file(os.path.abspath(report_file))

    # Build HTML
    import json as _json
    html = REPORT_HTML_TEMPLATE.replace("__REPORT_DATA__", _json.dumps(report_data, ensure_ascii=False))

    # Serve
    port = args.port

    class ReportHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            content = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        def log_message(self, format, *a):
            pass  # Suppress access logs

    server = http.server.HTTPServer(("0.0.0.0", port), ReportHandler)

    # Get the machine's actual IP for remote access
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "0.0.0.0"

    url = f"http://{local_ip}:{port}"

    echo()
    success(f"Report viewer running at:")
    info(f"  ➜  {url}")
    info(f"     http://127.0.0.1:{port}  (local only)")
    echo()
    info("Open the above URL in your browser.")
    info("Press Ctrl+C to stop")
    echo()

    if not args.no_open:
        try:
            threading.Timer(0.5, lambda: webbrowser.open(url)).start()
        except Exception:
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        echo()
        info("Server stopped.")
    finally:
        server.server_close()

    return 0

# -----------------------------
# Entrypoint
# -----------------------------


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "setup":
        return cmd_setup(args)
    elif args.command == "run":
        return cmd_run(args)
    elif args.command == "report":
        return cmd_report(args)
    else:
        parser.print_help(); return 2

if __name__ == "__main__":
    sys.exit(main())

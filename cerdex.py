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

#!/usr/bin/env python3
"""CERDEX — single entry point for the tdk CLI and the web UI.

After `sudo ./install.sh` this launcher *is* the `tdk` command:

    tdk  /  tdk run               ask whether to host the web UI, else run the CLI
    tdk --ui                      host the web UI (no prompt)
    tdk --cli [tdk args]          run the tdk CLI (no prompt)
    tdk <tdk args>                e.g. `run --suite X` — runs the CLI directly

From a repository checkout the same works as `./cerdex.py ...`.

Launcher options (everything else is passed through to `tdk`):
    --ui / --cli          choose the mode without prompting
    --ui-host HOST        web UI bind address   (env CERDEX_UI_HOST, default 0.0.0.0)
    --ui-port PORT        web UI port           (env CERDEX_UI_PORT, default 8700)
    --demo                web UI demo mode, never calls tdk (env CERDEX_UI_FAKE)
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
TDK_VENV_PYTHON = "/opt/TDK_ENV/bin/python3"
# install.sh diverts the packaged `tdk` here and puts this launcher in its place.
TDK_REAL = "/usr/local/bin/tdk.real"
# Set for child processes so a re-entered launcher never prompts twice.
LAUNCHED_ENV = "CERDEX_LAUNCHED"


def real_tdk() -> str:
    """The packaged tdk CLI (never this launcher)."""
    if os.environ.get("CERDEX_TDK_REAL"):
        return os.environ["CERDEX_TDK_REAL"]
    if os.path.exists(TDK_REAL):
        return TDK_REAL
    return os.environ.get("TDK_BIN", "tdk")


def _parse(argv: list[str]) -> tuple[str | None, dict[str, str], list[str]]:
    """Split launcher options from the arguments meant for `tdk`."""
    mode: str | None = None
    env: dict[str, str] = {}
    rest: list[str] = []
    it = iter(argv)
    for arg in it:
        key, _, inline = arg.partition("=")
        if arg in ("--ui", "--cli"):
            mode = arg[2:]
        elif arg == "--demo":
            env["CERDEX_UI_FAKE"] = "1"
        elif key in ("--ui-host", "--ui-port"):
            value = inline if inline else next(it, None)
            if not value:
                sys.exit(f"cerdex: {key} needs a value")
            env["CERDEX_UI_HOST" if key == "--ui-host" else "CERDEX_UI_PORT"] = value
        elif arg in ("-h", "--help") and not rest:
            print(__doc__)
            sys.stdout.flush()
            tdk = real_tdk()
            if shutil.which(tdk):
                os.execvp(tdk, [tdk, "--help"])
            sys.exit(0)
        else:
            rest.append(arg)
    return mode, env, rest


def _ask_host_ui() -> bool:
    try:
        answer = input("❓ Do you want to host the CERDEX web UI? [y/N]: ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer.strip().lower() in {"y", "yes"}


def run_ui() -> None:
    try:
        import flask  # noqa: F401
        import openpyxl  # noqa: F401
    except ImportError:
        # Fall back to the tdk virtualenv, which ships the UI dependencies.
        if os.path.exists(TDK_VENV_PYTHON) and not TDK_VENV_PYTHON.startswith(sys.prefix + os.sep):
            os.execv(TDK_VENV_PYTHON, [TDK_VENV_PYTHON, __file__, "--ui", *sys.argv[1:]])
        sys.exit("cerdex: the web UI needs flask and openpyxl — run `pip install -r requirements.txt`")

    # The UI's background jobs call the packaged CLI directly.
    os.environ.setdefault("TDK_BIN", real_tdk())
    sys.path.insert(0, str(REPO_ROOT))
    from webui import app as webui_app, config

    shown = "localhost" if config.HOST in ("0.0.0.0", "::") else config.HOST
    print(f"🌐 Hosting CERDEX web UI on http://{shown}:{config.PORT}  (Ctrl+C to stop)")
    if config.FAKE:
        print("   Demo mode: runs are simulated, tdk is not called.")
    webui_app.main()


def run_cli(args: list[str]) -> None:
    tdk = real_tdk()
    if not shutil.which(tdk):
        sys.exit(f"cerdex: '{tdk}' not found — install tdk.deb first (see README.md)")
    # With no arguments, start the interactive test-selection menu.
    os.environ[LAUNCHED_ENV] = "1"
    os.execvp(tdk, [tdk, *(args or ["run"])])


def main(argv: list[str] | None = None) -> None:
    mode, env, rest = _parse(sys.argv[1:] if argv is None else argv)
    os.environ.update(env)

    if mode is None:
        # Only a bare `tdk` / `tdk run` in an interactive shell asks; explicit
        # tdk arguments or a non-interactive shell (CI, scripts, the UI) mean CLI.
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
        ask = rest in ([], ["run"]) and interactive and not os.environ.get(LAUNCHED_ENV)
        mode = "ui" if (ask and _ask_host_ui()) else "cli"

    if mode == "ui":
        if rest == ["run"]:
            rest = []
        if rest:
            sys.exit(f"cerdex: unexpected arguments for --ui: {' '.join(rest)}")
        run_ui()
    else:
        run_cli(rest)


if __name__ == "__main__":
    main()

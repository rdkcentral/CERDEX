#!/bin/sh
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

# Install the unified CERDEX launcher on top of an installed tdk.deb.
#
#   sudo ./install.sh              install: `tdk` asks whether to host the web UI
#   sudo ./install.sh --uninstall  restore the plain packaged `tdk`
#
# The packaged /usr/local/bin/tdk is moved aside with dpkg-divert (so tdk.deb
# upgrades keep updating it) and replaced by a wrapper that runs cerdex.py.
set -eu

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="/opt/cerdex"
TDK="/usr/local/bin/tdk"
TDK_REAL="/usr/local/bin/tdk.real"
MARKER="# CERDEX launcher wrapper"

die() { echo "❌ $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run as root: sudo $0 $*"
command -v dpkg-divert >/dev/null 2>&1 || die "dpkg-divert not found (Debian/Ubuntu required)."

is_diverted() { dpkg-divert --list "$TDK" | grep -q "$TDK_REAL"; }

uninstall() {
    if [ -f "$TDK" ] && grep -q "$MARKER" "$TDK"; then
        rm -f "$TDK"
    fi
    if is_diverted; then
        dpkg-divert --local --rename --remove "$TDK" >/dev/null
    fi
    rm -rf "$APP_DIR/webui" "$APP_DIR/cerdex.py"
    echo "✅ CERDEX launcher removed. \`tdk\` is the plain packaged CLI again."
}

install_app() {
    [ -e "$TDK" ] || is_diverted || die "$TDK not found — install tdk.deb first (see README.md)."

    # When run from the .deb (SRC_DIR is APP_DIR) the files are already in place.
    if [ "$SRC_DIR" != "$APP_DIR" ]; then
        mkdir -p "$APP_DIR/webui"
        install -m 755 "$SRC_DIR/cerdex.py" "$APP_DIR/cerdex.py"
        # Copy the web UI but keep any existing job history / runs on reinstall.
        (cd "$SRC_DIR/webui" && tar --exclude=data --exclude=runs --exclude=__pycache__ -cf - .) \
            | (cd "$APP_DIR/webui" && tar -xf -)
    fi
    chmod 755 "$APP_DIR/cerdex.py"

    if ! is_diverted; then
        dpkg-divert --local --rename --divert "$TDK_REAL" --add "$TDK" >/dev/null
    fi
    cat > "$TDK" <<EOF
#!/bin/sh
$MARKER — installed by CERDEX install.sh; the packaged CLI is $TDK_REAL.
PY=/opt/TDK_ENV/bin/python3
[ -x "\$PY" ] || PY=python3
exec "\$PY" "$APP_DIR/cerdex.py" "\$@"
EOF
    chmod 755 "$TDK"

    echo "✅ CERDEX launcher installed."
    echo "   Run \`sudo tdk\` or \`sudo tdk run\` — you'll be asked whether to host the web UI."
}

case "${1:-}" in
    "") install_app ;;
    --uninstall) uninstall ;;
    *) die "Usage: sudo $0 [--uninstall]" ;;
esac

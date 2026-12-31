#!/usr/bin/env bash
# Install or uninstall Skynet with pip. No virtual environment is created.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

DATA_HOME="${XDG_DATA_HOME:-${HOME:?}/.local/share}"
# The design exports use currentColor so the app can tint them at runtime. A
# standalone desktop icon has no colour context and would render black, so the
# installed copy uses the default theme's accent instead.
DESKTOP_ICON_COLOR="${SKYNET_DESKTOP_ICON_COLOR:-#d7d7d7}"
INSTALL_KEYRING=1
INSTALL_SPEECH=1
EDITABLE=0
UNINSTALL=0
DESKTOP_ENTRY=0
DESKTOP_ENTRY_EXPLICIT=0
if [[ "$(uname -s)" == "Linux" ]]; then
    DESKTOP_ENTRY=1
fi

USER_INSTALL=0
USER_INSTALL_SET=0
SYSTEM_INSTALL=0
BREAK_SYSTEM=0
PYTHON_OVERRIDE=""

usage() {
    cat <<EOF
Usage: ./install.sh [options]

Install or uninstall Skynet directly with pip. No virtual environment is
created.

By default, the script installs into an activated Python environment. Outside
an environment it uses "pip install --user" so no sudo is required.

Options:
  --uninstall               Uninstall Skynet and remove the Linux desktop entry
                            and icon (profile data is kept)
  --python PATH             Python interpreter to use (3.11+)
  --user                    Install into the user site (default outside an env)
  --system                  Install into the interpreter environment instead of
                            the user site (may need sudo)
  --break-system-packages   Pass through to pip for externally managed Pythons
  --editable                Install this checkout in editable mode (development)
  --no-keyring              Do not install the optional OS keyring integration
  --no-speech               Do not install optional local Whisper support
                            (faster-whisper)
  --desktop-entry           Install a Linux desktop menu entry and icon
                            (default on Linux)
  --no-desktop-entry        Do not install a desktop menu entry
  -h, --help                Show this help

Environment:
  PYTHON                    Python 3.11+ interpreter to use
  SKYNET_DESKTOP_ICON_COLOR Colour for the installed Linux icon
                            (default #d7d7d7)
  SKYNET_HOME               Profile directory for the installed Python API
                            manual (default ~/.skynet)

Externally managed Pythons:
  Debian, Ubuntu, and similar distributions mark the system Python as
  externally managed (PEP 668), and pip refuses to install into it. If that
  happens, either run this script with --break-system-packages (which still
  targets the user site by default) or install inside a virtual environment.

Uninstall:
  ./install.sh --uninstall
  Your profile data in ~/.skynet is left untouched. Use the same --python
  interpreter (and sudo, if needed) that was used to install Skynet.
EOF
}

die() {
    printf 'install.sh: %s\n' "$*" >&2
    exit 1
}

refresh_desktop_caches() {
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q "$DATA_HOME/applications" >/dev/null 2>&1 || true
    fi
}

uninstall_skynet() {
    printf 'Uninstalling Skynet\n'
    printf '  Python: %s (%s)\n\n' "$("$INTERPRETER" --version 2>&1)" "$INTERPRETER"

    UNINSTALL_ARGS=(-m pip uninstall --yes skynet-agent-console)
    if [[ "$BREAK_SYSTEM" -eq 1 ]]; then
        UNINSTALL_ARGS+=(--break-system-packages)
    fi
    if ! "$INTERPRETER" "${UNINSTALL_ARGS[@]}"; then
        printf '\ninstall.sh: pip uninstall failed.\n' >&2
        printf 'Use the same Python interpreter (and sudo, if needed) that installed Skynet.\n' >&2
        exit 1
    fi

    if [[ "$DESKTOP_ENTRY" -eq 1 ]]; then
        DESKTOP_FILE="$DATA_HOME/applications/skynet.desktop"
        ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/skynet.svg"
        REMOVED_DESKTOP=0
        if [[ -e "$DESKTOP_FILE" ]]; then
            rm -f "$DESKTOP_FILE"
            printf 'Desktop entry removed: %s\n' "$DESKTOP_FILE"
            REMOVED_DESKTOP=1
        fi
        if [[ -e "$ICON_FILE" ]]; then
            rm -f "$ICON_FILE"
            printf 'Desktop icon removed: %s\n' "$ICON_FILE"
            REMOVED_DESKTOP=1
        fi
        if [[ "$REMOVED_DESKTOP" -eq 1 ]]; then
            refresh_desktop_caches
        fi
    fi

    printf '\nSkynet uninstalled.\n'
    printf 'Profile data was left untouched.\n'
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --uninstall)
            UNINSTALL=1
            shift
            ;;
        --python)
            [[ $# -ge 2 ]] || die "--python requires a path"
            PYTHON_OVERRIDE="$2"
            shift 2
            ;;
        --python=*)
            PYTHON_OVERRIDE="${1#*=}"
            shift
            ;;
        --user)
            USER_INSTALL=1
            USER_INSTALL_SET=1
            SYSTEM_INSTALL=0
            shift
            ;;
        --system)
            SYSTEM_INSTALL=1
            USER_INSTALL=0
            USER_INSTALL_SET=1
            shift
            ;;
        --break-system-packages)
            BREAK_SYSTEM=1
            shift
            ;;
        --editable)
            EDITABLE=1
            shift
            ;;
        --no-keyring)
            INSTALL_KEYRING=0
            shift
            ;;
        --no-speech)
            INSTALL_SPEECH=0
            shift
            ;;
        --desktop-entry)
            DESKTOP_ENTRY=1
            DESKTOP_ENTRY_EXPLICIT=1
            shift
            ;;
        --no-desktop-entry)
            DESKTOP_ENTRY=0
            DESKTOP_ENTRY_EXPLICIT=1
            shift
            ;;
        *)
            die "unknown option: $1 (use --help)"
            ;;
    esac
done

if [[ "$DESKTOP_ENTRY" -eq 1 && "$(uname -s)" != "Linux" ]]; then
    if [[ "$DESKTOP_ENTRY_EXPLICIT" -eq 1 ]]; then
        printf 'Skipping desktop entry: only supported on Linux.\n' >&2
    fi
    DESKTOP_ENTRY=0
fi

if [[ -n "$PYTHON_OVERRIDE" ]]; then
    INTERPRETER="$PYTHON_OVERRIDE"
elif [[ -n "${PYTHON:-}" ]]; then
    INTERPRETER="$PYTHON"
elif command -v python3 >/dev/null 2>&1; then
    INTERPRETER="$(command -v python3)"
else
    die "Python 3.11 or newer is required but was not found."
fi

if ! "$INTERPRETER" -m pip --version >/dev/null 2>&1; then
    die "pip is not available for $INTERPRETER. Install pip first or pass --python PATH."
fi

if [[ "$UNINSTALL" -eq 1 ]]; then
    uninstall_skynet
    exit 0
fi

if ! "$INTERPRETER" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    die "Python 3.11 or newer is required (found $("$INTERPRETER" --version 2>&1))."
fi

[[ -f "$ROOT/pyproject.toml" ]] || die "pyproject.toml not found in $ROOT"

IN_ENV=0
if "$INTERPRETER" -c 'import sys; raise SystemExit(0 if sys.prefix != sys.base_prefix else 1)'; then
    IN_ENV=1
elif [[ -n "${CONDA_PREFIX:-}" ]]; then
    CONDA_PY_PREFIX="$("$INTERPRETER" -c 'import sys; print(sys.prefix)')"
    if [[ "$CONDA_PY_PREFIX" == "$CONDA_PREFIX" ]]; then
        IN_ENV=1
    fi
fi

if [[ "$USER_INSTALL_SET" -eq 0 && "$SYSTEM_INSTALL" -eq 0 ]]; then
    if [[ "$IN_ENV" -eq 1 ]]; then
        USER_INSTALL=0
    else
        USER_INSTALL=1
    fi
fi
if [[ "$SYSTEM_INSTALL" -eq 1 ]]; then
    USER_INSTALL=0
fi

if [[ "$IN_ENV" -eq 0 && "$BREAK_SYSTEM" -eq 0 ]]; then
    if "$INTERPRETER" -c '
import pathlib, sysconfig
marker = pathlib.Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
raise SystemExit(0 if marker.exists() else 1)
'; then
        die "this Python is externally managed (PEP 668), so pip will refuse to install into it. Re-run with --break-system-packages to install into the user site anyway, or use a virtual environment."
    fi
fi

EXTRAS=""
add_extra() {
    if [[ -z "$EXTRAS" ]]; then
        EXTRAS="$1"
    else
        EXTRAS="$EXTRAS,$1"
    fi
}
if [[ "$INSTALL_KEYRING" -eq 1 ]]; then
    add_extra keyring
fi
if [[ "$INSTALL_SPEECH" -eq 1 ]]; then
    add_extra speech
fi
TARGET="$ROOT"
if [[ -n "$EXTRAS" ]]; then
    TARGET="$ROOT[$EXTRAS]"
fi

PIP_BASE_ARGS=(-m pip install --upgrade)
if [[ "$USER_INSTALL" -eq 1 ]]; then
    PIP_BASE_ARGS+=(--user)
fi
if [[ "$BREAK_SYSTEM" -eq 1 ]]; then
    PIP_BASE_ARGS+=(--break-system-packages)
fi
if [[ "$EDITABLE" -eq 1 ]]; then
    PIP_BASE_ARGS+=(-e)
fi

# pip's default build isolation creates an empty environment and downloads the
# build requirements from the package index, even when a compatible setuptools
# is already installed. That makes a local install fail without a network
# connection. Build in place when the declared build requirements are already
# satisfied instead.
if "$INTERPRETER" - "$ROOT/pyproject.toml" <<'PY'
import re
import sys
import tomllib
from importlib.metadata import version

try:
    with open(sys.argv[1], "rb") as handle:
        requires = tomllib.load(handle)["build-system"]["requires"]
except Exception:
    raise SystemExit(1)

if not requires:
    raise SystemExit(1)

def version_tuple(raw):
    parts = tuple(int(part) for part in re.findall(r"\d+", raw)[:3])
    return parts + (0,) * (3 - len(parts))

for requirement in requires:
    match = re.fullmatch(
        r"setuptools(?:\[[^\]]*\])?\s*>=\s*([0-9]+(?:\.[0-9]+)*)",
        requirement.strip(),
        re.IGNORECASE,
    )
    if not match:
        raise SystemExit(1)
    try:
        installed = version("setuptools")
        import setuptools  # noqa: F401
    except Exception:
        raise SystemExit(1) from None
    if version_tuple(installed) < version_tuple(match.group(1)):
        raise SystemExit(1)

raise SystemExit(0)
PY
then
    PIP_BASE_ARGS+=(--no-build-isolation)
fi

printf 'Installing Skynet from %s\n' "$ROOT"
printf '  Python: %s (%s)\n' "$("$INTERPRETER" --version 2>&1)" "$INTERPRETER"
if [[ "$IN_ENV" -eq 1 ]]; then
    printf '  Target: active Python environment\n'
elif [[ "$USER_INSTALL" -eq 1 ]]; then
    printf '  Target: user site (no sudo)\n'
else
    printf '  Target: system environment\n'
fi
if [[ -n "$EXTRAS" ]]; then
    printf '  Extras: %s\n' "$EXTRAS"
fi
printf '\n'

report_install_failure() {
    printf '\ninstall.sh: pip install failed.\n' >&2
    if [[ "$IN_ENV" -eq 0 && "$BREAK_SYSTEM" -eq 0 ]]; then
        printf 'If pip reports an externally managed environment, re-run with --break-system-packages.\n' >&2
    fi
    if [[ "$INSTALL_SPEECH" -eq 1 ]]; then
        printf 'If local Whisper support could not be installed on this platform, retry with --no-speech.\n' >&2
    fi
    exit 1
}

if ! "$INTERPRETER" "${PIP_BASE_ARGS[@]}" "$TARGET"; then
    if [[ -z "$EXTRAS" ]]; then
        report_install_failure
    fi
    # Optional extras need the network when their packages are not already
    # installed. Keep the core installation working offline rather than failing
    # the whole install because an optional extra is unavailable.
    printf '\ninstall.sh: retrying without optional extras (%s).\n' "$EXTRAS" >&2
    if ! "$INTERPRETER" "${PIP_BASE_ARGS[@]}" "$ROOT"; then
        report_install_failure
    fi
    printf 'Warning: optional extras (%s) were skipped.\n' "$EXTRAS" >&2
    EXTRAS=""
fi

if [[ "$INSTALL_SPEECH" -eq 1 ]]; then
    if "$INTERPRETER" -c 'import faster_whisper' >/dev/null 2>&1; then
        printf 'Local Whisper support: installed\n'
    else
        printf 'Warning: faster-whisper did not import after installation. Local Whisper may be unavailable.\n' >&2
    fi
fi

if [[ "$USER_INSTALL" -eq 1 ]]; then
    SCRIPTS_DIR="$("$INTERPRETER" -c '
import sysconfig
print(sysconfig.get_path("scripts", scheme=sysconfig.get_preferred_scheme("user")))
')"
else
    SCRIPTS_DIR="$("$INTERPRETER" -c '
import sysconfig
print(sysconfig.get_path("scripts"))
')"
fi

SKYNET_BIN="$SCRIPTS_DIR/skynet"
[[ -x "$SKYNET_BIN" ]] || die "pip finished, but $SKYNET_BIN was not created."

API_SOURCE="$ROOT/docs/api.md"
[[ -f "$API_SOURCE" ]] || die "API manual not found: $API_SOURCE"
PROFILE_HOME="${SKYNET_HOME:-${HOME:?}/.skynet}"
PROFILE_HOME="${PROFILE_HOME/#\~/$HOME}"
mkdir -p "$PROFILE_HOME"
chmod 0700 "$PROFILE_HOME" 2>/dev/null || true
(umask 077; cp "$API_SOURCE" "$PROFILE_HOME/API.md")
chmod 0600 "$PROFILE_HOME/API.md"
printf 'API manual installed: %s\n' "$PROFILE_HOME/API.md"

if [[ "$DESKTOP_ENTRY" -eq 1 ]]; then
    ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"
    APP_DIR="$DATA_HOME/applications"
    ICON_SOURCE="$ROOT/design/brand/brain.svg"
    [[ -f "$ICON_SOURCE" ]] || die "brand icon not found: $ICON_SOURCE"
    [[ "$DESKTOP_ICON_COLOR" =~ ^#[0-9A-Fa-f]{3}([0-9A-Fa-f]{3}([0-9A-Fa-f]{2})?)?$ ]] \
        || die "SKYNET_DESKTOP_ICON_COLOR must be a hex color like #d7d7d7 (got: $DESKTOP_ICON_COLOR)"
    mkdir -p "$ICON_DIR" "$APP_DIR"
    sed "s|currentColor|$DESKTOP_ICON_COLOR|g" \
        "$ICON_SOURCE" > "$ICON_DIR/skynet.svg"
    chmod 0644 "$ICON_DIR/skynet.svg"
    EXEC_PATH="$(printf '%s' "$SKYNET_BIN" | sed 's/\\/\\\\/g; s/"/\\"/g')"
    cat > "$APP_DIR/skynet.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Skynet
Comment=Desktop client for local and hosted AI model endpoints
Exec="$EXEC_PATH"
Icon=skynet
Terminal=false
Categories=Development;Utility;
StartupWMClass=Skynet
EOF
    refresh_desktop_caches
    printf 'Desktop entry installed: %s\n' "$APP_DIR/skynet.desktop"
    printf 'Desktop icon installed: %s\n' "$ICON_DIR/skynet.svg"
fi

printf '\nInstalled: %s\n' "$("$SKYNET_BIN" --version)"
printf 'Executable: %s\n' "$SKYNET_BIN"

case ":${PATH:-}:" in
    *":$SCRIPTS_DIR:"*) ;;
    *)
        printf '\nNote: %s is not on your PATH. Add it to run "skynet" directly:\n' "$SCRIPTS_DIR"
        printf '  export PATH="%s:$PATH"\n' "$SCRIPTS_DIR"
        ;;
esac

printf '\nStart Skynet with: skynet\n'

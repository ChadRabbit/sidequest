#!/bin/sh
# Install Sidequest from this checkout as a command-line tool, then run the checklist.
set -eu

cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is not installed. It will be installed with the official script:"
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    printf "Continue? [y/N] "
    read -r answer || answer=""
    case "$answer" in
        y|Y|yes|YES) ;;
        *) echo "Aborted. Install uv yourself (https://docs.astral.sh/uv/) and run this again."; exit 1 ;;
    esac
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    export PATH
    if ! command -v uv >/dev/null 2>&1; then
        echo "uv was installed but is not on PATH yet. Open a new terminal and run ./install.sh again."
        exit 1
    fi
fi

echo "Installing the sidequest command from this folder with: uv tool install --force ."
uv tool install --force .

echo
echo "Checking your setup:"
# doctor exits 1 when no AI provider is ready; keep going so the hints are shown.
sidequest doctor || true

echo
echo "Next: run \`sidequest\`"

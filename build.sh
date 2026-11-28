#!/usr/bin/env bash
# Build the standalone eiga-player binary on Linux (or Termux).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if ! command -v uv >/dev/null 2>&1; then
    echo "Error: 'uv' is required but not installed." >&2
    exit 1
fi

uv sync
uv run pyinstaller --clean --noconfirm eiga-player.spec

if [[ "${1:-}" == "--install" ]]; then
    install_dir="$HOME/.local/bin"
    mkdir -p "$install_dir"
    install -m 755 dist/eiga-player "$install_dir/eiga-player"
    echo "Installed to $install_dir/eiga-player"
    if [[ ":$PATH:" != *":$install_dir:"* ]]; then
        echo "Add '$install_dir' to your PATH."
    fi
else
    echo "Binary: dist/eiga-player"
fi

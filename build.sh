#!/usr/bin/env bash
# Build the standalone eiga-player binary on Linux (or Termux).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if ! command -v uv >/dev/null 2>&1; then
    echo "Error: 'uv' is required but not installed." >&2
    exit 1
fi

version=""
install=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --install)
            install=true
            ;;
        --version)
            shift
            if [[ $# -eq 0 || -z "$1" ]]; then
                echo "Error: --version needs a semantic version." >&2
                exit 2
            fi
            version="$1"
            ;;
        -h|--help)
            echo "usage: build.sh [--version X.Y.Z] [--install]"
            exit 0
            ;;
        *)
            echo "Error: unknown argument: $1" >&2
            exit 2
            ;;
    esac
    shift
done

if [[ -n "$version" ]]; then
    uv run --no-sync python scripts/set_version.py "$version"
fi

# Use the same locked dependencies and checks as release CI.
uv sync --locked
uv run python -m unittest discover -s tests -q
uv run python -m compileall -q src
uv run python -m ruff check src tests scripts
uv run python scripts/check_bundle_modules.py
uv run python scripts/check_docs.py
uv run python scripts/check_vendored_sync.py
uv run pyinstaller --clean --noconfirm eiga-player.spec

if [[ -n "$version" ]]; then
    actual=$(dist/eiga-player --version)
    if [[ "$actual" != "eiga-player $version" ]]; then
        echo "Error: binary reports '$actual'; expected 'eiga-player $version'." >&2
        exit 1
    fi
fi

if [[ "$install" == true ]]; then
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

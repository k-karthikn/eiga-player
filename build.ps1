# Build the standalone eiga-player binary on Windows.
param([switch]$Install, [string]$Version)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required but not installed."
}

# Native commands do not honour $ErrorActionPreference on all PowerShell
# versions, so check their exit codes explicitly.
function Assert-NativeSuccess([string] $Step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE."
    }
}

if ($Version) {
    uv run --no-sync python scripts/set_version.py $Version
    Assert-NativeSuccess "set_version.py"
}

# Use the same locked dependencies and checks as release CI.
uv sync --locked
Assert-NativeSuccess "uv sync --locked"

uv run python -m unittest discover -s tests -q
Assert-NativeSuccess "tests"

uv run python -m compileall -q src
Assert-NativeSuccess "compileall"

uv run python -m ruff check src tests scripts
Assert-NativeSuccess "ruff"

uv run python scripts/check_bundle_modules.py
Assert-NativeSuccess "bundle module check"

uv run python scripts/check_docs.py
Assert-NativeSuccess "docs check"

uv run python scripts/check_vendored_sync.py
Assert-NativeSuccess "vendored sync check"

uv run pyinstaller --clean --noconfirm eiga-player.spec
Assert-NativeSuccess "PyInstaller"

if ($Version) {
    $actual = (& "dist\eiga-player.exe" --version | Out-String).Trim()
    Assert-NativeSuccess "binary --version"
    if ($actual -ne "eiga-player $Version") {
        throw "Binary reports '$actual'; expected 'eiga-player $Version'."
    }
}

if ($Install) {
    $installDir = Join-Path $env:LOCALAPPDATA "Programs\eiga-player"
    New-Item -ItemType Directory -Force -Path $installDir | Out-Null
    Copy-Item "dist\eiga-player.exe" (Join-Path $installDir "eiga-player.exe") -Force
    Write-Host "Installed to $installDir"
} else {
    Write-Host "Binary: dist\eiga-player.exe"
}

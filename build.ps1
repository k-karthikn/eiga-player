# Build the standalone eiga-player binary on Windows.
param([switch]$Install)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required but not installed."
}

uv sync
uv run pyinstaller --clean --noconfirm eiga-player.spec

if ($Install) {
    $installDir = Join-Path $env:LOCALAPPDATA "Programs\eiga-player"
    New-Item -ItemType Directory -Force -Path $installDir | Out-Null
    Copy-Item "dist\eiga-player.exe" (Join-Path $installDir "eiga-player.exe") -Force
    Write-Host "Installed to $installDir"
} else {
    Write-Host "Binary: dist\eiga-player.exe"
}

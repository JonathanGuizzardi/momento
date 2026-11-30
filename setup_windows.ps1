# One-time setup on Windows: creates the Python environment and installs everything.
# Run from the repo folder:  powershell -ExecutionPolicy Bypass -File setup_windows.ps1
#
# The environment lives OUTSIDE the repo (in C:\Users\<you>\.momento-venv) so OneDrive
# doesn't try to sync thousands of Python files. Change it with the MOMENTO_VENV variable.
# It uses Anaconda's Python because faster-whisper crashes with the python.org builds
# on this laptop (see README).

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$venv = if ($env:MOMENTO_VENV) { $env:MOMENTO_VENV } else { Join-Path $env:USERPROFILE ".momento-venv" }
$conda = Join-Path $env:USERPROFILE "anaconda3\python.exe"

if (-not (Test-Path $conda)) { throw "Anaconda's Python not found at $conda" }
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host "Creating Python environment in $venv ..."
    & $conda -m venv $venv
}
Write-Host "Installing packages (takes a few minutes the first time) ..."
& "$venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "$repo\backend\requirements.txt" -r "$repo\client\requirements.txt"

$ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
if (Test-Path $ollama) {
    Write-Host "Making sure the classifier model is downloaded ..."
    & $ollama pull qwen3:4b
} else {
    Write-Host "Ollama isn't installed. Install it with:  winget install --id Ollama.Ollama -e" -ForegroundColor Yellow
}

if (-not (Test-Path "$repo\.env")) {
    Copy-Item "$repo\.env.example" "$repo\.env"
    Write-Host "Created .env from .env.example. Fill in MOMENTO_API_KEY and the Notion values." -ForegroundColor Yellow
}
Write-Host "Setup done. Start Momento with start_momento.ps1" -ForegroundColor Green

# Starts Momento: the backend, then the push-to-talk client, each in its own
# minimized window ("Momento backend" and "Momento client"). Close those windows to stop it.
# Run:  powershell -ExecutionPolicy Bypass -File start_momento.ps1
# (The "Start Momento" shortcut and the auto-start at login both run this.)

$repo = $PSScriptRoot
$venv = if ($env:MOMENTO_VENV) { $env:MOMENTO_VENV } else { Join-Path $env:USERPROFILE ".momento-venv" }
$python = "$venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "Python environment not found. Run setup_windows.ps1 first." -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}

# Backend port comes from BACKEND_URL in .env (default 8000)
$port = 8000
$line = Select-String -Path "$repo\.env" -Pattern '^BACKEND_URL=.*:(\d+)' -ErrorAction SilentlyContinue
if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }

# Ollama normally starts with Windows; start it if it isn't running
$ollamaApp = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:11434/api/version -TimeoutSec 3 | Out-Null }
catch { if (Test-Path $ollamaApp) { Start-Process $ollamaApp } }

# Backend
$backendCmd = "`$host.UI.RawUI.WindowTitle = 'Momento backend'; `$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'; & '$python' -m uvicorn app:app --port $port"
Start-Process powershell -WorkingDirectory "$repo\backend" -WindowStyle Minimized -ArgumentList "-NoExit", "-Command", $backendCmd

# Wait until the backend answers (loading the speech model takes a few seconds)
for ($i = 0; $i -lt 90; $i++) {
    try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$port/health" -TimeoutSec 2 | Out-Null; break }
    catch { Start-Sleep 2 }
}

# Client
$clientCmd = "`$host.UI.RawUI.WindowTitle = 'Momento client'; & '$python' ptt_client.py"
Start-Process powershell -WorkingDirectory "$repo\client" -WindowStyle Minimized -ArgumentList "-NoExit", "-Command", $clientCmd

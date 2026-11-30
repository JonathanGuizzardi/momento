# Creates two shortcuts that run start_momento.ps1:
#   - "Start Momento" on the Desktop
#   - "Momento" in the Startup folder, so Momento starts by itself when you log in
# Run:          powershell -ExecutionPolicy Bypass -File install_shortcuts.ps1
# Remove both:  powershell -ExecutionPolicy Bypass -File install_shortcuts.ps1 -Remove

param([switch]$Remove)

$repo = $PSScriptRoot
$desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "Start Momento.lnk"
$startupLink = Join-Path ([Environment]::GetFolderPath("Startup")) "Momento.lnk"

if ($Remove) {
    Remove-Item $desktopLink, $startupLink -ErrorAction SilentlyContinue
    Write-Host "Shortcuts removed. Momento won't start at login anymore." -ForegroundColor Green
    exit 0
}

$shell = New-Object -ComObject WScript.Shell
foreach ($path in @($desktopLink, $startupLink)) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = "powershell.exe"
    $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$repo\start_momento.ps1`""
    $link.WorkingDirectory = $repo
    $link.Description = "Start the Momento backend and push-to-talk client"
    $link.Save()
    Write-Host "Created $path"
}
Write-Host "Done. Momento will start by itself next time you log in." -ForegroundColor Green

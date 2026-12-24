$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$pyi = Join-Path $root ".venv\Scripts\pyinstaller.exe"
$icon = Join-Path $root "assets\azotimizer.ico"
$desktop = [Environment]::GetFolderPath("Desktop")

& $venvPy (Join-Path $root "make_icon.py")

& $pyi `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --uac-admin `
  --name "AZOTIMIZER" `
  --icon "$icon" `
  --add-data "$root\ui;ui" `
  --add-data "$root\config.json;." `
  --distpath "$desktop" `
  --workpath "$root\build" `
  --specpath "$root" `
  "$root\app.py"

Write-Host "Build concluido em: $desktop\AZOTIMIZER.exe"

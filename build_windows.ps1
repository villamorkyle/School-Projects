$ErrorActionPreference = "Stop"

python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name CEAComLabInventory `
    --icon "cea_icon.ico" `
    --add-data "templates;templates" `
    --add-data "static;static" `
    --add-data "cea_icon.ico;." `
    --collect-all openpyxl `
    --collect-all webview `
    --collect-all pythonnet `
    --collect-all clr_loader `
    "desktop_launcher.py"

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Built dist\CEAComLabInventory.exe"

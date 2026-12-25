# Build demo\CryptojackDemo.exe. PyInstaller lives in demo\.venv and nowhere else.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\pyinstaller.exe)) {
    python -m venv .venv
    .venv\Scripts\python -m pip install --quiet pyinstaller==6.22.3
}
.venv\Scripts\pyinstaller --onefile --windowed --name CryptojackDemo --distpath . --workpath build --specpath build --noconfirm `
    --log-level WARN --add-data "$PSScriptRoot\index.html;." --add-data "$PSScriptRoot\recorded-run.jsonl;." app.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
Get-Item CryptojackDemo.exe | Select-Object Name, Length

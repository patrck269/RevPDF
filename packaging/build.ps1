# Build dist\RevPDF\RevPDF.exe (PyInstaller onedir) and dist\RevPDFSetup.exe (Inno Setup).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Missing $Py. Create the venv: py -3.14 -m venv .venv; .venv\Scripts\python -m pip install -e "".[dev]""" }

Write-Host "Fetching bundled third-party files..."
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "fetch_vendor.ps1")
if ($LASTEXITCODE -ne 0) { throw "fetch_vendor.ps1 failed" }

Write-Host "Rendering the application icon..."
& $Py (Join-Path $PSScriptRoot "make_icon.py")
if ($LASTEXITCODE -ne 0) { throw "make_icon.py failed" }

Write-Host "Building RevPDF with PyInstaller..."
& $Py -m PyInstaller --noconfirm --clean --distpath (Join-Path $Root "dist") --workpath (Join-Path $Root "build\pyinstaller") (Join-Path $PSScriptRoot "RevPDF.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
if (-not (Test-Path "$Root\dist\RevPDF\RevPDF.exe")) { throw "PyInstaller did not produce dist\RevPDF\RevPDF.exe" }

function Find-Iscc {
    @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
$iscc = Find-Iscc
if (-not $iscc) {
    Write-Host "Inno Setup not found; installing it with winget..."
    winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
    $iscc = Find-Iscc
}
if (-not $iscc) { throw "Inno Setup ISCC.exe not found after installation" }

Write-Host "Building installer with $iscc"
& $iscc (Join-Path $PSScriptRoot "revpdf.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }
if (-not (Test-Path "$Root\dist\RevPDFSetup.exe")) { throw "Installer dist\RevPDFSetup.exe was not produced" }
Write-Host "OK: dist\RevPDF\RevPDF.exe and dist\RevPDFSetup.exe"

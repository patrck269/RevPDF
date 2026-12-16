# Download bundled third-party runtime files (idempotent).
#   revpdf/resources/vendor/tessdata/eng.traineddata
#   revpdf/resources/vendor/gs/gswin64c.exe + gsdll64.dll
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = Split-Path -Parent $PSScriptRoot
$Vendor = Join-Path $Root "revpdf\resources\vendor"
$Work = Join-Path $Root "packaging\vendor"
New-Item -ItemType Directory -Force -Path "$Vendor\tessdata", "$Vendor\gs", $Work | Out-Null

function Get-File($url, $dest) {
    if (-not (Test-Path $dest)) {
        Write-Host "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile "$dest.part" -UseBasicParsing
        Move-Item "$dest.part" $dest -Force
    }
}

# Tesseract language data (engine is built into PyMuPDF).
Get-File "https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata" "$Vendor\tessdata\eng.traineddata"

# Ghostscript (for PDF/A conversion), extracted from the official installer without installing.
$gsExe = "$Vendor\gs\gswin64c.exe"
$gsDll = "$Vendor\gs\gsdll64.dll"
if (-not ((Test-Path $gsExe) -and (Test-Path $gsDll))) {
    $installer = Get-ChildItem $Work -Filter "gs*w64.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $installer) {
        $rel = Invoke-RestMethod "https://api.github.com/repos/ArtifexSoftware/ghostpdl-downloads/releases/latest" -UseBasicParsing
        $asset = $rel.assets | Where-Object { $_.name -match '^gs\d+w64\.exe$' } | Select-Object -First 1
        if (-not $asset) { throw "No Ghostscript w64 installer in the latest release" }
        Get-File $asset.browser_download_url (Join-Path $Work $asset.name)
        $installer = Get-Item (Join-Path $Work $asset.name)
    }
    $sevenZ = Join-Path $Work "7z\7z.exe"
    if (-not (Test-Path $sevenZ)) {
        Get-File "https://www.7-zip.org/a/7zr.exe" "$Work\7zr.exe"
        $page = (Invoke-WebRequest "https://www.7-zip.org/download.html" -UseBasicParsing).Content
        $m = [regex]::Match($page, 'a/(7z\d+-x64\.exe)')
        if (-not $m.Success) { throw "Could not find the 7-Zip x64 package on 7-zip.org" }
        Get-File ("https://www.7-zip.org/a/" + $m.Groups[1].Value) (Join-Path $Work $m.Groups[1].Value)
        & "$Work\7zr.exe" x (Join-Path $Work $m.Groups[1].Value) "-o$Work\7z" -y | Out-Null
        if (-not (Test-Path $sevenZ)) { throw "7-Zip extraction failed" }
    }
    $gsx = Join-Path $Work "gs-x"
    & $sevenZ x $installer.FullName "-o$gsx" -y | Out-Null
    $bin = Get-ChildItem $gsx -Recurse -Filter "gswin64c.exe" | Select-Object -First 1
    if (-not $bin) { throw "gswin64c.exe not found in the extracted Ghostscript installer" }
    Copy-Item $bin.FullName $gsExe -Force
    Copy-Item (Join-Path $bin.DirectoryName "gsdll64.dll") $gsDll -Force
}

# Sanity check: Ghostscript starts from a clean directory with a minimal PATH.
$oldPath = $env:PATH
Push-Location $env:TEMP
try {
    $env:PATH = "C:\Windows\System32"
    & $gsExe -q -dNODISPLAY -c quit
    if ($LASTEXITCODE -ne 0) { throw "Bundled Ghostscript failed to start (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
    $env:PATH = $oldPath
}
Write-Host "Vendor files ready in $Vendor"

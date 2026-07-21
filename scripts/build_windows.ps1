$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BuildEnv = if ($env:LIGHTPDF_BUILD_ENV) { $env:LIGHTPDF_BUILD_ENV } else { Join-Path $ProjectDir ".build-venv" }

Set-Location $ProjectDir

if (-not (Test-Path (Join-Path $BuildEnv "Scripts\python.exe"))) {
    py -3.12 -m venv $BuildEnv
}

$Python = Join-Path $BuildEnv "Scripts\python.exe"
& $Python -m pip install --disable-pip-version-check --upgrade pip
& $Python -m pip install --disable-pip-version-check -r requirements-desktop.txt
& $Python packaging\generate_icons.py
& $Python -m PyInstaller --noconfirm --clean packaging\lightpdf_windows.spec

$Exe = Join-Path $ProjectDir "dist\LightPDF.exe"
$Hash = (Get-FileHash $Exe -Algorithm SHA256).Hash

Write-Host ""
Write-Host "构建完成：$Exe"
Write-Host "SHA256：$Hash"

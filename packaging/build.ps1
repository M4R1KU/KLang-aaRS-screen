<#
Builds the installed app: the frontend, the frozen app (PyInstaller) and, when Inno Setup is installed, the Windows installer.

    packaging\build.ps1 [-SkipFrontend] [-SkipInstaller] [-Clean]

Result:   build\dist\klang-aars-screen\KLang aaRS Screen.exe   the app as a folder (runs from anywhere; klang-aars-screen.exe beside it is the console program)
          build\installer\KLang-aaRS-Screen-setup-<version>.exe   the installer (needs Inno Setup 6: winget install JRSoftware.InnoSetup)
See packaging\README.md.
#>
param([switch]$SkipFrontend, [switch]$SkipInstaller, [switch]$Clean)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }

if ($Clean) {
    Step "Removing build\"
    if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
}

if (-not $SkipFrontend) {
    Step "Building the frontend"
    Push-Location frontend
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }
    } finally { Pop-Location }
}
if (-not (Test-Path "frontend\dist\index.html")) { throw "frontend\dist is missing: build the frontend (do not use -SkipFrontend)" }

Step "Freezing the app (PyInstaller)"
uv run pyinstaller packaging\klang_aars_screen.spec --noconfirm --distpath build\dist --workpath build\pyinstaller
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Step "Smoke test"
$exe = "build\dist\klang-aars-screen\klang-aars-screen.exe"
& $exe --version
if ($LASTEXITCODE -ne 0) { throw "the frozen app does not start" }

$version = (uv run python -c "from core.version import __version__; print(__version__)").Trim()
if (-not $SkipInstaller) {
    Step "Building the installer (Inno Setup)"
    $iscc = $env:ISCC
    if (-not $iscc) { $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
    if (-not $iscc) {
        $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    }
    if ($iscc) {
        & $iscc "/DAppVersion=$version" packaging\installer.iss
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
        Write-Host "`nInstaller: build\installer\KLang-aaRS-Screen-setup-$version.exe" -ForegroundColor Green
    } else {
        Write-Warning "Inno Setup 6 was not found, so no installer was made. Install it (winget install JRSoftware.InnoSetup) or set `$env:ISCC to ISCC.exe and run this again with -SkipFrontend."
    }
}
Write-Host "`nThe app as a folder: build\dist\klang-aars-screen\KLang aaRS Screen.exe" -ForegroundColor Green

# Сборка дистрибутива Veneer: PyInstaller → zip → установщик Inno Setup.
# Запуск: powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
#
# Роль: скрипт ничего не публикует и не отправляет в сеть — только собирает локально.
# Нужны: .venv с PyInstaller (requirements.txt) и Inno Setup 6 (ISCC.exe).
# Версия берётся из src\assets\strings.py (APP_VERSION) — единственного источника правды.

param(
    [switch]$SkipPyInstaller,
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Не найден .venv: $python (создайте окружение и установите requirements.txt)"
}

$version = (& $python -c "import sys; sys.path.insert(0, 'src'); from assets import strings; print(strings.APP_VERSION)").Trim()
if (-not $version) { throw "Не удалось прочитать APP_VERSION из src\assets\strings.py" }
Write-Host "Veneer $version" -ForegroundColor Cyan

$iscc = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    throw "Inno Setup 6 не найден. Установите: winget install -e --id JRSoftware.InnoSetup"
}
Write-Host "ISCC: $iscc"

$distDir = Join-Path $root "dist"
$appDir = Join-Path $distDir "Veneer"
$setup = Join-Path $distDir "Veneer-$version-win-x64-setup.exe"
$zip = Join-Path $distDir "Veneer-v$version-win-x64.zip"

if (-not $SkipPyInstaller) {
    Write-Host "PyInstaller..." -ForegroundColor Cyan
    & $python -m PyInstaller --noconfirm --clean (Join-Path $root "veneer.spec")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с кодом $LASTEXITCODE" }
}

if (-not (Test-Path (Join-Path $appDir "Veneer.exe"))) {
    throw "Нет dist\Veneer\Veneer.exe — сначала соберите дистрибутив"
}

if (-not $SkipZip) {
    Write-Host "ZIP..." -ForegroundColor Cyan
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path $appDir -DestinationPath $zip -CompressionLevel Optimal
    $zipHash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
    Write-Host "ZIP: $zip"
    Write-Host "  SHA-256: $zipHash"
}

Write-Host "Inno Setup..." -ForegroundColor Cyan
& $iscc "/DAppVersion=$version" (Join-Path $root "installer\veneer.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC завершился с кодом $LASTEXITCODE" }

if (-not (Test-Path $setup)) { throw "Установщик не найден: $setup" }
$setupHash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
Write-Host ""
Write-Host "Готово:" -ForegroundColor Green
Write-Host "  $setup"
Write-Host "  SHA-256: $setupHash"
Write-Host ""
Write-Host "Для GitHub Release приложите установщик и (опционально) архив; SHA-256 указан выше."

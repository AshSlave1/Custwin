# Подготовка локального git-репозитория CustMgr (PowerShell).
# ВАЖНО: скрипт НЕ имеет доступа в сеть и НИЧЕГО никуда не отправляет —
# только git init/add/commit локально и печать готовых команд для вас.
#
# Запуск:  powershell -ExecutionPolicy Bypass -File scripts\prepare_repo.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "=== CustMgr: подготовка репозитория ===" -ForegroundColor Cyan

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "git не найден в PATH. Установите: winget install --id Git.Git" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path .git)) {
    git init -b main
} else {
    Write-Host "git-репозиторий уже инициализирован — пропускаю git init"
}

# Коммитим всё, КРОМЕ локальных данных (они в .gitignore: config.json с токенами и т.д.)
git add -A
git commit -m "CustMgr: первоначальный коммит (Rust-ядро + Python-оболочка)"

Write-Host ""
Write-Host "Готово. Теперь создайте ПУСТОЙ репозиторий на github.com (без README), затем:" -ForegroundColor Green
Write-Host ""
Write-Host "    git remote add origin https://github.com/<ваш-логин>/custmgr.git"
Write-Host "    git push -u origin main"
Write-Host ""
Write-Host "(замените <ваш-логин> на ваш логин GitHub; скрипт сам ничего не отправлял)"

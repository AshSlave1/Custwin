#!/usr/bin/env bash
# Подготовка локального git-репозитория Veneer (bash/WSL).
# ВАЖНО: скрипт НЕ имеет доступа в сеть и НИЧЕГО никуда не отправляет —
# только git init/add/commit локально и печать готовых команд для вас.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== Veneer: подготовка репозитория ==="
command -v git >/dev/null || { echo "git не найден. Установите: winget install --id Git.Git"; exit 1; }

[ -d .git ] || git init -b main
git add -A
git commit -m "Veneer: первоначальный коммит (Rust-ядро + Python-оболочка)" || true

echo
echo "Готово. Теперь создайте ПУСТОЙ репозиторий на github.com (без README), затем:"
echo
echo "    git remote add origin https://github.com/<ваш-логин>/veneer.git"
echo "    git push -u origin main"
echo
echo "(замените <ваш-логин> на ваш логин GitHub; скрипт сам ничего не отправлял)"

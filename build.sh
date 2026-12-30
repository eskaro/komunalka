#!/usr/bin/env bash
# Собирает Flatpak, ставит его себе и делает готовый файл komunalka.flatpak
set -e
cd "$(dirname "$0")"

APP=ua.local.Komunalka

flatpak-builder --user --force-clean --install --repo=repo build-dir "$APP.yml"

flatpak build-bundle \
  --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
  repo komunalka.flatpak "$APP"

echo
echo "Готово: $(pwd)/komunalka.flatpak"
echo "Запуск:  flatpak run $APP"

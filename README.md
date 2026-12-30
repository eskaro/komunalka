# Коммуналка

Учёт показаний счётчиков и коммунальных платежей (GTK4 + libadwaita, Python, Flatpak).

## Установка (Flatpak)
```bash
flatpak remote-add --if-not-exists --user flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub org.gnome.Platform//49
# файл из Release переименуйте в komunalka.flatpak (или укажите полное имя)
flatpak install --user ./ua.local.Komunalka-v0.1.0-x86_64.flatpak
flatpak run ua.local.Komunalka
```
Данные хранятся в `~/.local/share/ua.local.Komunalka/komunalka.db` (в Flatpak: `~/.var/app/ua.local.Komunalka/data/`).

## Сборка
```bash
./build.sh                        # локально
flatpak-builder --disable-rofiles-fuse --force-clean --repo=repo build-dir ua.local.Komunalka.yml
flatpak build-bundle repo komunalka.flatpak ua.local.Komunalka master
```
Автосборка: тег `v*` → GitHub Actions собирает `.flatpak` и прикрепляет к Release.

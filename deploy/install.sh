#!/bin/sh
# Установка на Debian 12 без pip: модуль упаковывается в один файл zipapp.
#
#   sudo ./deploy/install.sh
#
# Переменные: PREFIX (/usr/local), ETC (/etc/confbackup),
# SYSTEMD_DIR (/etc/systemd/system; пустое значение — не ставить юниты).
set -eu

PREFIX=${PREFIX:-/usr/local}
ETC=${ETC:-/etc/confbackup}
SYSTEMD_DIR=${SYSTEMD_DIR-/etc/systemd/system}
SRC=$(cd "$(dirname "$0")/.." && pwd)
BUILD=$(mktemp -d)
trap 'rm -rf "$BUILD"' EXIT

cp -r "$SRC/src/confbackup" "$BUILD/"
find "$BUILD" -name __pycache__ -prune -exec rm -rf {} +
printf 'from confbackup.cli import main\n\nraise SystemExit(main())\n' > "$BUILD/__main__.py"

mkdir -p "$PREFIX/bin" "$ETC"
python3 -m zipapp "$BUILD" -p '/usr/bin/env python3' -o "$PREFIX/bin/confbackup"
chmod 755 "$PREFIX/bin/confbackup"

if [ ! -f "$ETC/config.json" ]; then
    install -m 600 "$SRC/configs/config.example.json" "$ETC/config.json"
    echo "Создан $ETC/config.json — проверьте пути источников и каталога копий."
fi

if [ -n "$SYSTEMD_DIR" ]; then
    install -m 644 "$SRC"/deploy/systemd/confbackup*.service \
        "$SRC"/deploy/systemd/confbackup*.timer "$SYSTEMD_DIR/"
    echo "Юниты установлены. Включите расписание:"
    echo "  systemctl daemon-reload"
    echo "  systemctl enable --now confbackup.timer confbackup-verify.timer"
fi

echo "Установлено: $("$PREFIX/bin/confbackup" --version) в $PREFIX/bin/confbackup"

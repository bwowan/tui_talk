#!/bin/bash
#
# build_lib.sh — собирает lib/libtinyasr.so, библиотеку распознавания для программ этого каталога.
#
# Зачем это нужно
#   TinyASR написан на Rust и собирается в статическую библиотеку libtinyasr.a. Её можно
#   встроить в программу на C, но Python умеет загружать (через ctypes) только динамические
#   библиотеки .so. Скрипт собирает .a из исходников и перепаковывает её в .so.
#
# Когда запускать
#   - если каталога lib или файла в нём нет;
#   - после обновления TinyASR (git pull в ../tinyasr).
#   В остальное время не нужен. Каталог lib удалять нельзя: без него программы не запустятся.
#
# Запуск:     ./build_lib.sh [каталог TinyASR]
# Требуется:  cargo (Rust) и gcc
# Где искать исходники TinyASR, если каталог не указан: TINYASR_DIR из окружения или config.env, иначе ../tinyasr
#
set -euo pipefail

here=$(dirname "$(readlink -f "$0")")
src=${1:-$(PYTHONPATH=$here python3 -m sub.config TINYASR_DIR)}
out=$here/lib/libtinyasr.so

# 1. Статическая библиотека. Возможность c-api включает функции из include/tinyasr.h и tinylid.h.
(cd "$src" && cargo build --release --features c-api)

# 2. Перепаковка в .so. --whole-archive берёт из .a всё: иначе компоновщик выбросил бы весь
#    код, раз на него никто не ссылается. --gc-sections затем убирает действительно лишнее.
mkdir -p "$here/lib"
gcc -shared -o "$out.new" \
    -Wl,--whole-archive "$src/target/release/libtinyasr.a" -Wl,--no-whole-archive \
    -Wl,--gc-sections -lpthread -ldl -lm
strip --strip-unneeded "$out.new"

# 3. Подмена одним действием: уже запущенные программы продолжат работать со старым файлом.
mv "$out.new" "$out"
echo "Готово: $out"

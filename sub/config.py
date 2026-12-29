"""
config.py — настройки, которые зависят от машины: адрес LLM, пути к STT и TTS, язык интерфейса.

Откуда берётся значение, по убыванию важности
    1. ключ командной строки (--url, --stt-dir, --piper-dir, --supertonic-dir, --ui)
    2. переменная окружения
    3. файл config.env в каталоге программ, строки ИМЯ=значение
    4. значение по умолчанию из DEFAULTS

Относительный путь отсчитывается: в config.env и DEFAULTS — от каталога программ, в ключе и переменной —
от текущего каталога. Символ ~ и переменные вроде $HOME раскрываются.

Посмотреть, что получилось (из каталога программ):
    python3 -m sub.config               все настройки и откуда они взяты
    python3 -m sub.config TINYASR_DIR   одно значение; так его узнаёт build_lib.sh

Используют: i18n.py, tinyasr_lib.py, speech.py, llm.py, capture.py, build_lib.sh.
"""
import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # каталог программ: в нём config.env и lib/
FILE = HERE / "config.env"

DEFAULTS = {
    "LLM_URL": "http://localhost:8098",
    "TINYASR_DIR": "../tinyasr",
    "PIPER_DIR": "../TTS/Piper",
    "SUPERTONIC_DIR": "../TTS/Supertonic3",
    "TINYASR_UI": "ru",
}


def _load():
    """Содержимое config.env. На опечатку в нём указываем сразу, иначе настройка молча не действовала бы."""
    res = {}
    if not FILE.exists():
        return res
    for n, line in enumerate(FILE.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, eq, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not eq or name not in DEFAULTS:
            sys.exit(f"{FILE}:{n}: ? {line}\n{' '.join(DEFAULTS)}")
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value:
            res[name] = value
    return res


_file, _args = _load(), {}  # из config.env и из командной строки


def _find(name):
    """(значение, откуда, каталог для относительного пути)."""
    if name in _args:
        return _args[name], "командная строка", Path.cwd()
    if os.environ.get(name):
        return os.environ[name], "окружение", Path.cwd()
    if name in _file:
        return _file[name], FILE.name, HERE
    return DEFAULTS[name], "по умолчанию", HERE


def get(name):
    """Значение настройки, строка."""
    return _find(name)[0]


def path(name):
    """Настройка-каталог как абсолютный Path."""
    value, _, base = _find(name)
    return Path(os.path.normpath(base / os.path.expanduser(os.path.expandvars(value))))


def add_dir_arg(ap, flag, name, help):
    """Ключ командной строки, который заменяет настройку-каталог name."""

    class Set(argparse.Action):
        def __call__(self, parser, namespace, value, option=None):
            _args[name] = value

    ap.add_argument(flag, action=Set, metavar="DIR", default=argparse.SUPPRESS,
                    help=f"{help} ({name}: {str(path(name)).replace('%', '%%')})")


def _show(name):
    return str(path(name)) if name.endswith("_DIR") else get(name)


if __name__ == "__main__":
    if sys.argv[1:]:
        print(_show(sys.argv[1]))
    else:
        for key in DEFAULTS:
            missing = "" if not key.endswith("_DIR") or path(key).is_dir() else "   НЕТ ТАКОГО КАТАЛОГА"
            print(f"{key:15} {_show(key)}   [{_find(key)[1]}]{missing}")

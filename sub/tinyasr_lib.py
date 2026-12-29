"""
tinyasr_lib.py — доступ к TinyASR из Python. Общий модуль, сам не запускается.

TinyASR — библиотека распознавания речи (https://github.com/dkaraush/tinyasr): работает локально,
на процессоре. Здесь её функции на C вызываются через ctypes; подробно они описаны в
../tinyasr/include/tinyasr.h и tinylid.h.

Что здесь есть
    Model                   загруженная модель
    Session                 живое распознавание звука, который поступает порциями
    transcribe()            распознавание готовой записи: точнее, потому что виден весь контекст
    detect_language()       на каком языке говорят
    model_for()             какая модель нужна для языка
    join_words()            склейка слов в текст

Звук везде одинаковый: float32 (little-endian), 16 кГц, моно, в виде bytes.
Одно распознавание — один язык: сама модель язык не определяет.

Откуда берутся файлы
    lib/libtinyasr.so               библиотека, её собирает build_lib.sh
    ../tinyasr/models/*.gz          модели из репозитория TinyASR, сжатые
    ../tinyasr/examples/models/     они же распакованные; появляются при первом обращении

Где лежит TinyASR: настройка TINYASR_DIR, по умолчанию ../tinyasr, см. config.py.
"""
import ctypes as C
import gzip
import json
import os
import shutil
import tempfile
import time

from . import config
from .config import HERE
from .i18n import tr

RATE = 16000  # частота звука, другой TinyASR не принимает

# Свои коды языков -> коды TinyASR
ALIASES = {"mo": "ro"}  # молдавский распознаётся румынской моделью

# Часы для TinyASR: по ним он решает, как часто успевает уточнять фразу.
# Ссылку на _clock держим всё время работы, иначе Python удалит функцию, а библиотека её вызовет.
_CLOCK = C.CFUNCTYPE(C.c_double)
_clock = _CLOCK(time.monotonic)
_lib = None  # загруженная библиотека, одна на программу


class TinyasrError(Exception):
    """Ошибка с понятным пользователю текстом."""


def base_lang(lang):
    """Код языка без варианта и псевдонимов: "uz-Cyrl" -> "uz", "mo" -> "ro"."""
    base = lang.split("-")[0].lower()
    return ALIASES.get(base, base)


def _asr_code(lang):
    """Код, который понимает TinyASR. В отличие от base_lang сохраняет вариант: "uz-Cyrl"."""
    return ALIASES.get(lang.lower(), lang)


def _load_lib():
    """Загружает libtinyasr.so и описывает типы функций: без этого ctypes обрезал бы указатели."""
    global _lib
    if _lib is None:
        so = HERE / "lib" / "libtinyasr.so"
        if not so.exists():
            raise TinyasrError(tr("Нет {path}: сначала запустите ./build_lib.sh", path=so))
        lib = C.CDLL(str(so))
        P, S, N = C.c_void_p, C.c_char_p, C.c_size_t
        for name, res, args in (
            ("tinyasr_load_file", P, [S, S, S, N]),
            ("tinyasr_free", None, [P]),
            ("tinyasr_set_threads", None, [P, C.c_uint32]),
            ("tinyasr_lang_count", C.c_uint32, [P]),
            ("tinyasr_lang", S, [P, C.c_uint32]),
            ("tinyasr_session_new", P, [P, S, _CLOCK, C.c_uint32, C.c_int, S, N]),
            ("tinyasr_session_push", S, [P, S, N]),
            ("tinyasr_session_finish", S, [P]),
            ("tinyasr_session_free", None, [P]),
            ("tinyasr_set_para_file", C.c_int, [P, S, S, N]),
            ("tinyasr_file_new", P, [P, S, C.c_uint32, S, N]),
            ("tinyasr_file_push", None, [P, S, N]),
            ("tinyasr_file_finish", None, [P]),
            ("tinyasr_file_next", S, [P]),
            ("tinyasr_file_free", None, [P]),
            ("tinylid_load", P, [S, N]),
            ("tinylid_free", None, [P]),
            ("tinylid_set_vad", C.c_int32, [P, S, N]),
            ("tinylid_detect", C.c_int32, [P, S, N, S, S, N, C.POINTER(C.c_float)]),
        ):
            f = getattr(lib, name)
            f.restype, f.argtypes = res, args
        _lib = lib
    return _lib


def models_dir():
    """Каталог сжатых моделей. Функция, а не константа: путь может прийти из командной строки."""
    return config.path("TINYASR_DIR") / "models"


def unpack(name):
    """Путь к распакованному файлу модели; при первом обращении распаковывает его."""
    unpacked = config.path("TINYASR_DIR") / "examples" / "models"  # общий кэш с examples/tinyasr.sh в TinyASR
    dst = unpacked / name
    if not dst.exists():
        src = models_dir() / (name + ".gz")
        if not src.exists():
            raise TinyasrError(tr("Нет файла модели: {path}", path=src))
        unpacked.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=unpacked, prefix=name)
        try:
            with os.fdopen(fd, "wb") as out, gzip.open(src) as inp:
                shutil.copyfileobj(inp, out)
            os.replace(tmp, dst)
        except BaseException:
            os.unlink(tmp)
            raise
    return dst


def model_for(lang):
    """Имя модели для языка: файл ровно этого языка, иначе общий, где он есть в имени."""
    base = base_lang(lang)
    if base in ("ru", "en", "uk"):
        return "en-ru-uk"
    names = sorted(p.name[: -len(".tzf.gz")] for p in models_dir().glob("*.tzf.gz"))
    if base in names:
        return base
    for n in names:
        if base in n.split("-"):
            return n
    raise TinyasrError(tr("Нет модели для языка «{lang}»", lang=lang))


class Model:
    """Загруженная модель. Одной моделью могут пользоваться несколько сессий.

    name — имя файла без расширения, см. model_for(); threads — на сколько потоков делить работу.
    """

    def __init__(self, name, threads=4):
        self.lib, self.name = _load_lib(), name
        err = C.create_string_buffer(512)
        self.ptr = self.lib.tinyasr_load_file(
            os.fsencode(unpack(name + ".tzf")), os.fsencode(unpack("silero_vad.onnx")), err, len(err))
        if not self.ptr:
            raise TinyasrError(err.value.decode(errors="replace"))
        self.lib.tinyasr_set_threads(self.ptr, threads)

    def langs(self):
        """Коды языков, которые знает эта модель."""
        return [self.lib.tinyasr_lang(self.ptr, i).decode() for i in range(self.lib.tinyasr_lang_count(self.ptr))]

    def set_para(self):
        """Включает разбиение длинного текста на абзацы (слова "\\n")."""
        err = C.create_string_buffer(512)
        if not self.lib.tinyasr_set_para_file(self.ptr, os.fsencode(unpack("tinypar.tpar")), err, len(err)):
            raise TinyasrError(err.value.decode(errors="replace"))

    def close(self):
        """Вызывать, когда все сессии этой модели закрыты."""
        if self.ptr:
            self.lib.tinyasr_free(self.ptr)
            self.ptr = None


class Session:
    """Живое распознавание.

    push() и finish() возвращают список событий:
        {"type": "partial", "open": [...], "tail": [...]}   черновик, заменяет предыдущий
        {"type": "commit", "words": [...]}                  готовые слова, больше не изменятся
        {"type": "eou", "at": с, "p": вероятность}          конец фразы
    Слово: {"text", "start", "end"} и, возможно, "join": true — писать без пробела перед ним.
    """

    def __init__(self, model, lang, beam=0):
        self.lib = model.lib
        err = C.create_string_buffer(512)
        self.ptr = self.lib.tinyasr_session_new(model.ptr, _asr_code(lang).encode(), _clock, beam, 0, err, len(err))
        if not self.ptr:
            raise TinyasrError(err.value.decode(errors="replace"))

    def push(self, pcm):
        """Передаёт очередную порцию звука."""
        return self._events(self.lib.tinyasr_session_push(self.ptr, pcm, len(pcm) // 4))

    def finish(self):
        """Звука больше не будет: распознаёт остаток."""
        return self._events(self.lib.tinyasr_session_finish(self.ptr))

    def close(self):
        if self.ptr:
            self.lib.tinyasr_session_free(self.ptr)
            self.ptr = None

    @staticmethod
    def _events(raw):
        return json.loads(raw) if raw else []


def detect_language(pcm, langs):
    """(язык из langs, вероятность) по записи float32 16 кГц; None, если речи нет. Хватает первой минуты."""
    lib = _load_lib()
    model, vad = unpack("tinylid.bin").read_bytes(), unpack("silero_vad.onnx").read_bytes()
    codes = {_asr_code(x): x for x in reversed(langs)}
    ptr = lib.tinylid_load(model, len(model))
    if not ptr:
        raise TinyasrError(tr("не удалось загрузить tinylid.bin"))
    try:
        if lib.tinylid_set_vad(ptr, vad, len(vad)) != 0:
            raise TinyasrError(tr("tinylid: не удалось загрузить VAD"))
        out, p = C.create_string_buffer(32), C.c_float()
        r = lib.tinylid_detect(ptr, pcm, len(pcm) // 4, ",".join(codes).encode(), out, len(out), C.byref(p))
        code = out.value.decode()
        return (codes.get(code, code), p.value) if r == 1 else None
    finally:
        lib.tinylid_free(ptr)


def transcribe(model, lang, chunks, beam=0):
    """Распознаёт запись с полным контекстом. chunks: куски float32 16 кГц; выдаёт списки слов по мере готовности."""
    lib, err = model.lib, C.create_string_buffer(512)
    ptr = lib.tinyasr_file_new(model.ptr, _asr_code(lang).encode(), beam, err, len(err))
    if not ptr:
        raise TinyasrError(err.value.decode(errors="replace"))
    try:
        for pcm in chunks:
            lib.tinyasr_file_push(ptr, pcm, len(pcm) // 4)
            while (raw := lib.tinyasr_file_next(ptr)) is not None:
                yield json.loads(raw)
        lib.tinyasr_file_finish(ptr)
        while (raw := lib.tinyasr_file_next(ptr)) is not None:
            yield json.loads(raw)
    finally:
        lib.tinyasr_file_free(ptr)


def join_words(words, before=""):
    """Склеивает слова в текст, продолжая before. Пробел не ставится перед словами с признаком join."""
    out = before
    for w in words:
        out += w["text"] if w.get("join") or not out or out[-1] == "\n" else " " + w["text"]
    return out

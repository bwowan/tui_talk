#!/usr/bin/env python3
"""
mic.py — распознаёт речь с микрофона или из аудио- и видеофайлов (TinyASR, всё локально).

Примеры
    ./mic.py                        слушать микрофон, текст появляется прямо во время речи
    ./mic.py -d SC230 -o текст.txt  другой микрофон, готовый текст ещё и в файл
    ./mic.py --list                 какие есть микрофоны
    ./mic.py -p | другая_команда    без интерфейса: готовые фразы построчно
    ./mic.py запись.mp3             распознать файл, язык определится сам
    ./mic.py -t -l ru фильм.mkv     с метками времени, язык задан

Клавиши
    q выход   пробел пауза   l следующий язык   m следующий микрофон   c очистить   ↑↓ прокрутка
    h справка   i язык интерфейса (русский / English)
    9 0 чувствительность микрофона: тише / громче

Два режима
    Микрофон   Engine из sub/capture.py: черновик фразы уточняется на ходу. Язык один, меняется клавишей.
    Файл       ffmpeg декодирует звук, распознаётся вся запись с полным контекстом, это точнее.
               Язык выбирается из списка -l по первой минуте, один на весь файл.
"""
import argparse
import curses
import itertools
import locale
import os
import subprocess
import sys
import tempfile
import time

from sub.capture import (LANGS, add_capture_args, check_langs, default_source, make_engine, next_item, open_output,
                         parse_langs, sources)
from sub.i18n import tr
from sub.screen import Screen
from sub.tinyasr_lib import RATE, Model, TinyasrError, detect_language, join_words, model_for, transcribe

PARAGRAPH_GAP = 2.0  # пауза в речи, после которой текст начинается с нового абзаца, секунд
FILE_CHUNK = 30  # такими кусками читается файл, секунд
DETECT_CHUNKS = 2  # по стольким первым кускам определяется язык


# --- Микрофон --------------------------------------------------------------------------------


class Transcript:
    """Распознанный текст, разбитый на абзацы. output — файл, куда он дописывается, или None."""

    def __init__(self, output=None):
        self.output = output
        self.items = []  # абзацы: [время начала, текст]
        self._last_end = 0.0  # когда закончилось последнее слово, по часам сессии
        self._fresh = True  # следующее слово начинает абзац

    def new_session(self):
        """Запись началась заново: часы сессии снова идут с нуля."""
        self._fresh = True

    def commit(self, words):
        """Добавляет готовые слова."""
        if not words:
            return
        if self._fresh or not self.items or words[0]["start"] - self._last_end > PARAGRAPH_GAP:
            self.items.append([time.strftime("%H:%M:%S"), ""])
        self.items[-1][1] = join_words(words, self.items[-1][1])
        self._last_end, self._fresh = words[-1]["end"], False
        if self.output:
            self.output.write(join_words(words) + "\n")
            self.output.flush()

    def text(self):
        return "\n".join(text for _, text in self.items)


HELP = [("", "Программа"), ("q Esc", "выход, текст остаётся в терминале"), ("l", "следующий язык речи"),
        ("c", "очистить экран")]  # для окна справки, см. Screen


def tui(scr, engine, transcript, srcs):
    """Полноэкранный режим. Возвращается, когда распознавание закончено."""
    ui = Screen(scr, HELP + engine.HELP, tags=False)
    status, error, partial, ended = "запуск…", None, "", False
    names = dict(srcs)
    # Выбранное клавишами. Engine применит это чуть позже, а на экране должно быть видно сразу.
    lang, device = engine.lang, engine.device

    while True:
        for kind, value in engine.events():
            if kind == "status":
                status = value
                if value == "слушаю":
                    transcript.new_session()
            elif kind == "commit":
                transcript.commit(value[0])
            elif kind == "partial":
                partial = value
            elif kind == "error":
                error = value
            elif kind == "end":
                ended = True
        if ended and error is None:  # с ошибкой остаёмся, чтобы её успели прочитать
            return

        ui.begin()
        info = names.get(device, device) or tr("микрофон по умолчанию")
        if engine.gain:
            info = f"{engine.gain_label()}   {info}"
        if engine.lag >= 0.5:
            info += "   " + tr("отставание {n:.1f} с", n=engine.lag)
        color = ui.red if error else ui.green if status == "слушаю" else ui.yellow
        ui.head("ошибка" if error else status, color, engine.level, lang.upper(), info)
        for stamp, text in transcript.items:
            ui.block(stamp, "", text)
        ui.block("…", "", partial, ui.yellow)
        if error:
            ui.block("", "", error, ui.red)
        elif not ui.lines:
            ui.block("", "", tr("Говорите: текст появится здесь."), ui.dim)
        ui.show(ui.KEYS)

        key = ui.key()
        if key == "q":
            if ended:
                return
            status = "завершаю…"
            engine.quit()
        elif key == " ":
            engine.pause()
        elif key == "l":
            lang = next_item(engine.langs, lang)
            engine.set(lang=lang)
        elif key == "m" and srcs:
            device = next_item([name for name, _ in srcs], device)
            engine.set(device=device)
        elif key in engine.GAIN_KEYS:
            engine.change_gain(engine.GAIN_KEYS[key])
        elif key == "c":
            transcript.items.clear()
            ui.scroll = 0


def plain(engine, transcript):
    """Без интерфейса: готовые фразы построчно в stdout. Возвращает код завершения."""
    code = 0
    while True:
        try:
            event = engine.wait_event(1)
        except KeyboardInterrupt:
            engine.quit()  # остаток фразы ещё придёт
            continue
        if event is None:
            continue
        kind, value = event
        if kind == "commit":
            transcript.commit(value[0])
            print(join_words(value[0]), flush=True)
        elif kind == "error":
            print(tr("Ошибка:"), value, file=sys.stderr)
            code = 1
        elif kind == "end":
            return code


def listen(engine, srcs, output, is_plain):
    """Режим микрофона. Возвращает код завершения."""
    transcript = Transcript(output)
    engine.start()
    if is_plain:
        return plain(engine, transcript)
    try:
        curses.wrapper(tui, engine, transcript, srcs)
    except KeyboardInterrupt:  # Ctrl+C: договариваем и забираем последнюю фразу
        engine.quit()
        engine.join(5)
        for kind, value in engine.events():
            if kind == "commit":
                transcript.commit(value[0])
    if transcript.items:
        print(transcript.text())  # экран curses исчезает, поэтому текст оставляем в терминале
    return 0


# --- Файлы -----------------------------------------------------------------------------------


def hms(t):
    """Секунды -> ЧЧ:ММ:СС."""
    return f"{int(t) // 3600:02}:{int(t) // 60 % 60:02}:{int(t) % 60:02}"


def decode(path):
    """Выдаёт звук файла кусками по FILE_CHUNK секунд (float32, 16 кГц, моно).

    Подходит всё, что читает ffmpeg; из видео берётся только звук.
    """
    with tempfile.TemporaryFile() as err:  # не PIPE: переполненный канал остановил бы ffmpeg
        ff = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", "file:" + path, "-vn", "-ac", "1",
                               "-ar", str(RATE), "-f", "f32le", "-"], stdout=subprocess.PIPE, stderr=err)
        try:
            while data := ff.stdout.read(FILE_CHUNK * RATE * 4):
                yield data[: len(data) // 4 * 4]
            if ff.wait() != 0:
                err.seek(0)
                msg = err.read().decode(errors="replace").strip().splitlines()
                raise TinyasrError(msg[-1] if msg else tr("ffmpeg завершился с ошибкой"))
        finally:
            ff.kill()
            ff.stdout.close()
            ff.wait()


class FileTranscriber:
    """Распознаёт файлы по очереди: текст в stdout (и в output), ход работы и ошибки в stderr."""

    def __init__(self, langs, threads, stamps, output):
        self.langs, self.threads, self.stamps = langs, threads, stamps
        self.outputs = [f for f in (sys.stdout, output) if f]
        self.model = None  # остаётся загруженной для следующего файла
        self.tty = sys.stderr.isatty()  # счётчик времени показываем только в терминале

    def run(self, paths):
        """Возвращает код завершения: 1, если хотя бы один файл не удалось распознать."""
        code = 0
        for path in paths:
            try:
                self.transcribe(path, title=len(paths) > 1)
            except (TinyasrError, OSError) as e:
                self.note(tr("Ошибка: {path}: {error}", path=path, error=e))
                code = 1
        return code

    def transcribe(self, path, title):
        """Распознаёт один файл."""
        if not os.path.isfile(path):
            raise TinyasrError(tr("файл не найден"))
        started, seconds = time.monotonic(), 0.0
        chunks = decode(path)
        head = list(itertools.islice(chunks, DETECT_CHUNKS))
        if not head:
            raise TinyasrError(tr("в файле нет звука"))
        lang = self.choose_lang(path, b"".join(head))
        self.load_model(lang)
        if title:
            self.write(f"=== {path}\n")

        def audio():  # те же куски, но по дороге считаем время
            nonlocal seconds
            for chunk in itertools.chain(head, chunks):
                seconds += len(chunk) / 4 / RATE
                self.progress(f"… {hms(seconds)}")
                yield chunk

        last = ""  # последнее напечатанное: от него зависит, нужен ли пробел или перевод строки
        for words in transcribe(self.model, lang, audio()):
            text = self.format(words, last)
            if text:
                self.progress("")
                self.write(text)
                last = text
        if last and not last.endswith("\n"):
            self.write("\n")
        if not last:
            self.note(tr("{path}: речь не найдена", path=path))
        self.note(tr("{path}: {length} звука за {t:.1f} с", path=path, length=hms(seconds),
                     t=time.monotonic() - started))

    def choose_lang(self, path, pcm):
        """Язык файла: заданный или, если в списке их несколько, определённый по началу записи."""
        if len(self.langs) == 1:
            return self.langs[0]
        found = detect_language(pcm, self.langs)
        if found is None:
            self.note(tr("{path}: в начале записи речь не найдена, беру язык {lang}", path=path, lang=self.langs[0]))
            return self.langs[0]
        lang, probability = found
        self.note(tr("{path}: язык {lang} (вероятность {p:.0%})", path=path, lang=lang, p=probability))
        return lang

    def load_model(self, lang):
        name = model_for(lang)
        if self.model and self.model.name == name:
            return
        if self.model:
            self.model.close()
        self.model = Model(name, self.threads)
        self.model.set_para()  # разбивать длинный текст на абзацы

    def format(self, words, last):
        """Очередная порция слов как текст: строка со временем или продолжение абзаца после last."""
        if self.stamps:
            words = [w for w in words if w["text"].strip()]  # границы абзацев здесь не нужны
            if not words:
                return ""
            return f"[{hms(words[0]['start'])} - {hms(words[-1]['end'])}] {join_words(words)}\n"
        before = last[-1:]
        return join_words(words, before)[len(before):]

    def write(self, text):
        for f in self.outputs:
            f.write(text)
            f.flush()

    def note(self, text):
        """Сообщение в stderr, поверх счётчика времени."""
        self.progress("")
        print(text, file=sys.stderr, flush=True)

    def progress(self, text):
        """Счётчик времени: каждый раз переписывает одну и ту же строку терминала."""
        if self.tty:
            print("\r\033[K" + text, end="", file=sys.stderr, flush=True)


# --- Командная строка ------------------------------------------------------------------------


def print_sources():
    """Список устройств записи; звёздочкой отмечено устройство по умолчанию."""
    default = default_source()
    for name, description in sources():
        print("*" if name == default else " ", description, f"\n    {name}")


def main():
    ap = argparse.ArgumentParser(description=tr("Распознаёт речь с микрофона или из аудио- и видеофайлов."))
    ap.add_argument("file", nargs="*", help=tr("аудио- или видеофайлы; без них слушает микрофон"))
    ap.add_argument("-l", "--lang", default=LANGS,
                    help=tr("язык или список через запятую: первый активен, остальные по клавише l; mo - молдавский. "
                         "Для файлов язык выбирается из списка сам (по умолчанию %(default)s)"))
    ap.add_argument("-o", "--output", help=tr("дописывать распознанный текст в файл"))
    ap.add_argument("-p", "--plain", action="store_true", help=tr("без интерфейса, фразы в stdout (для конвейеров)"))
    ap.add_argument("-t", "--times", action="store_true", help=tr("для файлов: показывать время фрагментов"))
    ap.add_argument("--list", action="store_true", help=tr("показать устройства записи"))
    add_capture_args(ap, threads=4)
    args = ap.parse_args()
    locale.setlocale(locale.LC_ALL, "")  # иначе curses не выведет кириллицу

    if args.list:
        print_sources()
        return 0
    langs = parse_langs(args.lang)
    if args.file:
        check_langs(ap, langs)
        try:
            return FileTranscriber(langs, args.threads, args.times, open_output(ap, args.output)).run(args.file)
        except KeyboardInterrupt:
            print(tr("\nпрервано"), file=sys.stderr)
            return 130  # так принято сообщать о Ctrl+C
    engine, srcs = make_engine(ap, args, langs)
    return listen(engine, srcs, open_output(ap, args.output), args.plain or not sys.stdout.isatty())


if __name__ == "__main__":
    sys.exit(main())

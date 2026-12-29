"""
speech.py — озвучка текста движками Piper и Supertonic. Общий модуль, сам не запускается.

Что здесь есть
    Piper, Supertonic       какие голоса установлены и как составить задание на синтез
    speakable()             убирает из текста то, что не нужно читать вслух
    Voice                   поток озвучки: очередь, прерывание, смена голоса на лету
    add_tts_args(),
    choose_tts(), make_voice()  общие параметры командной строки и создание Voice по ним

Путь звука
    say() -> очередь -> процесс синтеза (piper_worker.py или supertonic_worker.py) -> pacat -> колонки

Как программа не слышит саму себя
    Voice ждёт, пока человек замолчит (Engine.quiet), и на время озвучки ставит Engine.muted:
    распознавание получает тишину вместо звука микрофона. В режиме наушников этого не делается.

Где установлены движки: настройки PIPER_DIR и SUPERTONIC_DIR, см. config.py.

Используют: translate_voice.py, voice_chat.py.
"""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config
from .capture import find_device, sinks
from .i18n import tr
from .tinyasr_lib import base_lang

TAIL = 0.4  # столько секунд микрофон ещё заглушён после озвучки: эхо и задержка колонок
MIN_SPEED, MAX_SPEED, SPEED_STEP = 0.5, 2.0, 0.1


# --- Движки ----------------------------------------------------------------------------------


class Tts:
    """Общее для движков. Наследник задаёт поля ниже, заполняет voices и описывает job()."""

    title = ""  # название для экрана
    setting, flag = "", ""  # настройка с каталогом установки (см. config.py) и её ключ
    script = ""  # процесс синтеза
    preferred = {}  # {язык: голос по умолчанию}; для остальных языков берётся первый

    def __init__(self):
        self.home = config.path(self.setting)  # каталог установки, в нём venv
        self.voices = {}  # {язык: [имена голосов]}

    def installed(self):
        return bool(self.voices) and (self.home / "venv/bin/python").exists()

    def names(self, lang):
        """Голоса, которыми можно говорить на этом языке."""
        return self.voices.get(base_lang(lang), [])

    def pick(self, lang, wanted):
        """Имя голоса для языка или None, если говорить нечем.

        wanted — выбор пользователя {язык: имя или его часть}; ключ "*" — для всех языков.
        """
        base, names = base_lang(lang), self.names(lang)
        want = wanted.get(lang) or wanted.get(base) or wanted.get("*") or self.preferred.get(base, "")
        return next((n for n in names if want in n), names[0] if names else None)

    def job(self, name, lang, speed):
        """Задание для процесса синтеза, без текста."""
        raise NotImplementedError


class Piper(Tts):
    """Быстрый движок; у каждого языка свои голоса — файлы .onnx в каталоге Piper."""

    title, script = "Piper", "piper_worker.py"
    setting, flag = "PIPER_DIR", "--piper-dir"
    preferred = {"ru": "irina", "en": "alan", "fr": "siwis"}

    def __init__(self):
        super().__init__()
        for p in sorted(self.home.glob("*.onnx")):
            if Path(f"{p}.json").exists():  # без описания .json голос не загрузится
                self.voices.setdefault(p.name.split("_")[0].lower(), []).append(p.stem)

    def job(self, name, lang, speed):
        return {"model": str(self.home / f"{name}.onnx"), "scale": 1 / speed}


class Supertonic(Tts):
    """Движок помедленнее; одни и те же десять голосов говорят на всех языках."""

    title, script = "Supertonic", "supertonic_worker.py"
    setting, flag = "SUPERTONIC_DIR", "--supertonic-dir"
    LANGS = "en ko ja ar bg cs da de el es et fi fr hi hr hu id it lt lv nl pl pt ro ru sk sl sv tr uk vi".split()

    def __init__(self):
        super().__init__()
        names = sorted(p.stem for p in (self.home / "model/voice_styles").glob("*.json"))
        if names:
            self.voices = {lang: names for lang in self.LANGS}

    def job(self, name, lang, speed):
        return {"model": str(self.home / "model"), "voice": name, "lang": base_lang(lang), "speed": speed}


ENGINES = {"piper": Piper, "supertonic": Supertonic}  # порядок — порядок переключения клавишей e


# --- Озвучка ---------------------------------------------------------------------------------


def speakable(text):
    """Убирает то, что не нужно читать вслух: разметку, ссылки, эмодзи."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [текст](ссылка) -> текст
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*(?:[-*•]|#+)\s+", "", text, flags=re.M)  # маркеры списков и заголовков
    text = re.sub(r"[*_`#~|]+", "", text)
    text = re.sub("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", text)
    return " ".join(text.split())


class Voice(threading.Thread):
    """Поток озвучки.

    Единица озвучки — реплика: номер из new(), один или несколько вызовов say() с её частями
    и завершающий finish(). Части звучат подряд, без пауз, поэтому длинный ответ LLM можно
    озвучивать по предложениям, пока он ещё пишется. Реплики звучат по очереди, перед каждой
    Voice ждёт, пока человек замолчит.

    Скорость, голос и движок берутся в момент синтеза, поэтому их смена действует
    со следующей части, даже посреди реплики.
    """

    # Действия для клавиш; интерфейс вызывает ACTIONS[клавиша](voice)
    HELP = [("", "Озвучка"), ("v", "голос вкл/выкл"), ("+ -", "скорость"), ("g G", "следующий / предыдущий голос"),
            ("e", "другой движок: Piper или Supertonic"),
            ("u", "режим наушников: микрофон не глушится во время озвучки")]  # для окна справки, см. Screen

    def __init__(self, engine, tts, wanted, speed, sink, headphones, lang):
        """engine — Engine, который слушает микрофон; lang() возвращает язык, на котором сейчас говорим."""
        super().__init__(daemon=True)
        self.engine, self.tts, self.sink, self.lang = engine, tts, sink, lang
        self.wanted = {tts.title: wanted}  # выбранные голоса у каждого движка свои
        self.speed, self.headphones, self.on = speed, headphones, True
        self.state = ""  # «жду паузы», «говорю» или пусто
        self.error = ""
        self._jobs = queue.Queue()  # (номер, язык, текст); язык None — конец реплики; номер None — загрузить голос
        self._lock = threading.Lock()  # защищает счётчики и _player: их меняют разные потоки
        self._count = 0  # номер последней реплики
        self._stopped = 0  # реплики до этого номера включительно отменены
        self._pending = 0  # сколько заданий ещё в очереди или в работе
        self._player, self._rate = None, 0  # запущенный pacat и частота его звука
        self._workers = {}  # {движок: процесс синтеза}

    # --- Вызывается из интерфейса и потока LLM

    def new(self):
        """Номер новой реплики."""
        with self._lock:
            self._count += 1
            return self._count

    def say(self, n, lang, text):
        """Произнести часть реплики n."""
        text = speakable(text)
        if not self.on or not re.search(r"\w", text):  # одни знаки препинания не читаем
            return
        if self._pick(lang) is None:
            self.error = tr("нет голоса {lang}", lang=lang.upper())
            return
        self.error = ""
        self._put(n, lang, text)

    def finish(self, n):
        """Реплика n закончена. Вызывать обязательно: до этого микрофон остаётся заглушённым."""
        self._put(n, None, "")

    def cancel(self, n):
        """Замолчать и не произносить реплики с номером до n включительно."""
        with self._lock:
            self._stopped = max(self._stopped, n)
            if self._player:
                self._player.terminate()

    def busy(self):
        """Есть что произносить, даже если звука ещё нет."""
        return self._pending > 0

    def speaking(self):
        """Звук уже идёт."""
        return self._player is not None

    def status(self):
        """Движок, голос и скорость для верхней строки экрана."""
        name = self._pick(self.lang())
        if self.error:
            s = self.error
        elif not self.on:
            s = tr("голос выкл")
        elif name is None:
            s = tr("нет голоса {lang}", lang=self.lang().upper())
        else:
            short = name.split("-")[1] if "-" in name else name  # ru_RU-irina-medium -> irina
            s = f"{self.tts.title} {short} ×{self.speed:.1f}"
        return s + (tr(" (наушники)") if self.headphones else "")

    # --- Действия клавиш

    def stop(self):
        self.cancel(self._count)

    def toggle(self):
        self.on = not self.on
        if not self.on:
            self.stop()

    def toggle_headphones(self):
        self.headphones = not self.headphones

    def faster(self, step=SPEED_STEP):
        self.speed = min(MAX_SPEED, max(MIN_SPEED, round(self.speed + step, 1)))

    def slower(self):
        self.faster(-SPEED_STEP)

    def next_voice(self, step=1):
        """Следующий по кругу голос текущего языка; step=-1 — предыдущий."""
        lang = self.lang()
        names = self.tts.names(lang)
        if names:
            i = names.index(self._pick(lang))
            self.wanted.setdefault(self.tts.title, {})[lang] = names[(i + step) % len(names)]
            self._warm_up()

    def prev_voice(self):
        self.next_voice(-1)

    def next_engine(self):
        """Другой движок. Голос, выбранный в прежнем, запоминается."""
        kinds = list(ENGINES.values())
        tts = kinds[(kinds.index(type(self.tts)) + 1) % len(kinds)]()
        if not tts.installed():
            self.error = tr("не найден {name}", name=tts.title)
            return
        self.tts = tts
        self._warm_up()

    ACTIONS = {"s": stop, "v": toggle, "u": toggle_headphones, "+": faster, "=": faster, "-": slower,
               "g": next_voice, "shift+g": prev_voice, "e": next_engine}

    # --- Внутреннее

    def _put(self, *job):
        with self._lock:
            self._pending += 1
            self._jobs.put(job)

    def _warm_up(self):
        """Просит поток озвучки загрузить выбранный голос заранее. В _pending не считается."""
        self.error = ""
        self._jobs.put((None, None, ""))

    def _pick(self, lang):
        return self.tts.pick(lang, self.wanted.get(self.tts.title, {}))

    def _fail(self, e):
        self.error = f"{self.tts.title}: {e}"
        if not sys.stdout.isatty():  # без интерфейса ошибку больше негде показать
            print(self.error, file=sys.stderr, flush=True)

    def run(self):
        self._preload()
        while True:
            n, lang, text = self._jobs.get()
            if n is None:
                self._preload()
                continue
            try:
                if lang is None or n <= self._stopped:
                    self._close(n)
                else:
                    self._speak(n, lang, text)
            except Exception as e:  # озвучка — дополнение: её сбой не должен мешать программе
                self._fail(e)
                self.cancel(n)
            finally:
                with self._lock:
                    self._pending -= 1

    def _preload(self):
        """Загружает голос, чтобы первая фраза не ждала."""
        lang = self.lang()
        if self._pick(lang):
            try:
                for _ in self._synth(lang, ""):
                    pass
            except Exception as e:
                self._fail(e)

    def _speak(self, n, lang, text):
        """Синтезирует часть реплики и отправляет звук в плеер, при необходимости запуская его."""
        while self._player is None and not self.headphones and not self.engine.quiet():
            if n <= self._stopped:
                return
            self.state = "жду паузы"
            time.sleep(0.05)
        for rate, pcm in self._synth(lang, text):
            if self._player and rate != self._rate and n > self._stopped:
                self._close(n)  # голос сменили посреди реплики, а у нового другая частота звука
            with self._lock:
                if n <= self._stopped:
                    continue  # прервали; остаток всё равно дочитываем, см. _synth
                if self._player is None:
                    self.engine.muted = not self.headphones
                    self._player, self._rate = self._open(rate), rate
                    self.state = "говорю"
                player = self._player
            try:
                player.stdin.write(pcm)  # ждёт, если плеер ещё не проиграл предыдущее
                player.stdin.flush()
            except BrokenPipeError:
                pass  # плеер остановили или он упал: причину выяснит _close

    def _open(self, rate):
        """Запускает pacat; start_new_session — чтобы Ctrl+C не обрывал его раньше времени."""
        return subprocess.Popen(
            ["pacat", "--playback", "--raw", "--format=s16le", f"--rate={rate}", "--channels=1",
             "--latency-msec=100", "--client-name=tinyasr-voice"] + (["-d", self.sink] if self.sink else []),
            stdin=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)

    def _close(self, n):
        """Ждёт, пока доиграет звук, и снова включает микрофон."""
        self.state = ""
        player = self._player
        if player is None:
            return
        try:
            try:
                player.stdin.close()
            except BrokenPipeError:
                pass
            message = player.stderr.read().decode(errors="replace").strip()
            if player.wait() != 0 and n > self._stopped:
                raise RuntimeError(message or tr("не удалось воспроизвести звук"))
            if self.engine.muted:
                time.sleep(TAIL)
        finally:
            with self._lock:
                self._player = None
            self.engine.muted = False

    def _synth(self, lang, text):
        """Выдаёт куски (частота, звук s16le) от процесса синтеза; протокол описан в worker.py.

        Дочитывать нужно до конца, даже если звук уже не нужен: иначе остаток
        этой фразы примется за начало следующей.
        """
        tts, name = self.tts, self._pick(lang)
        if name is None:
            raise RuntimeError(tr("нет голоса {lang}", lang=lang.upper()))
        w = self._workers.get(tts.title)
        if w is None or w.poll() is not None:  # ещё не запускали или процесс упал
            w = self._workers[tts.title] = subprocess.Popen(
                [str(tts.home / "venv/bin/python"), str(Path(__file__).resolve().with_name(tts.script))],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        w.stdin.write(json.dumps({**tts.job(name, lang, self.speed), "text": text}).encode() + b"\n")
        w.stdin.flush()
        while True:
            line = w.stdout.readline()
            if not line:
                raise RuntimeError(tr("синтезатор завершился"))
            head = json.loads(line)
            if "end" in head:
                if head["error"]:
                    raise RuntimeError(head["error"])
                return
            yield head["rate"], w.stdout.read(head["bytes"])


# --- Командная строка ------------------------------------------------------------------------


def add_tts_args(ap):
    """Параметры озвучки, общие для программ с голосом."""
    ap.add_argument("--tts", choices=ENGINES, default="piper", help=tr("движок озвучки (по умолчанию %(default)s)"))
    ap.add_argument("--voice", default="", metavar=tr("[ЯЗЫК=]ИМЯ,..."),
                    help=tr("голоса, например ru=ruslan,en=cori или, для Supertonic, F1 на все языки"))
    ap.add_argument("--voices", action="store_true", help=tr("показать голоса выбранного движка"))
    ap.add_argument("--speed", type=float, default=1.0,
                    help=tr("скорость речи, {a}–{b} (по умолчанию %(default)s)", a=MIN_SPEED, b=MAX_SPEED))
    ap.add_argument("--speaker", help=tr("устройство вывода: имя или его часть "
                         "(по умолчанию системное; список: pactl list short sinks)"))
    config.add_dir_arg(ap, "--piper-dir", "PIPER_DIR", tr("каталог Piper"))
    config.add_dir_arg(ap, "--supertonic-dir", "SUPERTONIC_DIR", tr("каталог Supertonic"))
    ap.add_argument("--headphones", action="store_true",
                    help=tr("вы в наушниках: не глушить микрофон во время озвучки и не ждать паузы"))


def choose_tts(ap, args):
    """(движок, выбранные голоса) по параметрам; заодно проверяет скорость и устройство вывода.

    С --voices печатает список голосов и выходит.
    """
    tts = ENGINES[args.tts]()
    if args.voices:
        for lang, names in tts.voices.items():
            for n in names:
                print("*" if n == tts.pick(lang, {}) else " ", lang, n)
        sys.exit(0)
    if not tts.installed():
        ap.error(tr("не найден {name}: {path}; задайте путь ключом {flag} или в config.env",
                    name=tts.title, path=tts.home, flag=tts.flag))
    if not MIN_SPEED <= args.speed <= MAX_SPEED:
        ap.error(tr("--speed: от {a} до {b}", a=MIN_SPEED, b=MAX_SPEED))
    if args.speaker:
        args.speaker = find_device(ap, sinks(), args.speaker, "pactl list short sinks")
    wanted = {}
    for item in filter(None, args.voice.split(",")):
        lang, _, name = item.rpartition("=")
        lang = lang.strip().lower() or "*"
        names = sum(tts.voices.values(), []) if lang == "*" else tts.names(lang)
        if not name or not any(name in n for n in names):
            ap.error(tr("голос «{name}» не найден, см. --voices", name=item))
        wanted[lang] = name
    return tts, wanted


def make_voice(args, engine, tts, wanted, lang):
    """Voice по параметрам командной строки. Поток ещё не запущен."""
    return Voice(engine, tts, wanted, args.speed, args.speaker, args.headphones, lang)

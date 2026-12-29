"""
capture.py — запись с микрофона и живое распознавание. Общий модуль, сам не запускается.

Что здесь есть
    LANGS, NAMES            языки, которые предлагают программы, и их названия для LLM
    parse_langs() и др.     разбор списка языков и переключение по кругу
    sources() и др.         поиск устройств записи и вывода (PipeWire/PulseAudio, через pactl)
    Engine                  поток, который пишет звук и отдаёт распознанный текст
    add_capture_args(),
    make_engine()           общие параметры командной строки и создание Engine по ним

Как устроен Engine
    микрофон -> parec -> поток чтения -> очередь -> TinyASR -> очередь out -> интерфейс
                                                      ^
                                      команды интерфейса (очередь cmd)

    Интерфейс никогда не ждёт распознавания: он раз в 50 мс забирает события через
    events() и отправляет команды методами quit(), pause(), set().

    События (вид, значение):
        ("status", текст)                   «загрузка модели…», «слушаю», «пауза»
        ("partial", текст)                  черновик текущей фразы, заменяет предыдущий черновик
        ("commit", (слова, язык, перевод))  готовые слова; язык и язык перевода — на момент речи
        ("error", текст)                    запись или распознавание прервались
        ("end", None)                       последнее событие, поток закончил работу

Используют: mic.py, translate.py, translate_voice.py, voice_chat.py.
"""
import argparse
import array
import os
import queue
import subprocess
import threading
import time

from . import config
from .i18n import UI_LANGS, tr, ui_lang
from .tinyasr_lib import RATE, Model, Session, TinyasrError, join_words, model_for, models_dir

# Языки по умолчанию. «mo» (молдавский) — псевдоним румынского, см. ALIASES в tinyasr_lib.py.
# Чтобы добавить язык во все программы, допишите его код сюда (и в TARGETS в translate.py).
LANGS = "ru,en,uk,mo,el,fr,he"

# Названия языков для промптов LLM. Если кода здесь нет, в промпт попадёт сам код.
NAMES = {
    "ru": "русский", "en": "английский", "uk": "украинский", "mo": "румынский (Молдова, латиница)",
    "ro": "румынский", "el": "греческий", "de": "немецкий", "fr": "французский", "es": "испанский",
    "it": "итальянский", "pt": "португальский", "pl": "польский", "tr": "турецкий", "bg": "болгарский",
    "zh": "китайский", "ja": "японский", "ko": "корейский", "ar": "арабский", "he": "иврит",
}

CHUNK_SECONDS = 0.1  # такими порциями звук передаётся в распознавание
CHUNK = int(RATE * CHUNK_SECONDS) * 4  # то же в байтах: один отсчёт float32 занимает 4 байта
GAIN_STEP, GAIN_MAX = 3, 30  # шаг и предел усиления микрофона, дБ; +6 дБ — вдвое громче
QUIET = 0.8  # столько секунд без речи считается паузой: можно начинать озвучку


# --- Языки -----------------------------------------------------------------------------------


def lang_name(code):
    """Название языка для промпта LLM."""
    return NAMES.get(code.lower(), code)


def parse_langs(text):
    """«ru, EN» -> ["ru", "en"]."""
    return [x.strip().lower() for x in text.split(",") if x.strip()]


def with_defaults(langs, defaults):
    """Языки для переключения клавишей: если задан всего один, к нему добавляются остальные по умолчанию."""
    return langs if len(langs) > 1 else langs + [x for x in parse_langs(defaults) if x not in langs]


def next_item(items, current, skip=None):
    """Следующий по кругу элемент после current, кроме skip. Если выбирать не из чего, вернёт current."""
    i = items.index(current) if current in items else -1
    rest = [x for x in items[i + 1:] + items[:i + 1] if x != skip]
    return rest[0] if rest else current


# --- Звуковые устройства ---------------------------------------------------------------------


def _pactl(*args):
    """Вывод pactl или пустая строка, если его нет или звуковой сервер не отвечает."""
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5,
                              env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout  # без перевода полей
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _devices(kind):
    """[(имя, описание)] устройств; kind — "sources" (запись) или "sinks" (вывод)."""
    res, name = [], None
    for line in map(str.strip, _pactl("list", kind).splitlines()):
        if line.startswith("Name: "):
            name = line[6:]
        elif line.startswith("Description: ") and name:
            res.append((name, line[13:]))
            name = None
    return res


def sources():
    """Устройства записи. Мониторы выходов («что играет в колонках») — в конце."""
    return sorted(_devices("sources"), key=lambda s: s[0].endswith(".monitor"))


def sinks():
    """Устройства вывода."""
    return _devices("sinks")


def default_source():
    """Имя устройства записи по умолчанию или пустая строка."""
    return _pactl("get-default-source").strip()


def find_device(ap, devices, wanted, hint):
    """Имя устройства по точному имени либо по части имени или описания.

    Не нашлось — ошибка и выход: сам PipeWire вместо неизвестного устройства молча взял бы
    устройство по умолчанию. hint — команда, которая покажет список.
    """
    found = [n for n, _ in devices if wanted == n] or \
            [n for n, d in devices if wanted.lower() in f"{n} {d}".lower()]
    if not found:
        ap.error(tr("устройство «{name}» не найдено, см. {hint}", name=wanted, hint=hint))
    return found[0]


# --- Запись и распознавание ------------------------------------------------------------------


def amplify(data, gain):
    """Звук float32, усиленный на gain дБ; то, что вышло за пределы -1..1, срезается."""
    if not gain:
        return data
    k = 10 ** (gain / 20)
    return array.array("f", [min(1.0, max(-1.0, x * k)) for x in array.array("f", data)]).tobytes()


class Engine(threading.Thread):
    """Поток записи и распознавания. Устройство и формат событий описаны в начале файла.

    Язык и устройство меняются только между отрезками записи: по команде текущая фраза
    договаривается, запись останавливается и начинается заново с новыми настройками.

    Поля, которые можно читать из интерфейса:
        lang, target, device    действующие настройки (новые вступают в силу чуть позже команды)
        gain                    усиление микрофона, дБ; меняется сразу, без перезапуска записи
        level                   громкость последней порции звука после усиления, 0..1
        lag                     сколько секунд записанного звука ещё не распознано
        paused                  запись приостановлена
    Поле, которое меняет озвучка:
        muted                   True: вместо звука микрофона распознаётся тишина
    """

    # Клавиши усиления, как громкость в mpv; интерфейс вызывает change_gain(GAIN_KEYS[клавиша])
    GAIN_KEYS = {"9": -GAIN_STEP, "0": GAIN_STEP}
    HELP = [("", "Микрофон"), ("пробел", "пауза и продолжение, на паузе микрофон свободен"), ("m", "следующий микрофон"),
            ("9 0", "чувствительность: тише / громче")]  # для окна справки, см. Screen

    def __init__(self, langs, device, threads, target=None, gain=0):
        super().__init__(daemon=True)
        self.langs, self.lang, self.target = langs, langs[0], target
        self.device, self.threads = device, threads
        self.gain = gain
        self.level = self.lag = 0.0
        self.paused = self.muted = False
        self.speaking = False  # есть незаконченная фраза
        self.spoke = 0.0  # когда в последний раз была слышна речь (time.monotonic)
        self._cmd, self._out = queue.Queue(), queue.Queue()

    # Команды и события: вызываются из потока интерфейса.

    def quit(self):
        """Договорить начатое и закончить работу; последним придёт событие "end"."""
        self._cmd.put(("quit", None))

    def pause(self):
        """Приостановить запись (микрофон освобождается) или продолжить её."""
        self._cmd.put(("pause", None))

    def set(self, **fields):
        """Сменить lang, target или device."""
        self._cmd.put(("set", fields))

    def change_gain(self, step):
        """Меняет усиление микрофона на step дБ. Действует сразу и не прерывает фразу."""
        self.gain = min(GAIN_MAX, max(-GAIN_MAX, self.gain + step))

    def gain_label(self):
        """«+6 дБ» или пустая строка, если звук не усилен и не ослаблен."""
        return tr("{n:+g} дБ", n=self.gain) if self.gain else ""

    def events(self):
        """Все накопившиеся события, без ожидания."""
        while True:
            try:
                yield self._out.get_nowait()
            except queue.Empty:
                return

    def wait_event(self, timeout):
        """Следующее событие или None, если за timeout секунд ничего не пришло."""
        try:
            return self._out.get(timeout=timeout)
        except queue.Empty:
            return None

    def quiet(self):
        """Человек сейчас молчит: фраза закончена и прошло QUIET секунд (или запись не идёт)."""
        if self.paused or not self.is_alive():
            return True
        return not self.speaking and time.monotonic() - self.spoke > QUIET

    # Дальше — сам поток.

    def run(self):
        model = None
        try:
            while True:
                name = model_for(self.lang)
                if model is None or model.name != name:  # у соседних языков модель общая: ru, en, uk
                    self._out.put(("status", "загрузка модели…"))
                    if model:
                        model.close()
                    model = Model(name, self.threads)
                if not self._apply(self._listen(model)):
                    break
        except Exception as e:  # поток не должен умирать молча: показываем причину
            self._out.put(("error", str(e) or repr(e)))
        finally:
            self._out.put(("end", None))

    def _listen(self, model):
        """Один непрерывный отрезок записи. Возвращает команду, которая его прервала."""
        session = Session(model, self.lang)
        # start_new_session: Ctrl+C в терминале получаем только мы, а не ещё и parec
        rec = subprocess.Popen(
            ["parec", "--raw", "--format=float32le", f"--rate={RATE}", "--channels=1", "--latency-msec=50",
             "--client-name=tinyasr-mic"] + (["-d", self.device] if self.device else []),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        audio = queue.Queue()
        threading.Thread(target=self._read, args=(rec.stdout, audio), daemon=True).start()
        self._out.put(("status", "слушаю"))
        command = None
        try:
            while command is None:
                try:
                    command = self._cmd.get_nowait()
                    break
                except queue.Empty:
                    pass
                try:
                    data = audio.get(timeout=CHUNK_SECONDS)
                except queue.Empty:
                    continue
                if data is None:  # parec закрылся сам: устройство отключили или его нет
                    reason = rec.stderr.read().decode(errors="replace").strip()
                    raise TinyasrError(tr("запись прервалась: {reason}", reason=reason or tr("parec завершился")))
                self.level = max(map(abs, array.array("f", data)), default=0.0)
                self.lag = audio.qsize() * CHUNK_SECONDS
                self._emit(session.push(data))
            return command
        finally:
            rec.terminate()
            rec.wait()
            self.level = self.lag = 0.0
            if command is not None:  # распознаём то, что записано, но ещё не обработано
                while (data := audio.get()) is not None:
                    self._emit(session.push(data))
                self._emit(session.finish())
            session.close()
            self.speaking = False
            self._out.put(("partial", ""))

    def _read(self, pipe, audio):
        """Отдельный поток: перекладывает звук из parec в очередь, чтобы запись не ждала распознавания."""
        while data := pipe.read(CHUNK):
            data = data[: len(data) // 4 * 4]  # последний кусок может оборваться посреди отсчёта
            # Тишину подставляем здесь, в момент записи: в очереди уже может лежать речь человека.
            audio.put(bytes(len(data)) if self.muted else amplify(data, self.gain))
        audio.put(None)

    def _apply(self, command):
        """Выполняет команду и все пришедшие следом. False: пора заканчивать работу.

        Накопившиеся команды применяются разом, чтобы несколько быстрых нажатий
        не перезапускали запись по одному разу каждое.
        """
        while True:
            kind, value = command
            if kind == "quit":
                return False
            if kind == "pause":
                self.paused = not self.paused
            elif kind == "set":
                for field, x in value.items():
                    setattr(self, field, x)
            try:
                command = self._cmd.get_nowait()
                continue
            except queue.Empty:
                pass
            if not self.paused:
                return True
            self._out.put(("status", "пауза"))
            command = self._cmd.get()  # на паузе ждём следующей команды

    def _emit(self, events):
        """Переводит события TinyASR в события для интерфейса и следит, говорит ли человек."""
        for e in events:
            if e["type"] == "commit":
                self.spoke = time.monotonic()
                self._out.put(("commit", (e["words"], self.lang, self.target)))
            elif e["type"] == "partial":
                text = join_words(e["tail"], join_words(e["open"]))
                self.speaking = bool(text.strip())
                if self.speaking:
                    self.spoke = time.monotonic()
                self._out.put(("partial", text))


# --- Командная строка ------------------------------------------------------------------------


def gain_arg(text):
    """Значение --gain: число дБ от -GAIN_MAX до GAIN_MAX."""
    value = float(text)
    if not -GAIN_MAX <= value <= GAIN_MAX:
        raise argparse.ArgumentTypeError(tr("нужно число от -{n} до {n}", n=GAIN_MAX))
    return value


def add_capture_args(ap, threads):
    """Параметры записи, общие для всех программ. threads — число потоков по умолчанию."""
    ap.add_argument("--ui", choices=UI_LANGS, default=ui_lang(),  # само значение читает i18n.py
                    help=tr("язык интерфейса; на ходу - клавиша i (по умолчанию %(default)s)"))
    ap.add_argument("-d", "--device", help=tr("микрофон: имя или его часть (по умолчанию системный; список: ./mic.py --list)"))
    config.add_dir_arg(ap, "--stt-dir", "TINYASR_DIR", tr("каталог TinyASR"))
    ap.add_argument("--gain", type=gain_arg, default=0, metavar=tr("дБ"),
                    help=tr("усиление микрофона, от -{n} до {n}; на ходу - клавиши 9 и 0 (по умолчанию %(default)s)",
                            n=GAIN_MAX))
    ap.add_argument("-j", "--threads", type=int, default=threads,
                    help=tr("потоки распознавания (по умолчанию %(default)s)"))


def check_langs(ap, langs):
    """Завершает программу с понятной ошибкой, если список пуст или для языка нет модели."""
    if not langs:
        ap.error(tr("не указан язык"))
    if not models_dir().is_dir():
        ap.error(tr("не найден {name}: {path}; задайте путь ключом {flag} или в config.env",
                    name="TinyASR", path=models_dir(), flag="--stt-dir"))
    try:
        for x in langs:
            model_for(x)
    except TinyasrError as e:
        ap.error(str(e))


def make_engine(ap, args, langs, target=None):
    """(Engine, список устройств) по параметрам командной строки. Поток ещё не запущен."""
    check_langs(ap, langs)
    srcs = sources()
    device = find_device(ap, srcs, args.device, "./mic.py --list") if args.device else default_source() or None
    return Engine(with_defaults(langs, LANGS), device, args.threads, target, args.gain), srcs


def open_output(ap, path):
    """Файл из параметра -o, открытый на дозапись, или None."""
    try:
        return open(path, "a", encoding="utf-8") if path else None
    except OSError as e:
        ap.error(str(e))

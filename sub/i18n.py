"""
i18n.py — язык интерфейса: русский или английский. Общий модуль, сам не запускается.

    tr("слушаю")                           перевод на текущий язык
    tr("отставание {n:.1f} с", n=1.25)     то же с подстановкой значений
    toggle()                               переключить язык; его вызывает Screen по клавише i

Строки в коде русские, они же ключи словаря EN. Если перевода нет, показывается русская строка.
Подсказки по клавишам, справку и состояние переводит сам Screen, остальное — тот, кто показывает.

Начальный язык: ключ --ui, иначе настройка TINYASR_UI (см. config.py). Ключ ищется здесь, до argparse,
чтобы на нужном языке была и справка -h. Язык речи и промпты для LLM от языка интерфейса не зависят.

Используют: все программы и модули, которые что-то показывают.
"""
import sys

from . import config

UI_LANGS = ("ru", "en")

EN = {
    # Состояние
    "запуск…": "starting…",
    "загрузка модели…": "loading model…",
    "слушаю": "listening",
    "пауза": "paused",
    "завершаю…": "stopping…",
    "заканчиваю…": "finishing…",
    "ошибка": "error",
    "говорю": "speaking",
    "думаю…": "thinking…",
    "жду паузы": "waiting for a pause",
    "микрофон по умолчанию": "default microphone",
    "отставание {n:.1f} с": "lag {n:.1f} s",
    "в очереди: {n}": "queued: {n}",
    "{n:+g} дБ": "{n:+g} dB",
    "креативность": "creativity",
    "голос выкл": "voice off",
    "нет голоса {lang}": "no voice for {lang}",
    " (наушники)": " (headphones)",
    # Текст на экране
    "Говорите: текст появится здесь.": "Speak: the text will appear here.",
    "Говорите: здесь появятся фраза и её перевод.": "Speak: the phrase and its translation will appear here.",
    "Говорите: после паузы LLM ответит.": "Speak: the LLM will answer after a pause.",
    "не переведено: {error}  (r - повторить)": "not translated: {error}  (r - retry)",
    "нет ответа: {error}  (r - повторить)": "no answer: {error}  (r - retry)",
    "(нет перевода)": "(no translation)",
    " [прервано]": " [interrupted]",
    "Я": "Me",
    "↓ ещё {n}": "↓ {n} more",
    # Подсказки внизу экрана
    "q выход": "q quit",
    "q выйти, не дожидаясь": "q quit without waiting",
    "h справка": "h help",
    "i English": "i Русский",
    # Окно справки
    " Справка ": " Help ",
    " h закрыть ": " h close ",
    " ↑↓ прокрутка ": " ↑↓ scroll ",
    "Программа": "Program",
    "Озвучка": "Voice",
    "Микрофон": "Microphone",
    "Экран": "Screen",
    "пробел": "space",
    "выход": "quit",
    "выход, текст остаётся в терминале": "quit, the text stays in the terminal",
    "выход, начатые переводы доделываются": "quit once pending translations are done",
    "следующий язык речи": "next speech language",
    "следующий язык перевода": "next translation language",
    "следующий язык ответов": "next answer language",
    "поменять языки местами": "swap the languages",
    "повторить неудавшиеся переводы": "retry failed translations",
    "повторить запрос после ошибки": "retry the request after an error",
    "очистить экран": "clear the screen",
    "новый разговор": "new chat",
    "прервать озвучку": "stop speaking",
    "прервать ответ: и голос, и генерацию": "interrupt the answer: both voice and generation",
    "креативность ответов: больше / меньше": "answer creativity: more / less",
    "голос вкл/выкл": "voice on/off",
    "скорость": "speed",
    "следующий / предыдущий голос": "next / previous voice",
    "другой движок: Piper или Supertonic": "other engine: Piper or Supertonic",
    "режим наушников: микрофон не глушится во время озвучки": "headphones mode: the microphone stays on while speaking",
    "пауза и продолжение, на паузе микрофон свободен": "pause and resume; the microphone is released while paused",
    "следующий микрофон": "next microphone",
    "чувствительность: тише / громче": "sensitivity: lower / higher",
    "прокрутка": "scroll",
    "в конец": "to the end",
    "эта справка": "this help",
    "язык интерфейса: русский / English": "interface language: русский / English",
    # Ошибки и сообщения
    "Ошибка:": "Error:",
    "Ошибка перевода:": "Translation error:",
    "Ошибка: {path}: {error}": "Error: {path}: {error}",
    "\nпрервано": "\ninterrupted",
    "ffmpeg завершился с ошибкой": "ffmpeg failed",
    "файл не найден": "file not found",
    "в файле нет звука": "the file has no audio",
    "{path}: речь не найдена": "{path}: no speech found",
    "{path}: {length} звука за {t:.1f} с": "{path}: {length} of audio in {t:.1f} s",
    "{path}: в начале записи речь не найдена, беру язык {lang}":
        "{path}: no speech found at the beginning, using language {lang}",
    "{path}: язык {lang} (вероятность {p:.0%})": "{path}: language {lang} (probability {p:.0%})",
    "запись прервалась: {reason}": "recording stopped: {reason}",
    "parec завершился": "parec exited",
    "модель вернула пустой ответ": "the model returned an empty answer",
    "не удалось воспроизвести звук": "could not play the sound",
    "синтезатор завершился": "the speech synthesizer exited",
    "устройство «{name}» не найдено, см. {hint}": "device \"{name}\" not found, see {hint}",
    "нужно число от -{n} до {n}": "expected a number from -{n} to {n}",
    "не указан язык": "no language given",
    "язык перевода совпадает с языком речи": "the translation language is the same as the speech language",
    "нужен терминал": "a terminal is required",
    "не найден {name}": "{name} not found",
    "не найден {name}: {path}; задайте путь ключом {flag} или в config.env":
        "{name} not found: {path}; set the path with {flag} or in config.env",
    "--speed: от {a} до {b}": "--speed: from {a} to {b}",
    "голос «{name}» не найден, см. --voices": "voice \"{name}\" not found, see --voices",
    "Нет {path}: сначала запустите ./build_lib.sh": "{path} is missing: run ./build_lib.sh first",
    "Нет файла модели: {path}": "Model file is missing: {path}",
    "Нет модели для языка «{lang}»": "No model for language \"{lang}\"",
    "не удалось загрузить tinylid.bin": "could not load tinylid.bin",
    "tinylid: не удалось загрузить VAD": "tinylid: could not load VAD",
    # Справка -h
    "Распознаёт речь с микрофона или из аудио- и видеофайлов.":
        "Recognizes speech from a microphone or from audio and video files.",
    "Слушает микрофон и переводит речь локальной LLM (llama-server).":
        "Listens to the microphone and translates speech with a local LLM (llama-server).",
    "Слушает микрофон, переводит речь локальной LLM и произносит перевод.":
        "Listens to the microphone, translates speech with a local LLM and speaks the translation.",
    "Голосовой разговор с локальной LLM (llama-server).": "Voice chat with a local LLM (llama-server).",
    "язык интерфейса; на ходу - клавиша i (по умолчанию %(default)s)":
        "interface language; key i switches it at run time (default: %(default)s)",
    "аудио- или видеофайлы; без них слушает микрофон": "audio or video files; without them, listens to the microphone",
    "язык или список через запятую: первый активен, остальные по клавише l; mo - молдавский. "
    "Для файлов язык выбирается из списка сам (по умолчанию %(default)s)":
        "language or comma-separated list: the first is active, key l selects the others; mo is Moldovan. "
        "For files the language is picked from the list automatically (default: %(default)s)",
    "дописывать распознанный текст в файл": "append the recognized text to a file",
    "без интерфейса, фразы в stdout (для конвейеров)": "no interface, phrases go to stdout (for pipelines)",
    "для файлов: показывать время фрагментов": "for files: show fragment times",
    "показать устройства записи": "list recording devices",
    "микрофон: имя или его часть (по умолчанию системный; список: ./mic.py --list)":
        "microphone: its name or a part of it (default: the system one; list: ./mic.py --list)",
    "дБ": "dB",
    "усиление микрофона, от -{n} до {n}; на ходу - клавиши 9 и 0 (по умолчанию %(default)s)":
        "microphone gain, from -{n} to {n}; keys 9 and 0 change it at run time (default: %(default)s)",
    "потоки распознавания (по умолчанию %(default)s)": "recognition threads (default: %(default)s)",
    "адрес LLM: llama-server или совместимый с OpenAI (по умолчанию %(default)s)":
        "LLM address: llama-server or OpenAI-compatible (default: %(default)s)",
    "каталог TinyASR": "TinyASR directory",
    "каталог Piper": "Piper directory",
    "каталог Supertonic": "Supertonic directory",
    "язык речи или список: первый активен, остальные по клавише l (по умолчанию %(default)s)":
        "speech language or list: the first is active, key l selects the others (default: %(default)s)",
    "язык перевода или список: первый активен, остальные по клавише t (по умолчанию %(default)s)":
        "translation language or list: the first is active, key t selects the others (default: %(default)s)",
    "дописывать фразы и переводы в файл": "append phrases and translations to a file",
    "без интерфейса, пары фраз в stdout": "no interface, phrase pairs go to stdout",
    "язык ответов или список: первый активен, остальные по клавише t (по умолчанию как у речи)":
        "answer language or list: the first is active, key t selects the others (default: same as speech)",
    "кто собеседник и как себя ведёт (по умолчанию: %(default)s)":
        "who the LLM is and how it behaves (default: %(default)s)",
    "креативность: 0 строго, 10 творчески (по умолчанию как настроен сервер)":
        "creativity: 0 strict, 10 creative (default: as the server is configured)",
    "температура (по умолчанию как настроен сервер)": "temperature (default: as the server is configured)",
    "предел длины ответа (по умолчанию %(default)s)": "answer length limit (default: %(default)s)",
    "сколько секунд ждать продолжения после законченной фразы (по умолчанию %(default)s)":
        "how many seconds to wait for more after a finished phrase (default: %(default)s)",
    "дописывать разговор в файл": "append the conversation to a file",
    "движок озвучки (по умолчанию %(default)s)": "speech engine (default: %(default)s)",
    "[ЯЗЫК=]ИМЯ,...": "[LANG=]NAME,...",
    "голоса, например ru=ruslan,en=cori или, для Supertonic, F1 на все языки":
        "voices, e.g. ru=ruslan,en=cori or, for Supertonic, F1 for all languages",
    "показать голоса выбранного движка": "list the voices of the selected engine",
    "скорость речи, {a}–{b} (по умолчанию %(default)s)": "speech speed, {a}–{b} (default: %(default)s)",
    "устройство вывода: имя или его часть (по умолчанию системное; список: pactl list short sinks)":
        "output device: its name or a part of it (default: the system one; list: pactl list short sinks)",
    "вы в наушниках: не глушить микрофон во время озвучки и не ждать паузы":
        "you wear headphones: keep the microphone on while speaking and do not wait for a pause",
}


def _initial():
    """Язык из ключа --ui или настройки TINYASR_UI. Неверное значение ключа отвергнет argparse."""
    lang = config.get("TINYASR_UI").lower()
    for i, arg in enumerate(sys.argv):
        if arg == "--ui":
            lang = "".join(sys.argv[i + 1:i + 2])
        elif arg.startswith("--ui="):
            lang = arg[5:]
    return lang if lang in UI_LANGS else UI_LANGS[0]


_lang = _initial()


def ui_lang():
    """Текущий язык интерфейса."""
    return _lang


def toggle():
    """Переключает язык интерфейса."""
    global _lang
    _lang = UI_LANGS[1 - UI_LANGS.index(_lang)]


def tr(text, **values):
    """Строка на языке интерфейса; values подставляются, как в str.format."""
    if _lang == "en":
        text = EN.get(text, text)
    return text.format(**values) if values else text

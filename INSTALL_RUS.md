# Установка и настройка голосовых программ на TinyASR

[English](INSTALL_ENG.md) | **Русский**

Как развернуть программы с нуля, настроить пути и перенести их на другую машину. Как ими пользоваться: [README_RUS.md](README_RUS.md).

- [Установка](#установка)
  - [1. Системные пакеты](#1-системные-пакеты)
  - [2. STT: TinyASR](#2-stt-tinyasr)
  - [3. TTS: Piper](#3-tts-piper)
  - [4. TTS: Supertonic 3](#4-tts-supertonic-3)
  - [5. LLM: llama-server](#5-llm-llama-server)
- [Настройка путей и адреса LLM](#настройка-путей-и-адреса-llm)
- [Перенос на другую машину](#перенос-на-другую-машину)

## Установка

Команды для Ubuntu и Linux Mint. Каталоги должны располагаться так (другие места задаются
[настройками](#настройка-путей-и-адреса-llm)):

```
~/LLM/
├── tinyasr/            распознавание (STT): исходники и модели
├── tinyasr.go/         эти программы
└── TTS/
    ├── Piper/          озвучка: venv и голоса
    └── Supertonic3/    озвучка: venv и модель
```

### 1. Системные пакеты

```bash
sudo apt install git gcc cargo ffmpeg pulseaudio-utils curl
```

| Пакет | Зачем |
|---|---|
| `git`, `gcc`, `cargo` | скачать и собрать TinyASR; нужен Rust 1.85 или новее: проверьте `cargo --version` |
| `ffmpeg` | читать аудио- и видеофайлы |
| `pulseaudio-utils` | `parec`, `pacat` и `pactl`: запись, воспроизведение, список устройств; работает и с PipeWire |

Сами программы работают на системном Python 3 и дополнительных пакетов Python не требуют.

Для движков озвучки нужен [uv](https://docs.astral.sh/uv/): он сам скачает Python 3.12, не трогая системный.
Если команды `uv` нет:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. STT: TinyASR

Нужен всем программам. Модели всех языков лежат в самом репозитории, поэтому он большой: больше гигабайта.

```bash
cd ~/LLM
git clone --depth 1 https://github.com/dkaraush/tinyasr
git clone https://github.com/bwowan/tui_talk tinyasr.go
cd tinyasr.go
./build_lib.sh
```

`build_lib.sh` собирает `lib/libtinyasr.so`. Без этого файла программы не запустятся, каталог `lib` удалять нельзя.

Проверка: `./mic.py запись.mp3`.

Обновление:

```bash
cd ~/LLM/tinyasr && git pull
cd ../tinyasr.go && ./build_lib.sh
```

### 3. TTS: Piper

Нужен для озвучки по умолчанию. Быстрый, у каждого языка свои голоса.

```bash
mkdir -p ~/LLM/TTS/Piper && cd ~/LLM/TTS/Piper
uv venv --seed -p 3.12 venv
uv pip install -p venv 'piper-tts[http]==1.9.3'
```

`[http]` добавляет HTTP-сервер Piper. Этим программам он не нужен, его используют скрипты из `whisper.cpp`.

Голоса скачиваются в текущий каталог, парами `.onnx` и `.onnx.json`; нужны оба файла:

```bash
venv/bin/python -m piper.download_voices \
    ru_RU-irina-medium en_GB-alan-medium uk_UA-ukrainian_tts-medium \
    ro_RO-mihai-medium el_GR-rapunzelina-medium fr_FR-siwis-medium \
    he_IL-saspeech-medium
```

Список всех голосов: `venv/bin/python -m piper.download_voices` без параметров. Новый голос программы найдут сами.

Голос для иврита требует Piper 1.5 или новее. Обновить уже установленный Piper и добавить этот голос:

```bash
cd ~/LLM/TTS/Piper
uv pip install -p venv -U 'piper-tts[http]==1.9.3'
venv/bin/python -m piper.download_voices he_IL-saspeech-medium
```

Проверка: `./translate_voice.py --voices` в каталоге `tinyasr.go`.

### 4. TTS: Supertonic 3

Необязательный второй движок: медленнее Piper, зато десять голосов (`F1`–`F5` женские, `M1`–`M5` мужские) говорят
на всех его языках. Занимает около 550 МБ.

```bash
mkdir -p ~/LLM/TTS/Supertonic3 && cd ~/LLM/TTS/Supertonic3
uv venv --seed -p 3.12 venv
uv pip install -p venv supertonic==1.3.1
SUPERTONIC_CACHE_DIR=$PWD/model venv/bin/supertonic download
```

Проверка: `./translate_voice.py --tts supertonic --voices` в каталоге `tinyasr.go`.

### 5. LLM: llama-server

Нужен `translate.py`, `translate_voice.py` и `voice_chat.py`. Подойдёт любая модель, которая хорошо знает нужные языки:

```bash
./llama-server --port 8098 --jinja -c 32768 --reasoning off -m модель.gguf
```

`--reasoning off` отключает размышления вслух: с ними ответа пришлось бы ждать намного дольше.
Проверка: `curl http://localhost:8098/health` должен вернуть `{"status":"ok"}`.

## Настройка путей и адреса LLM

Всё, что зависит от машины, задаётся тремя способами. Ключ важнее переменной окружения, а она важнее `config.env`:

| Ключ | Переменная окружения или строка в `config.env` | Что задаёт | По умолчанию |
|---|---|---|---|
| `-u`, `--url` | `LLM_URL` | адрес LLM | `http://localhost:8098` |
| `--stt-dir` | `TINYASR_DIR` | STT: каталог TinyASR, в нём `models/` | `../tinyasr` |
| `--piper-dir` | `PIPER_DIR` | TTS: каталог Piper, в нём `venv/` и голоса | `../TTS/Piper` |
| `--supertonic-dir` | `SUPERTONIC_DIR` | TTS: каталог Supertonic, в нём `venv/` и `model/` | `../TTS/Supertonic3` |
| `--ui` | `TINYASR_UI` | язык интерфейса: `ru` или `en` | `ru` |

Удобнее всего один раз заполнить `config.env` рядом с программами:

```
# LLM address: llama-server or another server that provides /v1/chat/completions
LLM_URL=http://192.168.1.10:8098

# STT: TinyASR directory, contains models/
TINYASR_DIR=~/LLM/tinyasr

# TTS: engine directories, each contains venv/ and the voices
PIPER_DIR=~/LLM/TTS/Piper
SUPERTONIC_DIR=~/LLM/TTS/Supertonic3

# Interface language: ru or en
TINYASR_UI=ru
```

Разово можно задать ключом: `./voice_chat.py -u http://192.168.1.10:8098 --stt-dir /opt/tinyasr`.
Что получилось и откуда взято, покажет команда `python3 -m sub.config` в каталоге программ.

- Относительные пути в `config.env` и по умолчанию отсчитываются от каталога программ, в ключах и переменных — от текущего.
- Адрес LLM можно писать и с `/v1` на конце.
- В каталоге TinyASR нужно право на запись: туда при первом запуске распаковываются модели.

## Перенос на другую машину

Нужен Linux с PulseAudio или PipeWire.

1. Поставьте [системные пакеты](#1-системные-пакеты).
2. Скопируйте каталог `tinyasr.go` и впишите пути и адрес LLM в `config.env`.
3. Поставьте или скопируйте TinyASR и выполните `./build_lib.sh`. Готовый `lib/libtinyasr.so` подойдёт без сборки,
   если процессор той же архитектуры, а система не старее той, где он собран. Тогда из TinyASR достаточно каталога `models`.
4. Поставьте [Piper](#3-tts-piper) или [Supertonic](#4-tts-supertonic-3), если нужна озвучка. Голоса и модель можно
   скопировать, но `venv` создавайте на месте: он привязан к своим путям.
5. LLM может работать и на третьей машине. По умолчанию `llama-server` принимает только местные подключения; чтобы
   открыть его для сети, запустите его с `--host 0.0.0.0`. Делайте это только в доверенной сети.
6. Проверьте: `python3 -m sub.config`, затем `./mic.py` и `./translate_voice.py --voices`.

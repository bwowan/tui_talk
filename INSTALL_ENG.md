# Installing and configuring the voice programs based on TinyASR

**English** | [Русский](INSTALL_RUS.md)

How to deploy the programs from scratch, set the paths and move them to another machine. How to use them: [README_ENG.md](README_ENG.md).

- [Installation](#installation)
  - [1. System packages](#1-system-packages)
  - [2. STT: TinyASR](#2-stt-tinyasr)
  - [3. TTS: Piper](#3-tts-piper)
  - [4. TTS: Supertonic 3](#4-tts-supertonic-3)
  - [5. LLM: llama-server](#5-llm-llama-server)
- [Setting paths and the LLM address](#setting-paths-and-the-llm-address)
- [Moving to another machine](#moving-to-another-machine)

## Installation

The commands are for Ubuntu and Linux Mint. The directories should be laid out like this (other locations are set
in the [settings](#setting-paths-and-the-llm-address)):

```
~/LLM/
├── tinyasr/            recognition (STT): sources and models
├── tinyasr.go/         these programs
└── TTS/
    ├── Piper/          voice: venv and voices
    └── Supertonic3/    voice: venv and model
```

### 1. System packages

```bash
sudo apt install git gcc cargo ffmpeg pulseaudio-utils curl
```

| Package | What for |
|---|---|
| `git`, `gcc`, `cargo` | to download and build TinyASR; Rust 1.85 or newer is required: check with `cargo --version` |
| `ffmpeg` | to read audio and video files |
| `pulseaudio-utils` | `parec`, `pacat` and `pactl`: recording, playback, list of devices; works with PipeWire too |

The programs themselves run on the system Python 3 and need no additional Python packages.

The voice engines need [uv](https://docs.astral.sh/uv/): it downloads Python 3.12 by itself without touching the system one.
If there is no `uv` command:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. STT: TinyASR

Required by all programs. The models for all languages are in the repository itself, so it is large: over a gigabyte.

```bash
cd ~/LLM
git clone --depth 1 https://github.com/dkaraush/tinyasr
git clone https://github.com/bwowan/tui_talk tinyasr.go
cd tinyasr.go
./build_lib.sh
```

`build_lib.sh` builds `lib/libtinyasr.so`. The programs will not start without this file, so do not delete the `lib` directory.

Check: `./mic.py recording.mp3`.

Updating:

```bash
cd ~/LLM/tinyasr && git pull
cd ../tinyasr.go && ./build_lib.sh
```

### 3. TTS: Piper

Required for the default voice output. Fast; each language has its own voices.

```bash
mkdir -p ~/LLM/TTS/Piper && cd ~/LLM/TTS/Piper
uv venv --seed -p 3.12 venv
uv pip install -p venv 'piper-tts[http]==1.9.3'
```

`[http]` adds the Piper HTTP server. These programs do not need it; it is used by scripts from `whisper.cpp`.

Voices are downloaded to the current directory as pairs of `.onnx` and `.onnx.json`; both files are needed:

```bash
venv/bin/python -m piper.download_voices \
    ru_RU-irina-medium en_GB-alan-medium uk_UA-ukrainian_tts-medium \
    ro_RO-mihai-medium el_GR-rapunzelina-medium fr_FR-siwis-medium \
    he_IL-saspeech-medium
```

List of all voices: `venv/bin/python -m piper.download_voices` without arguments. The programs will find a new voice by themselves.

The Hebrew voice requires Piper 1.5 or newer. To update an installed Piper and add this voice:

```bash
cd ~/LLM/TTS/Piper
uv pip install -p venv -U 'piper-tts[http]==1.9.3'
venv/bin/python -m piper.download_voices he_IL-saspeech-medium
```

Check: `./translate_voice.py --voices` in the `tinyasr.go` directory.

### 4. TTS: Supertonic 3

An optional second engine: slower than Piper, but its ten voices (`F1`–`F5` female, `M1`–`M5` male) speak
all of its languages. Takes about 550 MB.

```bash
mkdir -p ~/LLM/TTS/Supertonic3 && cd ~/LLM/TTS/Supertonic3
uv venv --seed -p 3.12 venv
uv pip install -p venv supertonic==1.3.1
SUPERTONIC_CACHE_DIR=$PWD/model venv/bin/supertonic download
```

Check: `./translate_voice.py --tts supertonic --voices` in the `tinyasr.go` directory.

### 5. LLM: llama-server

Required by `translate.py`, `translate_voice.py` and `voice_chat.py`. Any model that knows the languages you need well will do:

```bash
./llama-server --port 8098 --jinja -c 32768 --reasoning off -m model.gguf
```

`--reasoning off` disables thinking out loud: with it, you would wait much longer for an answer.
Check: `curl http://localhost:8098/health` should return `{"status":"ok"}`.

## Setting paths and the LLM address

Everything that depends on the machine can be set in three ways. An option overrides an environment variable, and a variable
overrides `config.env`:

| Option | Environment variable or line in `config.env` | What it sets | Default |
|---|---|---|---|
| `-u`, `--url` | `LLM_URL` | LLM address | `http://localhost:8098` |
| `--stt-dir` | `TINYASR_DIR` | STT: TinyASR directory, contains `models/` | `../tinyasr` |
| `--piper-dir` | `PIPER_DIR` | TTS: Piper directory, contains `venv/` and the voices | `../TTS/Piper` |
| `--supertonic-dir` | `SUPERTONIC_DIR` | TTS: Supertonic directory, contains `venv/` and `model/` | `../TTS/Supertonic3` |
| `--ui` | `TINYASR_UI` | interface language: `ru` or `en` | `ru` |

The easiest way is to fill in `config.env` next to the programs once:

```
# LLM address: llama-server or another server that provides /v1/chat/completions
LLM_URL=http://192.168.1.10:8098

# STT: TinyASR directory, contains models/
TINYASR_DIR=~/LLM/tinyasr

# TTS: engine directories, each contains venv/ and the voices
PIPER_DIR=~/LLM/TTS/Piper
SUPERTONIC_DIR=~/LLM/TTS/Supertonic3

# Interface language: ru or en
TINYASR_UI=en
```

For a single run, use options: `./voice_chat.py -u http://192.168.1.10:8098 --stt-dir /opt/tinyasr`.
To see the resulting values and where they come from, run `python3 -m sub.config` in the program directory.

- Relative paths in `config.env` and in the defaults are resolved from the program directory; in options and variables, from the current one.
- The LLM address may also end with `/v1`.
- The TinyASR directory must be writable: models are unpacked there on first use.

## Moving to another machine

You need Linux with PulseAudio or PipeWire.

1. Install the [system packages](#1-system-packages).
2. Copy the `tinyasr.go` directory and enter the paths and the LLM address in `config.env`.
3. Install or copy TinyASR and run `./build_lib.sh`. The existing `lib/libtinyasr.so` will work without rebuilding
   if the processor architecture is the same and the system is not older than the one it was built on. In that case only the `models` directory of TinyASR is needed.
4. Install [Piper](#3-tts-piper) or [Supertonic](#4-tts-supertonic-3) if you need voice output. The voices and the model can be
   copied, but create the `venv` in place: it is tied to its paths.
5. The LLM can run on yet another machine. By default `llama-server` accepts only local connections; to
   open it to the network, start it with `--host 0.0.0.0`. Do this only on a trusted network.
6. Check: `python3 -m sub.config`, then `./mic.py` and `./translate_voice.py --voices`.

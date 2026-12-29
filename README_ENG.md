# Voice programs based on TinyASR

**English** | [Русский](README_RUS.md)

Speech recognition, voice translation and conversation with an LLM in the terminal. Everything runs locally, no GPU needed.

| Program | What it does |
|---|---|
| [`mic.py`](#micpy--speech-recognition) | prints speech from a microphone or from audio and video files |
| [`translate.py`](#translatepy--speech-translation) | translates microphone speech with an LLM |
| [`translate_voice.py`](#translate_voicepy--spoken-translation) | the same, and speaks the translation |
| [`voice_chat.py`](#voice_chatpy--conversation-with-an-llm) | voice conversation with an LLM |

- [Quick start](#quick-start)
- [Languages](#languages)
- [Programs, options and keys](#programs-options-and-keys)
- [Sound: devices and pauses](#sound-devices-and-pauses)
- [Installation](#installation)
- [Modules](#modules)
- [Troubleshooting](#troubleshooting)

## Quick start

If everything is already installed (`~/LLM` here and below is an example, any directory will do):

```bash
cd ~/LLM/tinyasr.go
./mic.py --list          # which microphones are available
./mic.py                 # print speech from the microphone
./mic.py recording.mp3   # recognize a file
./translate_voice.py     # translate from Russian to Moldovan aloud
./voice_chat.py          # talk to the LLM
```

Translation and conversation need `llama-server` running on `localhost:8098` (for another address use `-u` or [`config.env`](INSTALL_ENG.md#setting-paths-and-the-llm-address)).
The full list of options of any program: `-h`.

The interface is in Russian by default. To switch it to English, press `i` or start the program with `--ui en`.

## Languages

| Code | Language | Recognition | Piper | Supertonic |
|---|---|:-:|:-:|:-:|
| `ru` | Russian | ✓ | ✓ | ✓ |
| `en` | English | ✓ | ✓ | ✓ |
| `uk` | Ukrainian | ✓ | ✓ | ✓ |
| `mo` | Moldovan (same as Romanian `ro`) | ✓ | ✓ | ✓ |
| `el` | Greek | ✓ | ✓ | ✓ |
| `fr` | French | ✓ | ✓ | ✓ |
| `he` | Hebrew | ✓ | ✓, Piper 1.5 or newer | — |

- These are the languages offered by default. TinyASR knows 75 languages; others are set with the `-l` option, for example `-l de`.
- If there is no voice for a language, the translation or answer appears only as text. Only Piper has a Hebrew voice,
  see [installing Piper](INSTALL_ENG.md#3-tts-piper).
- The language of **live speech** is not detected automatically: choose it with the `-l` option and the `l` key. For **files** it is
  detected automatically.
- To add a language to all programs, add its code to `LANGS` in `sub/capture.py` and to `TARGETS` in `translate.py`.

## Programs, options and keys

The keys also work with a Russian keyboard layout. In any program the `h` key (`р`) opens a window listing all
keys, and recognition continues meanwhile; close it with the same key, `q` or `Esc`. If the window
is too tall for the terminal, it scrolls: `↑` `↓` `PgUp` `PgDn` `Home` `End`.

![Help window in voice_chat.py](images/pic_help.png)

The interface can be Russian or English: the `i` key (`ш`) switches it on the fly, the `--ui en` option sets it at startup
(`-h` will then be in English too). To always use English, set `export TINYASR_UI=en`. This does not affect the language of speech,
translation or LLM answers. In language lists (`-l`, `-t`) the first language is active at once, and a key switches to
the others. If only one language is given, the remaining default languages are added to it for switching.

### Common options

Available in all programs:

| Option | Meaning | Default |
|---|---|---|
| `-l`, `--lang` | speech language or a comma-separated list | `ru,en,uk,mo,el,fr,he` |
| `--stt-dir` | TinyASR directory | `TINYASR_DIR`, otherwise `../tinyasr` |
| `--ui` | interface language: `ru` or `en` | `ru` |
| `-d`, `--device` | microphone: its name or a part of it, for example `SC230`, see [Sound](#sound-devices-and-pauses) | system |
| `--gain` | [microphone sensitivity](#microphone-sensitivity) in dB, from -30 to 30; does not affect files | 0 |
| `-o`, `--output` | append the text to a file | — |
| `-j`, `--threads` | recognition threads | 4 in `mic.py`, 2 in the others |
| `-h`, `--help` | help | |

### `mic.py` — speech recognition

```bash
./mic.py                          # microphone
./mic.py -d SC230 -o text.txt     # another microphone, text also goes to a file
./mic.py recording.mp3 movie.mkv  # files, the language is detected automatically
./mic.py -t -l ru lecture.mp4     # with timestamps, the language is given
./mic.py -p | another_command     # without the interface
```

| Option | Meaning |
|---|---|
| `file …` | audio or video files; without them the program listens to the microphone |
| `-t`, `--times` | for files: show fragment times |
| `-p`, `--plain` | no interface: finished phrases line by line |
| `--list` | list microphones, `*` marks the system one |

Any file that ffmpeg can read will do: mp3, wav, ogg, opus, flac, m4a, wma, mp4, mkv, webm and others.

| Key | Action |
|---|---|
| `h` | help on keys |
| `i` | interface language: русский / English |
| `q` | quit, the text stays in the terminal |
| space | pause, the microphone is released |
| `l` | next language |
| `m` | next microphone |
| `9` `0` | [microphone sensitivity](#microphone-sensitivity): lower / higher |
| `c` | clear |
| `↑` `↓` `PgUp` `PgDn` `End` | scroll |

Simple example, only what depends on the machine:

```bash
./mic.py --stt-dir ~/LLM/tinyasr
```

This program needs neither the LLM nor voice output, so only the TinyASR path is given here.

Example with all options (drop what you do not need: none of them is required):

```bash
# microphone
./mic.py -l ru,en -d SC230 --gain 6 -j 4 --ui en --stt-dir ~/LLM/tinyasr -o text.txt -p

# files
./mic.py -l ru,en -t -o text.txt -j 4 --ui en --stt-dir ~/LLM/tinyasr recording.mp3 movie.mkv
```

With `-p` phrases go to stdout; remove it to use the full-screen interface. `--list` and `-h` only print information
and exit, so they are used on their own.

### `translate.py` — speech translation

```bash
./translate.py                    # from Russian to Moldovan
./translate.py -l en -t ru        # from English to Russian
./translate.py -o talk.txt        # save phrases and translations
```

| Option | Meaning | Default |
|---|---|---|
| `-t`, `--to` | translation language or a list | `mo,ru,en,uk,el,fr,he` |
| `-u`, `--url` | LLM address | `LLM_URL`, otherwise `http://localhost:8098` |
| `-p`, `--plain` | no interface: phrase and translation pairs | |

The keys `q`, space, `m`, `9` `0`, `c` and scrolling work as in `mic.py`, plus:

| Key | Action |
|---|---|
| `x` | swap the languages |
| `l` | next speech language |
| `t` | next translation language |
| `r` | retry failed translations |

Simple example, only what depends on the machine:

```bash
./translate.py -u http://192.168.1.10:8098
```

Example with all options:

```bash
./translate.py -l ru,en -t mo,en -u http://localhost:8098 -o talk.txt -p \
    -d SC230 --gain 6 -j 2 --ui en --stt-dir ~/LLM/tinyasr
```

Remove `-p` to use the full-screen interface.

### `translate_voice.py` — spoken translation

```bash
./translate_voice.py --tts supertonic --voice M2
./translate_voice.py -l fr -t ru --voice ru=ruslan --speed 1.2
./translate_voice.py --headphones
```

All options and keys of `translate.py`, plus the **voice options and keys**:

| Option | Meaning | Default |
|---|---|---|
| `--tts` | engine: `piper` (faster) or `supertonic` | `piper` |
| `--voice` | voice: `ru=ruslan,en=cori`; without a language it applies to all, for example `F1` | `*` in `--voices` |
| `--voices` | list the voices of the engine given by `--tts` | |
| `--speed` | speech speed, from 0.5 to 2 | 1.0 |
| `--speaker` | output device: its name or a part of it (list: `pactl list short sinks`) | system |
| `--piper-dir` | Piper directory | `PIPER_DIR`, otherwise `../TTS/Piper` |
| `--supertonic-dir` | Supertonic directory | `SUPERTONIC_DIR`, otherwise `../TTS/Supertonic3` |
| `--headphones` | you are wearing headphones, see [Speakers or headphones](#speakers-or-headphones) | |

| Key | Action |
|---|---|
| `s` | stop speaking |
| `v` | voice on/off |
| `+` `-` | speed (`=` works as `+`) |
| `g` `G` | next / previous voice, in a circle |
| `e` | the other engine |
| `u` | headphones mode |

Device selection, headphones mode and pauses are described in the [Sound](#sound-devices-and-pauses) section.

Simple example, only what depends on the machine:

```bash
./translate_voice.py -u http://192.168.1.10:8098 \
    --piper-dir ~/LLM/TTS/Piper --supertonic-dir ~/LLM/TTS/Supertonic3
```

Example with all options:

```bash
./translate_voice.py -l ru,en -t en,ru -u http://localhost:8098 -o talk.txt -p \
    -d SC230 --gain 6 -j 2 --ui en --stt-dir ~/LLM/tinyasr \
    --tts piper --voice ru=ruslan,en=cori --speed 1.2 --speaker SC230 --headphones \
    --piper-dir ~/LLM/TTS/Piper --supertonic-dir ~/LLM/TTS/Supertonic3
```

Remove `-p` to use the full-screen interface. `--voices` only lists the voices and exits.

### `voice_chat.py` — conversation with an LLM

You speak Russian, and the LLM answers in the language being discussed:

![Conversation in voice_chat.py: the person speaks Russian, the LLM answers in various languages](images/pic_dialog.png)

```bash
./voice_chat.py                                     # in Russian
./voice_chat.py -l ru -t en                         # you speak Russian, the LLM answers in English
./voice_chat.py --headphones                        # you can interrupt the answer by speaking
./voice_chat.py -s "You are a Romanian teacher"     # the role of the LLM
```

| Option | Meaning | Default |
|---|---|---|
| `-t`, `--to` | answer language or a list | same as speech |
| `-c`, `--creativity` | answer creativity, from 0 (strict) to 10 (creative) | as the server is configured |
| `-s`, `--system` | who the LLM is and how it behaves | a friendly companion |
| `--pause` | how many seconds to wait in case you continue | 0.5 |
| `--max-tokens` | answer length limit | 1024 |
| `--temperature` | temperature only; cannot be combined with `-c` | as the server is configured |
| `-u`, `--url` | LLM address | `LLM_URL`, otherwise `http://localhost:8098` |

The voice options and keys are the same as in `translate_voice.py`; `q`, space, `m`, `9` `0` and scrolling work as in `mic.py`. Differences:

| Key | Action |
|---|---|
| `s` | interrupt the answer: both voice and generation |
| `l` | next speech language |
| `t` | next answer language; one of the choices is "same as speech" |
| `Shift+↑` `Shift+↓` or `]` `[` | creativity, starting with the next answer |
| `n` | new conversation |
| `r` | retry the request after an error |

Simple example, only what depends on the machine:

```bash
./voice_chat.py -u http://192.168.1.10:8098 \
    --piper-dir ~/LLM/TTS/Piper --supertonic-dir ~/LLM/TTS/Supertonic3
```

Example with all options:

```bash
./voice_chat.py -l ru,en -t en,ru -u http://localhost:8098 -o talk.txt \
    -s "You are an English teacher" -c 7 --max-tokens 512 --pause 1.5 \
    -d SC230 --gain 6 -j 2 --ui en --stt-dir ~/LLM/tinyasr \
    --tts piper --voice ru=ruslan,en=cori --speed 1.2 --speaker SC230 --headphones \
    --piper-dir ~/LLM/TTS/Piper --supertonic-dir ~/LLM/TTS/Supertonic3
```

Instead of `-c 7` you can use `--temperature 0.8`; they cannot be combined. `--voices` only lists the voices and exits.

## Sound: devices and pauses

### Microphone and output

By default the system devices are used, that is, those selected in the sound settings.

| | Microphone | Output (voice) |
|---|---|---|
| Choose at startup | `-d SC230` | `--speaker SC230` |
| Change on the fly | the `m` key | no key |
| List of devices | `./mic.py --list`, `*` marks the system one | `pactl list short sinks` |
| Which one is the system device now | `pactl get-default-source` | `pactl get-default-sink` |
| If the system device changes while running | the old one stays until you press `m` or restart | the next utterance usually plays on the new one |

The name does not have to be complete: any part of the name or description will do. The microphone and the output are chosen
separately, so a headset needs both options:

```bash
./voice_chat.py -d SC230 --speaker SC230 --headphones
```

The microphone list also contains `Monitor of …` devices: this is the sound playing in the speakers. With them you can recognize
or translate videos and calls, for example `./mic.py -d "Monitor of SC230"`.

### Microphone sensitivity

The `0` key makes the microphone sound 3 dB louder, `9` makes it quieter. It takes effect at once and does not interrupt the phrase.
The current value is shown in the top line; the initial one is set with an option: `--gain 6` (+6 dB is twice as loud).

- Use the level meter as a guide: it should move noticeably when you speak but not turn red. Red means the sound
  is at its limit and may be distorted.
- Only the sound inside the program changes; the system microphone volume stays the same.
- Noise is amplified together with speech. If the sound is already distorted in the microphone itself, the `9` key will not help: lower
  the system volume, for example `pactl set-source-volume @DEFAULT_SOURCE@ 70%`.

### Speakers or headphones

| | Speakers (default) | Headphones (`--headphones`, the `u` key) |
|---|---|---|
| When speaking starts | after 0.8 s of silence | at once |
| Microphone while speaking | muted, otherwise the program would hear itself | on |
| Interrupting the answer in `voice_chat.py` | the `s` key | by speaking or with the `s` key |

### How the end of a phrase is detected

Speech is told from silence by Silero VAD, which is built into TinyASR; there is no need to install it separately. After you stop
speaking, the phrase ends:

| Language | After how many seconds of silence |
|---|---|
| `ru`, `en`, `uk` | 0.48 if the model decides that the thought is complete, otherwise 3 |
| `mo`, `el`, `fr`, `he` | 1.6 |

A phrase may also end earlier if you have already started the next one. These values are set in TinyASR itself and cannot be changed
with options.

After the end of a phrase `voice_chat.py` waits another `--pause` seconds (0.5) and only then answers. If the LLM interrupts you,
increase the pause: `--pause 1.5`. For the languages in the second row it can be reduced: `--pause 0.1`.

## Installation

Installing from scratch, setting paths and the LLM address, moving to another machine: [INSTALL_ENG.md](INSTALL_ENG.md).

In short: system packages, TinyASR (recognition), Piper or Supertonic (voice output, optional), `llama-server` (for
translation and conversation). Paths and the LLM address are set in `config.env`.

### Example `config.env`

To avoid typing the paths and the LLM address in every command, enter them once in `config.env` next to the programs:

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

After that `./voice_chat.py` is enough. Lines you do not need can be removed or commented out with `#`: the defaults
will apply. More: [settings](INSTALL_ENG.md#setting-paths-and-the-llm-address).

## Modules

The programs are in the root of the directory, the supporting modules are in `sub/`.

| File | Purpose |
|---|---|
| `mic.py`, `translate.py`, `translate_voice.py`, `voice_chat.py` | the programs |
| `sub/tinyasr_lib.py` | calling TinyASR from Python: models, live recognition, files, language detection |
| `sub/capture.py` | microphone recording and live recognition in a separate thread, languages, sound devices |
| `sub/screen.py` | full-screen interface: status line, line wrapping, scrolling, keys, help window |
| `config.env` | settings of this machine |
| `sub/config.py` | looking up settings: option, environment, `config.env`, default |
| `sub/i18n.py` | interface language and English translations of all strings |
| `sub/llm.py` | request to llama-server with the answer received in parts |
| `sub/speech.py` | voice output: engines, voices, queue, interruption |
| `sub/worker.py` | common part of the synthesis processes and a description of the protocol used with them |
| `sub/piper_worker.py`, `sub/supertonic_worker.py` | synthesis processes, run in the venv of their engines |
| `build_lib.sh` | builds `lib/libtinyasr.so` |
| `lib/` | the built library, required |
| `__pycache__/`, `sub/__pycache__/` | Python cache, can be deleted |

What uses what (modules are from `sub/`):

```
mic.py              capture, screen, tinyasr_lib
translate.py        capture, screen, tinyasr_lib, llm
translate_voice.py  translate, speech
voice_chat.py       capture, screen, tinyasr_lib, llm, speech
speech.py           capture, tinyasr_lib; starts piper_worker.py and supertonic_worker.py
capture.py          tinyasr_lib -> lib/libtinyasr.so
```

The path of sound in `voice_chat.py`:

```
microphone -> parec -> TinyASR -> llama-server -> Piper or Supertonic -> pacat -> speakers
```

Implementation details are in the file headers (in Russian).

## Troubleshooting

Messages are given as they appear in the English interface.

| What you see | What to do |
|---|---|
| The level meter does not move | the wrong microphone is selected: the `m` key or `-d`, list: `./mic.py --list` |
| Quiet speech is not heard | increase the [sensitivity](#microphone-sensitivity): the `0` key or `--gain 9` |
| Meaningless text on the screen | the wrong language is on: the `l` key |
| `…/lib/libtinyasr.so is missing` | run `./build_lib.sh` |
| `Model file is missing` | the TinyASR directory has no `models` or files are missing from it, see [installing TinyASR](INSTALL_ENG.md#2-stt-tinyasr) |
| `Connection refused` | `llama-server` is not running or has another address (`-u` or `LLM_URL`); then press `r` |
| `TinyASR not found` | check the path: `python3 -m sub.config` |
| `Piper not found` or `Supertonic not found` | wrong path (`python3 -m sub.config`), the engine is not installed or there are no voices, see [installation](INSTALL_ENG.md#3-tts-piper) |
| `the speech synthesizer exited` | the venv of the engine is broken (happens after a system upgrade): delete its `venv` directory and create it again |
| `no voice for …` | there is no voice for this language: download a Piper voice or press `e` |
| The voice is not heard or plays on the wrong device | check `pactl get-default-sink` or set the output: `--speaker`; the voice may have been turned off with the `v` key |
| The program translates itself | headphones mode is on but the sound goes to the speakers: the `u` key |
| The LLM answers before you finish | increase the pause: `--pause 1.5`, see [end of a phrase](#how-the-end-of-a-phrase-is-detected) |
| Hebrew reads backwards | the terminal does not support right-to-left text; the text in the `-o` file is correct |

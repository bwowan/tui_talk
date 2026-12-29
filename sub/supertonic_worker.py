"""
supertonic_worker.py — процесс синтеза речи движком Supertonic 3.

Вручную не запускается: его запускает speech.py питоном из venv в каталоге движка (SUPERTONIC_DIR).
Протокол обмена описан в worker.py. (Для ручного запуска есть supertonic.sh в каталоге Supertonic3.)

Поля задания:
    model   каталог модели
    voice   голос: F1–F5 (женские) или M1–M5 (мужские)
    lang    код языка, например ru
    speed   скорость: 1.0 — обычная, 2.0 — вдвое быстрее
    text    что произнести
"""
from worker import serve  # первым: перехватывает stdout, см. worker.py

import re

import numpy as np
from supertonic import TTS

SHORT = 40  # предложения короче стольких символов произносятся вместе с соседними
BASE_SPEED = 1.05  # скорость, которую сам Supertonic считает обычной
THREADS = 4  # остальные ядра нужны распознаванию и LLM

tts = None  # модель загружается при первом задании
styles = {}  # имя голоса -> загруженный голос


def pieces(text):
    """Делит текст на предложения: первое звучит, пока синтезируются следующие."""
    res = []
    for s in re.split(r"(?<=[.!?;…])\s+", " ".join(text.split())):
        if res and (len(res[-1]) < SHORT or len(s) < SHORT):
            res[-1] += " " + s
        else:
            res.append(s)
    return res


def synth(job):
    global tts
    if tts is None:
        tts = TTS(model_dir=job["model"], auto_download=False, intra_op_num_threads=THREADS)
    name = job["voice"]
    if name not in styles:
        styles[name] = tts.get_voice_style(voice_name=name)
    if not job["text"].strip():
        return
    for s in pieces(job["text"]):
        wav, _ = tts.synthesize(s, voice_style=styles[name], lang=job["lang"], speed=BASE_SPEED * job["speed"])
        samples = np.clip(np.asarray(wav).reshape(-1), -1, 1) * 32767  # float -1..1 -> 16 бит
        yield int(tts.sample_rate), samples.astype("<i2").tobytes()


serve(synth)

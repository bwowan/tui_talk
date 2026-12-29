"""
piper_worker.py — процесс синтеза речи движком Piper.

Вручную не запускается: его запускает speech.py питоном из venv в каталоге движка (PIPER_DIR).
Протокол обмена описан в worker.py.

Поля задания:
    model   путь к голосу (.onnx; рядом должен лежать .onnx.json)
    scale   растяжение по времени: 1.0 — обычная скорость, 0.5 — вдвое быстрее
    text    что произнести
"""
from worker import serve  # первым: перехватывает stdout, см. worker.py

from piper import PiperVoice, SynthesisConfig

voices = {}  # путь -> загруженный голос


def prepare(voice, text):
    """Приводит текст к буквам, которые знает голос.

    Большинство голосов получают фонемы от espeak, им подходит любой текст. Но украинский
    читает буквы напрямую и знает только строчные: остальное Piper молча пропускает,
    и «Привіт» звучало бы как «ривіт».
    """
    if voice.config.phoneme_type.value != "text" or "А" in voice.config.phoneme_id_map:
        return text
    text = text.lower().replace("…", "...").replace("–", "—")
    return text.replace("\u2019", "'").replace("\u02bc", "'")  # типографские апострофы


def synth(job):
    path = job["model"]
    if path not in voices:
        voices[path] = PiperVoice.load(path)
    voice = voices[path]
    if job["text"].strip():
        for chunk in voice.synthesize(prepare(voice, job["text"]), SynthesisConfig(length_scale=job["scale"])):
            yield chunk.sample_rate, chunk.audio_int16_bytes


serve(synth)

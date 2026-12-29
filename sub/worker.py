"""
worker.py — общая часть процессов синтеза речи piper_worker.py и supertonic_worker.py.

Зачем отдельные процессы: Piper и Supertonic установлены каждый в своё окружение (venv)
со своими библиотеками, а программы этого каталога работают на системном Python. Кроме того,
процесс держит модель в памяти, и каждая следующая фраза звучит без загрузки.

Протокол (вторая сторона — Voice._synth в speech.py)
    stdin   одна строка JSON на задание: поля движка (см. метод job в speech.py) и "text".
            Пустой text — только загрузить голос заранее.
    stdout  на каждый кусок звука: строка JSON {"rate": Гц, "bytes": n} и сразу n байт звука
            (s16le, моно); в конце задания строка {"end": true, "error": null или текст}.
    Процесс завершается, когда закрывается stdin.

Импортировать этот модуль нужно первым, до библиотек синтеза: он забирает stdout себе,
чтобы их случайные сообщения не попали в поток звука (они уйдут в stderr).
"""
import json
import os
import sys

_out = os.fdopen(os.dup(1), "wb")  # настоящий stdout — только для протокола
os.dup2(2, 1)  # всё, что печатают библиотеки, идёт в stderr


def _send(head, data=b""):
    _out.write(json.dumps(head).encode() + b"\n" + data)
    _out.flush()


def serve(synth):
    """Выполняет задания до закрытия stdin. synth(job) выдаёт куски (частота, байты s16le)."""
    for line in sys.stdin:
        error = None
        try:
            for rate, pcm in synth(json.loads(line)):
                _send({"rate": rate, "bytes": len(pcm)}, pcm)
        except Exception as e:  # сбой на одной фразе не должен останавливать процесс
            error = str(e) or repr(e)
        _send({"end": True, "error": error})

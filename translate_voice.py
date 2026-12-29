#!/usr/bin/env python3
"""
translate_voice.py — то же, что translate.py, но перевод ещё и произносится вслух.

Примеры
    ./translate_voice.py                                с русского на молдавский, голос Piper
    ./translate_voice.py -l fr -t ru --voice ru=ruslan  другой голос для русского
    ./translate_voice.py --tts supertonic --voice M2    движок Supertonic
    ./translate_voice.py --headphones                   вы в наушниках: можно говорить одновременно
    ./translate_voice.py --voices                       какие голоса установлены

Клавиши: все клавиши translate.py и ещё
    s прервать озвучку   v голос вкл/выкл   + - скорость   g G следующий / предыдущий голос
    e движок Piper/Supertonic   u режим наушников

С колонками озвучка ждёт, пока вы замолчите, а микрофон на это время глушится, иначе
программа переводила бы сама себя. Подробнее — в sub/speech.py.

Весь код — в translate.py (перевод и экран) и sub/speech.py (озвучка), здесь они соединяются.
"""
import sys

from sub.i18n import tr
from sub.speech import add_tts_args, choose_tts, make_voice
from translate import make_parser, run


def main():
    ap = make_parser(tr("Слушает микрофон, переводит речь локальной LLM и произносит перевод."))
    add_tts_args(ap)
    args = ap.parse_args()
    tts, wanted = choose_tts(ap, args)
    # Говорим на языке перевода; он может смениться на ходу, поэтому передаём функцию, а не значение
    return run(ap, args, lambda engine: make_voice(args, engine, tts, wanted, lambda: engine.target))


if __name__ == "__main__":
    sys.exit(main())

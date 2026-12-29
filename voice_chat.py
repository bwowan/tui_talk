#!/usr/bin/env python3
"""
voice_chat.py — голосовой разговор с локальной LLM.

Речь распознаёт TinyASR, отвечает llama-server, ответ печатается и произносится вслух.

Примеры
    ./voice_chat.py                                     разговор на русском, голос Piper
    ./voice_chat.py -l ru -t en                         вы говорите по-русски, LLM отвечает по-английски
    ./voice_chat.py -c 8                                ответы поживее (0 — строго, 10 — творчески)
    ./voice_chat.py --tts supertonic --voice M2         голос Supertonic
    ./voice_chat.py --headphones                        в наушниках: ответ можно перебить голосом
    ./voice_chat.py -s "Ты учитель румынского языка"    роль собеседника
    ./voice_chat.py -o разговор.txt                     сохранять разговор в файл
    ./voice_chat.py --pause 1.5                         дольше ждать, не продолжите ли вы

Нужен запущенный llama-server; другой адрес задаётся параметром -u (по умолчанию см. sub/llm.py).

Клавиши
    q выход   пробел пауза   s прервать ответ   n новый разговор   r повторить после ошибки
    l язык речи   t язык ответа (по кругу; один из вариантов — тот же, что у речи)
    Shift+↑ Shift+↓ (или ] [) креативность ответов, со следующего ответа
    v голос вкл/выкл   + - скорость   g G следующий / предыдущий голос
    e движок   u наушники   m микрофон   9 0 чувствительность микрофона   ↑↓ прокрутка
    h справка   i язык интерфейса (русский / English)

Как идёт разговор
    1. Engine (sub/capture.py) отдаёт готовые фразы. Они копятся в черновике реплики.
    2. Когда вы замолчали на --pause секунд, реплика уходит в LLM (Chat).
    3. Ответ печатается по мере генерации и по предложениям уходит в озвучку (sub/speech.py),
       поэтому голос начинается раньше, чем ответ дописан.
    4. Если вы продолжили говорить до начала озвучки, ответ отменяется и готовится заново
       на всю реплику целиком. Если перебили звучащий ответ (в наушниках), он обрывается.
"""
import argparse
import curses
import locale
import queue
import re
import socket
import sys
import threading
import time

from sub.capture import (LANGS, add_capture_args, lang_name, make_engine, next_item, open_output, parse_langs,
                         with_defaults)
from sub.i18n import tr
from sub.llm import add_url_arg, stream_chat
from sub.screen import Screen
from sub.speech import add_tts_args, choose_tts, make_voice
from sub.tinyasr_lib import join_words

PERSONA = "Ты дружелюбный и толковый собеседник."  # заменяется параметром -s
RULES = """Вы разговариваете голосом: сообщения собеседника распознаны из речи, а твой ответ будет прочитан вслух.
{language}{style}
Говори коротко и естественно, обычно одно-три предложения; подробно — только если просят.
Пиши сплошным текстом: без разметки, списков, эмодзи, ссылок и пояснений в скобках.
В распознанном тексте бывают ошибки: догадывайся о смысле, а если непонятно — переспроси.
Сегодня {date}."""  # добавляется к любой роли

SAME_LANG = "Отвечай на языке: {reply}."
OTHER_LANG = """Собеседник говорит на языке: {spoken}. Ты всегда отвечаешь только на языке: {reply}.
Не переходи на язык собеседника, даже если раньше в разговоре отвечал на нём, и не переводи свой ответ."""

# Креативность: шкала 0..CREATIVE_MAX, параметры меняются равномерно от строгих к творческим.
# Штраф за повторы слабый, а на строгом краю выключен: сильный мешает повторять нужные слова.
CREATIVE_MAX = 10
STRICT = {"temperature": 0.1, "top_p": 0.75, "top_k": 20, "repeat_penalty": 1.0}
CREATIVE = {"temperature": 1.2, "top_p": 0.98, "top_k": 100, "repeat_penalty": 1.05}
REPEAT_LAST_N = 128
# Одни числа меняют только выбор слов, поэтому на краях шкалы меняется и инструкция
STRICT_STYLE = "\nОтвечай сухо, точно и по фактам, без образов и шуток."  # от 0 до 3
CREATIVE_STYLE = "\nГовори живо и образно, с фантазией и юмором, избегай банальностей."  # от 7 до 10

HISTORY = 24000  # столько символов разговора видит модель, более старое отбрасывается


def sampling(level):
    """Параметры генерации для LLM на шкале креативности; None — как настроен сервер."""
    if level is None:
        return {}
    k = level / CREATIVE_MAX
    res = {name: round(a + (CREATIVE[name] - a) * k, 3) for name, a in STRICT.items()}
    return {**res, "top_k": round(res["top_k"]), "repeat_last_n": REPEAT_LAST_N}


def style(level):
    """Добавка к инструкции для этой креативности."""
    if level is None or 3 < level < 7:
        return ""
    return STRICT_STYLE if level <= 3 else CREATIVE_STYLE


class Message:
    """Реплика разговора. role — "user" или "assistant", как в запросе к LLM."""

    def __init__(self, role, lang, text=""):
        self.role, self.lang, self.text = role, lang, text
        self.time = time.strftime("%H:%M:%S")
        self.n = 0  # номер реплики в озвучке, у ответов
        self.done = role == "user"
        self.cancelled = False
        self.error = None


class Sentences:
    """Делит поступающий кусками текст на предложения, чтобы озвучивать их сразу."""

    MIN = 25  # более короткие отдельно не отдаём: «Да.», «т. е.», «1.»
    END = re.compile(r"[.!?…;:]+[»\"”)]*\s+|\n+")

    def __init__(self):
        self.rest = ""

    def feed(self, text):
        """Добавляет кусок и выдаёт законченные предложения."""
        self.rest += text
        start = 0
        for m in self.END.finditer(self.rest):
            if m.end() - start >= self.MIN:
                yield self.rest[start:m.end()]
                start = m.end()
        self.rest = self.rest[start:]

    def flush(self):
        """Остаток, когда текста больше не будет."""
        text, self.rest = self.rest, ""
        return text


class Chat(threading.Thread):
    """Журнал разговора и поток запросов к LLM.

    Журналом log управляет поток интерфейса; поток запросов только дописывает текст
    в тот ответ, который сейчас генерирует.
    """

    def __init__(self, url, persona, options, voice, output, target=None):
        super().__init__(daemon=True)
        self.target = target  # язык ответов; None — тот же, на котором говорит человек
        self.url, self.persona, self.options = url, persona, options
        self.creativity = None  # 0..CREATIVE_MAX; None — как настроен сервер
        self.voice, self.output = voice, output
        self.log = []
        self.reply = None  # последний ответ в журнале
        self.date = time.strftime("%Y-%m-%d")
        self._jobs, self._lock = queue.Queue(), threading.Lock()
        self._current = self._sock = None  # ответ, который генерируется, и сокет его запроса

    # --- Вызывается из интерфейса

    def ask(self, text, lang):
        """Добавляет реплику человека и запрашивает ответ."""
        self.log.append(Message("user", lang, text))
        self._answer()

    def busy(self):
        """Ответ ещё генерируется."""
        return self.reply is not None and not self.reply.done

    def unheard(self):
        """Ответ готовится, но человек его ещё не слышал (а с выключенным голосом — и не видел)."""
        if self.reply is None or self.reply.cancelled or self.voice.speaking():
            return False
        if self.voice.on:
            return self.busy() or self.voice.busy()
        return self.busy() and not self.reply.text

    def interrupt(self):
        """Обрывает ответ: и озвучку, и генерацию."""
        m = self.reply
        if m is None:
            return
        self.voice.cancel(m.n)
        if m.done:
            return
        m.cancelled = m.done = True
        with self._lock:
            if self._current is m and self._sock:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)  # поток запросов сразу выйдет из ожидания
                except OSError:
                    pass

    def take_back(self):
        """Отменяет неуслышанный ответ и возвращает реплику человека, чтобы её дополнить."""
        self.interrupt()
        self.log.remove(self.reply)
        self.reply = None
        return self.log.pop().text

    def adjust(self, step):
        """Меняет креативность следующих ответов. От настроек сервера отсчёт начинается с середины."""
        level = CREATIVE_MAX // 2 if self.creativity is None else self.creativity
        self.creativity = min(CREATIVE_MAX, max(0, level + step))

    def retry(self):
        """Повторяет запрос, если последний ответ не удался."""
        if self.reply and self.reply.error:
            self.log.remove(self.reply)
            self._answer()

    def reset(self):
        """Начинает новый разговор; прежний сохраняется в файл."""
        self.interrupt()
        self.save()
        self.log, self.reply = [], None

    def transcript(self):
        """Разговор в виде текста."""
        return "".join(f"[{m.time}] {tr('Я') if m.role == 'user' else 'LLM'}: {m.text.strip()}"
                       f"{tr(' [прервано]') if m.cancelled else ''}\n\n" for m in self.log if m.text.strip())

    def save(self):
        if self.output:
            self.output.write(self.transcript())
            self.output.flush()

    # --- Внутреннее

    def _answer(self):
        """Добавляет в журнал пустой ответ на последнюю реплику человека и ставит запрос в очередь."""
        spoken = self.log[-1].lang
        reply = self.target or spoken
        level = self.creativity
        body = {"messages": self._prompt(spoken, reply, level), **self.options, **sampling(level)}
        self.reply = m = Message("assistant", reply)
        m.n = self.voice.new()
        self.log.append(m)
        self._jobs.put((m, body))

    def _prompt(self, spoken, reply, level):
        """Сообщения для LLM: роль, правила и разговор, укороченный до HISTORY символов."""
        turns = []
        for m in self.log:
            if not m.text.strip():
                continue
            # Шаблоны моделей требуют, чтобы роли чередовались, а после прерванного или
            # неудавшегося ответа подряд идут две реплики человека: объединяем их
            if turns and turns[-1]["role"] == m.role:
                turns[-1]["content"] += "\n" + m.text.strip()
            else:
                turns.append({"role": m.role, "content": m.text.strip()})
        total = sum(len(t["content"]) for t in turns)
        if total > HISTORY:
            # Режем сразу до половины: если убирать понемногу, начало запроса менялось бы
            # на каждой реплике и сервер каждый раз разбирал бы его заново
            while total > HISTORY // 2 and len(turns) > 2:
                total -= len(turns[0]["content"]) + len(turns[1]["content"])
                del turns[:2]
        language = (SAME_LANG if spoken == reply else OTHER_LANG).format(
            spoken=lang_name(spoken), reply=lang_name(reply))
        system = self.persona + "\n\n" + RULES.format(language=language, style=style(level), date=self.date)
        return [{"role": "system", "content": system}] + turns

    def run(self):
        while True:
            m, body = self._jobs.get()
            try:
                if not m.cancelled:
                    self._current = m
                    self._generate(m, body)
            except Exception as e:  # сервер недоступен, сбой ответа или обрыв из interrupt()
                if not m.cancelled:
                    m.error = str(e) or repr(e)
            finally:
                with self._lock:
                    self._current = self._sock = None
                self.voice.finish(m.n)
                m.done = True

    def _generate(self, m, body):
        """Получает ответ, дописывая его в m.text и отдавая озвучке по предложениям."""
        sentences = Sentences()
        for text in stream_chat(self.url, body, self._set_socket):
            if m.cancelled:
                return
            m.text += text if m.text else text.lstrip()
            for s in sentences.feed(text):
                self.voice.say(m.n, m.lang, s)
        if m.cancelled:
            return
        if not m.text.strip():
            raise ValueError(tr("модель вернула пустой ответ"))
        self.voice.say(m.n, m.lang, sentences.flush())

    def _set_socket(self, sock):
        """Запоминает сокет для interrupt(); если ответ успели отменить до соединения, обрывает его."""
        with self._lock:
            self._sock = sock
            if self._current.cancelled:
                raise ConnectionAbortedError


HELP = [("", "Программа"), ("q Esc", "выход"), ("s", "прервать ответ: и голос, и генерацию"),
        ("n", "новый разговор"), ("r", "повторить запрос после ошибки"), ("l", "следующий язык речи"),
        ("t", "следующий язык ответов"),
        ("Shift+↑ ↓  ] [", "креативность ответов: больше / меньше")]  # для окна справки, см. Screen


def tui(scr, engine, chat, voice, targets, srcs, pause):
    """Полноэкранный режим. targets — языки ответа для клавиши t. Возвращается, когда запись закончена."""
    ui = Screen(scr, HELP + voice.HELP + engine.HELP)
    status, error, partial = "запуск…", None, ""
    draft, draft_lang = "", engine.lang  # реплика, которую человек ещё договаривает
    names = dict(srcs)
    # Выбранное клавишами. Engine применит это чуть позже, а на экране должно быть видно сразу.
    lang, device = engine.lang, engine.device

    while True:
        for kind, value in engine.events():
            if kind == "status":
                status = value
            elif kind == "partial":
                partial = value
                # В наушниках ответ можно перебить голосом; случайный звук короче трёх букв не считается
                if voice.headphones and voice.speaking() and re.search(r"\w{3}", partial):
                    chat.interrupt()
            elif kind == "commit":
                words, spoken_lang, _ = value
                if chat.unheard():
                    draft = chat.take_back()  # человек продолжает: отвечать надо на всё вместе
                elif voice.speaking():
                    chat.interrupt()
                draft, draft_lang = join_words(words, draft).strip(), spoken_lang
            elif kind == "error":
                error = value
            elif kind == "end" and error is None:  # с ошибкой остаёмся, чтобы её успели прочитать
                return
        if draft and not partial and not chat.busy() and time.monotonic() - engine.spoke > pause:
            chat.ask(draft, draft_lang)
            draft = ""

        ui.begin()
        if error:
            state, color = "ошибка", ui.red
        elif voice.speaking():
            state, color = "говорю", ui.cyan
        elif chat.busy() or voice.busy():
            state, color = "думаю…", ui.yellow
        else:
            state, color = status, ui.green if status == "слушаю" else ui.yellow
        microphone = names.get(device, device) or tr("микрофон по умолчанию")
        if engine.gain:
            microphone = f"{engine.gain_label()}   {microphone}"
        langs = lang if chat.target in (None, lang) else f"{lang} → {chat.target}"
        creativity = "" if chat.creativity is None else f"{tr('креативность')} {chat.creativity}/{CREATIVE_MAX}   "
        ui.head(state, color, engine.level, langs.upper(), f"{creativity}{voice.status()}   {microphone}")
        for m in chat.log:
            if m.role == "user":
                ui.block(m.time, tr("Я"), m.text)
                continue
            tail = tr(" [прервано]") if m.cancelled else "" if m.done else " …"
            for i, paragraph in enumerate((m.text + tail).split("\n")):
                ui.block("", "LLM" if i == 0 else "", paragraph, ui.green)
            if m.error:
                ui.block("", "", tr("нет ответа: {error}  (r - повторить)", error=m.error), ui.red)
            ui.gap()
        ui.block("…", tr("Я"), f"{draft} {partial}", ui.yellow)
        if error:
            ui.block("", "", error, ui.red)
        elif not ui.lines:
            ui.block("", "", tr("Говорите: после паузы LLM ответит."), ui.dim)
        ui.show(ui.KEYS)

        key = ui.key()
        if key == "q":
            chat.interrupt()
            if not engine.is_alive():
                return
            status = "завершаю…"
            engine.quit()
        elif key == " ":
            engine.pause()
        elif key == "s":  # раньше voice.ACTIONS: здесь прерывается не только голос, но и генерация
            chat.interrupt()
        elif key == "l":
            lang = next_item(engine.langs, lang)
            engine.set(lang=lang)
        elif key == "t":  # действует со следующего ответа; None — «как у речи», поэтому сам lang пропускаем
            chat.target = next_item(targets, chat.target, skip=lang)
        elif key in ("shift+up", "]"):
            chat.adjust(1)
        elif key in ("shift+down", "["):
            chat.adjust(-1)
        elif key == "m" and srcs:
            device = next_item([name for name, _ in srcs], device)
            engine.set(device=device)
        elif key in engine.GAIN_KEYS:
            engine.change_gain(engine.GAIN_KEYS[key])
        elif key == "n":
            chat.reset()
            draft, ui.scroll = "", 0
        elif key == "r":
            chat.retry()
        elif key in voice.ACTIONS:
            voice.ACTIONS[key](voice)


def main():
    ap = argparse.ArgumentParser(description=tr("Голосовой разговор с локальной LLM (llama-server)."))
    ap.add_argument("-l", "--lang", default=LANGS,
                    help=tr("язык речи или список: первый активен, остальные по клавише l (по умолчанию %(default)s)"))
    ap.add_argument("-t", "--to", default="",
                    help=tr("язык ответов или список: первый активен, остальные по клавише t (по умолчанию как у речи)"))
    ap.add_argument("-s", "--system", default=PERSONA,
                    help=tr("кто собеседник и как себя ведёт (по умолчанию: %(default)s)"))
    group = ap.add_mutually_exclusive_group()
    group.add_argument("-c", "--creativity", type=int, choices=range(CREATIVE_MAX + 1), metavar=f"0-{CREATIVE_MAX}",
                       help=tr("креативность: 0 строго, 10 творчески (по умолчанию как настроен сервер)"))
    group.add_argument("--temperature", type=float, help=tr("температура (по умолчанию как настроен сервер)"))
    ap.add_argument("--max-tokens", type=int, default=1024, help=tr("предел длины ответа (по умолчанию %(default)s)"))
    ap.add_argument("--pause", type=float, default=0.5,
                    help=tr("сколько секунд ждать продолжения после законченной фразы (по умолчанию %(default)s)"))
    ap.add_argument("-o", "--output", help=tr("дописывать разговор в файл"))
    add_url_arg(ap)
    add_capture_args(ap, threads=2)  # остальные ядра нужны LLM
    add_tts_args(ap)
    args = ap.parse_args()
    locale.setlocale(locale.LC_ALL, "")  # иначе curses не выведет кириллицу

    tts, wanted = choose_tts(ap, args)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        ap.error(tr("нужен терминал"))
    engine, srcs = make_engine(ap, args, parse_langs(args.lang))
    output = open_output(ap, args.output)
    options = {"max_tokens": args.max_tokens}
    if args.temperature is not None:
        options["temperature"] = args.temperature
    targets = parse_langs(args.to)
    voice = make_voice(args, engine, tts, wanted, lambda: chat.target or engine.lang)
    chat = Chat(args.url, args.system, options, voice, output, targets[0] if targets else None)
    chat.creativity = args.creativity
    targets = [None] + with_defaults(targets, LANGS)
    for thread in (voice, chat, engine):
        thread.start()
    try:
        curses.wrapper(tui, engine, chat, voice, targets, srcs, args.pause)
    except KeyboardInterrupt:
        chat.interrupt()
    finally:
        chat.save()
        print(chat.transcript(), end="")  # экран curses исчезает, поэтому оставляем текст в терминале
    return 0


if __name__ == "__main__":
    sys.exit(main())

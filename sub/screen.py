"""
screen.py — общий вид полноэкранного интерфейса (curses). Общий модуль, сам не запускается.

Экран всех программ устроен одинаково:

    ● слушаю              ███░░░░░░░  RU  микрофон и прочие сведения     <- head()
    ─────────────────────────────────────────────────────────────────
    22:18:56  RU  Готовый текст, перенесённый по словам                  <- block(), сколько угодно раз
              MO  Продолжение
    ─────────────────────────────────────────────────────────────────
    q выход  пробел пауза  …                                             <- show()

Кадр рисуется заново 20 раз в секунду:

    ui.begin(); ui.head(…); ui.block(…); …; ui.show(подсказки); key = ui.key()

Прокрутку (стрелки, PgUp, PgDn, End) окно справки (клавиша h) и язык интерфейса (клавиша i) Screen обрабатывает сам. Пока справка открыта,
кадры под ней рисуются как обычно, но клавиши до программы не доходят.

Используют: mic.py, translate.py, voice_chat.py.
"""
import curses
import unicodedata

from .i18n import toggle, tr

FRAME_MS = 50  # столько key() ждёт нажатия; это и есть частота обновления экрана
STAMP_WIDTH, TAG_WIDTH = 10, 4  # ширина колонок «время» и «язык / кто говорит»

# Клавиша на том же месте в русской и украинской раскладке -> латинская буква,
# чтобы не переключать раскладку ради управления.
LAYOUT = dict(zip("йцукенгшщзхъїфывапролдячсмитьі", "qwertyuiop[]]asdfghjklzxcvbnms"))


# --- Текст в колонках терминала --------------------------------------------------------------


def width(s):
    """Сколько колонок займёт строка: иероглифы занимают две, диакритические знаки — ни одной."""
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def cut(s, w):
    """Начало строки, которое помещается в w колонок."""
    n = 0
    for i, c in enumerate(s):
        n += width(c)
        if n > w:
            return s[:i]
    return s


def wrap(text, w):
    """Переносит текст по словам на строки не шире w; слишком длинное слово режет."""
    lines, cur = [], ""
    for word in text.split():
        if cur and width(cur) + 1 + width(word) <= w:
            cur += " " + word
            continue
        if cur:
            lines.append(cur)
        while width(word) > w:
            head = cut(word, w) or word[0]
            lines.append(head)
            word = word[len(head):]
        cur = word
    if cur:
        lines.append(cur)
    return lines


def flow(items, w):
    """Раскладывает короткие надписи по строкам ширины w, не разрывая их."""
    lines = [""]
    for x in items:
        if lines[-1] and width(lines[-1]) + 2 + width(x) > w:
            lines.append("")
        lines[-1] += ("  " if lines[-1] else "") + x
    return lines


def help_lines(items, w):
    """Строки справки не шире w: [(текст, это заголовок)]. items — см. Screen."""
    items = [(tr(key), tr(text)) for key, text in items]
    keys = max((width(k) for k, _ in items), default=0) + 2
    res = []
    for key, text in items:
        if not key:
            res += [("", False)] * bool(res) + [(cut(text, w), True)]
            continue
        for i, line in enumerate(wrap(text, max(10, w - keys))):
            left = key if i == 0 else ""
            res.append((left + " " * (keys - width(left)) + line, False))
    return res


# --- Экран -----------------------------------------------------------------------------------


class Screen:
    """Рисует кадр и читает клавиши.

    help — справка для клавиши h: [(клавиша, что делает)]; с пустой клавишей это заголовок раздела.
    tags=False убирает колонку языка.
    """

    KEYS = ["q выход", "h справка", "i English"]  # подсказки внизу экрана, остальные клавиши — в справке
    HELP = [("", "Экран"), ("↑ ↓ PgUp PgDn", "прокрутка"), ("End", "в конец"), ("h", "эта справка"),
            ("i", "язык интерфейса: русский / English")]  # есть всегда

    def __init__(self, scr, help, tags=True):
        self.scr = scr
        self.help = help + self.HELP
        self.help_open, self.help_top = False, 0  # открыта ли справка и её первая видимая строка
        self.text_x = STAMP_WIDTH + (TAG_WIDTH if tags else 0)
        self.scroll = 0  # на сколько строк прокручено вверх от конца
        self.lines = []  # строки кадра: (время, метка, текст, атрибут)
        self.rows = 1  # высота средней части в прошлом кадре: шаг для PgUp и PgDn
        self._peak = 0.0  # индикатор уровня опускается плавно
        curses.curs_set(0)
        curses.set_escdelay(100)  # иначе curses после Esc целую секунду ждёт продолжения
        curses.use_default_colors()
        colors = (curses.COLOR_GREEN, curses.COLOR_YELLOW, curses.COLOR_RED, curses.COLOR_CYAN)
        for i, c in enumerate(colors, 1):
            curses.init_pair(i, c, -1)
        self.green, self.yellow, self.red, self.cyan = (curses.color_pair(i) for i in range(1, 5))
        self.dim = curses.A_DIM
        scr.keypad(True)
        scr.timeout(FRAME_MS)

    def put(self, y, x, s, attr=0):
        """Печатает строку, обрезая её по краю окна."""
        h, w = self.scr.getmaxyx()
        if 0 <= y < h and x < w - 1:
            try:
                self.scr.addstr(y, x, cut(s, w - 1 - x), attr)
            except curses.error:
                pass  # окно могли уменьшить между getmaxyx и addstr

    def begin(self):
        """Начинает новый кадр."""
        self.scr.erase()
        self.lines = []

    def head(self, state, color, level, tag, info):
        """Верхняя строка: состояние, индикатор громкости, язык и сведения справа."""
        self.put(0, 0, "● " + tr(state), color | curses.A_BOLD)
        self._peak = max(level, self._peak * 0.8)
        bar = min(10, int(self._peak ** 0.5 * 12))  # корень: тихая речь тоже должна быть заметна
        self.put(0, 22, "█" * bar + "░" * (10 - bar), self.green if bar < 10 else self.red)
        self.put(0, 34, tag, self.cyan | curses.A_BOLD)
        self.put(0, 36 + width(tag), info, self.dim)

    def block(self, stamp, tag, text, attr=0):
        """Добавляет абзац; время и метка печатаются только у первой строки."""
        w = max(10, self.scr.getmaxyx()[1] - self.text_x - 1)
        for i, line in enumerate(wrap(text, w)):
            self.lines.append((stamp, tag, line, attr) if i == 0 else ("", "", line, attr))

    def gap(self):
        """Добавляет пустую строку."""
        self.lines.append(("", "", "", 0))

    def show(self, keys):
        """Выводит накопленные строки и подсказки по клавишам."""
        h, w = self.scr.getmaxyx()
        foot = flow((["[" + tr("↓ ещё {n}", n=self.scroll) + "]"] if self.scroll else []) + [tr(k) for k in keys], w - 1)
        self.rows = max(1, h - 3 - len(foot))  # 3: верхняя строка и две линии
        self.scroll = max(0, min(self.scroll, len(self.lines) - self.rows))
        end = len(self.lines) - self.scroll
        self.put(1, 0, "─" * (w - 1), self.dim)
        for y, (stamp, tag, line, attr) in enumerate(self.lines[max(0, end - self.rows):end], 2):
            self.put(y, 0, stamp, self.dim)
            self.put(y, STAMP_WIDTH, tag, self.cyan)
            self.put(y, self.text_x, line, attr)
        self.put(h - 1 - len(foot), 0, "─" * (w - 1), self.dim)
        for i, line in enumerate(foot):
            self.put(h - len(foot) + i, 0, line, self.dim)
        if self.help_open:
            self._show_help()
        self.scr.refresh()

    def _show_help(self):
        """Рисует справку в рамке посередине, поверх кадра."""
        h, w = self.scr.getmaxyx()
        title, hint = tr(" Справка "), tr(" h закрыть ")
        lines = help_lines(self.help, max(12, w - 7))  # 7: рамка, отступы и последняя колонка
        inner = max([width(text) for text, _ in lines] + [width(hint) + 24])
        rows = max(1, min(len(lines), h - 2))
        self.help_top = max(0, min(self.help_top, len(lines) - rows))
        if rows < len(lines):
            below = len(lines) - rows - self.help_top
            hint = (" " + tr("↓ ещё {n}", n=below) + " " if below else "") + tr(" ↑↓ прокрутка ") + hint
        thumb_size = max(1, rows * rows // len(lines))
        thumb_top = (rows - thumb_size) * self.help_top // max(1, len(lines) - rows)
        x, y = max(0, (w - inner - 4) // 2), max(0, (h - rows - 2) // 2)
        self.put(y, x, "┌" + title.center(inner + 2, "─") + "┐", self.cyan)
        for i, (text, is_title) in enumerate(lines[self.help_top:self.help_top + rows], y + 1):
            row = i - y - 1  # ползунок на правой рамке: какая часть справки видна
            thumb = rows < len(lines) and thumb_top <= row < thumb_top + thumb_size
            self.put(i, x, "│" + " " * (inner + 2) + ("█" if thumb else "│"), self.cyan)
            self.put(i, x + 2, text, self.cyan | curses.A_BOLD if is_title else 0)
        self.put(y + rows + 1, x, "└" + hint.center(inner + 2, "─") + "┘", self.cyan)

    def key(self):
        """Клавиша для программы (см. _read) или None. Справку и язык интерфейса переключает сама."""
        key = self._read()
        if key == "i":
            toggle()
            return None
        if self.help_open:
            if key in ("h", "q", "\n", "\r"):
                self.help_open = False
            return None
        if key == "h":
            self.help_open, self.help_top = True, 0
            return None
        return key

    def _read(self):
        """Нажатая клавиша латинской строчной буквой, "shift+g", "shift+up", "shift+down" или None.

        Esc считается за q. Регистр различается только у g: остальные клавиши работают и с Caps Lock.
        """
        try:
            k = self.scr.get_wch()
        except curses.error:
            return None  # за FRAME_MS ничего не нажали
        if isinstance(k, str):
            if k == "\x1b":
                return self._escape()
            low = LAYOUT.get(k.lower(), k.lower())
            return "shift+g" if low == "g" and k.isupper() else low
        if k in (curses.KEY_SR, curses.KEY_SF):  # так curses называет Shift со стрелками
            return "shift+up" if k == curses.KEY_SR else "shift+down"
        if self.help_open:
            page = max(1, self.scr.getmaxyx()[0] - 2)
            self.help_top += {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -page, curses.KEY_NPAGE: page,
                              curses.KEY_HOME: -self.help_top, curses.KEY_END: 1000}.get(k, 0)
            return None  # границы проверит _show_help()
        move = {curses.KEY_UP: 1, curses.KEY_DOWN: -1, curses.KEY_PPAGE: self.rows, curses.KEY_NPAGE: -self.rows,
                curses.KEY_END: -self.scroll}
        self.scroll += move.get(k, 0)  # границы проверит show()
        return None

    def _escape(self):
        """Отличает нажатие Esc от клавиши, которую curses не узнал: у той за Esc сразу идёт продолжение."""
        rest = ""
        self.scr.timeout(0)
        try:
            while True:
                rest += str(self.scr.get_wch())
        except curses.error:
            pass  # больше ничего не пришло
        finally:
            self.scr.timeout(FRAME_MS)
        return {"": "q", "[1;2A": "shift+up", "[1;2B": "shift+down"}.get(rest)

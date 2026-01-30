import sys
import os
import termios
import fcntl
import struct
import time
from dataclasses import dataclass, field
from typing import Optional, List, Callable
from enum import IntEnum

# --- defines ---

PYLO_VERSION = "0.0.1"
PYLO_TAB_STOP = 8
PYLO_QUIT_TIMES = 3


def ctrl_key(k: str) -> int:
    return ord(k) & 0x1F


class EditorKey(IntEnum):
    BACKSPACE = 127
    ARROW_LEFT = 1000
    ARROW_RIGHT = 1001
    ARROW_UP = 1002
    ARROW_DOWN = 1003
    DEL_KEY = 1004
    HOME_KEY = 1005
    END_KEY = 1006
    PAGE_UP = 1007
    PAGE_DOWN = 1008


class EditorHighlight(IntEnum):
    HL_NORMAL = 0
    HL_COMMENT = 1
    HL_MLCOMMENT = 2
    HL_KEYWORD1 = 3
    HL_KEYWORD2 = 4
    HL_STRING = 5
    HL_NUMBER = 6
    HL_MATCH = 7


HL_HIGHLIGHT_NUMBERS = 1 << 0
HL_HIGHLIGHT_STRINGS = 1 << 1


# --- data ---


@dataclass
class EditorSyntax:
    filetype: str
    filematch: List[str]
    keywords: List[str]
    singleline_comment_start: Optional[str]
    multiline_comment_start: Optional[str]
    multiline_comment_end: Optional[str]
    flags: int


@dataclass
class EditorRow:
    idx: int = 0
    size: int = 0
    render_size: int = 0
    chars: str = ""
    render: str = ""
    highlight: List[int] = field(default_factory=list)
    highlight_open_comment: bool = False


@dataclass
class EditorConfig:
    cursor_x: int = 0
    cursor_y: int = 0
    render_x: int = 0
    row_offset: int = 0
    col_offset: int = 0
    screen_rows: int = 0
    screen_cols: int = 0
    num_rows: int = 0
    rows: List["EditorRow"] = field(default_factory=list)
    dirty: int = 0
    filename: Optional[str] = None
    status_msg: str = ""
    status_msg_time: float = 0
    syntax: Optional[EditorSyntax] = None
    orig_termios: Optional[List] = None


E = EditorConfig()


# --- filetypes ---

C_HIGHLIGHT_EXTENSIONS = [".c", ".h", ".cpp"]
C_HIGHLIGHT_KEYWORDS = [
    "switch",
    "if",
    "while",
    "for",
    "break",
    "continue",
    "return",
    "else",
    "struct",
    "union",
    "typedef",
    "static",
    "enum",
    "class",
    "case",
    "int|",
    "long|",
    "double|",
    "float|",
    "char|",
    "unsigned|",
    "signed|",
    "void|",
]

HIGHLIGHT_DATABASE = [
    EditorSyntax(
        filetype="c",
        filematch=C_HIGHLIGHT_EXTENSIONS,
        keywords=C_HIGHLIGHT_KEYWORDS,
        singleline_comment_start="//",
        multiline_comment_start="/*",
        multiline_comment_end="*/",
        flags=HL_HIGHLIGHT_NUMBERS | HL_HIGHLIGHT_STRINGS,
    ),
]


# --- terminal ---


def die(s: str):
    sys.stdout.write("\x1b[2J")
    sys.stdout.write("\x1b[H")
    sys.stdout.flush()
    print(f"Error: {s}", file=sys.stderr)
    sys.exit(1)


def disable_raw_mode():
    if E.orig_termios is not None:
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSAFLUSH, E.orig_termios)


def enable_raw_mode():
    try:
        E.orig_termios = termios.tcgetattr(sys.stdin.fileno())
    except termios.error:
        die("tcgetattr")

    import atexit

    atexit.register(disable_raw_mode)

    raw = termios.tcgetattr(sys.stdin.fileno())
    raw[0] &= ~(
        termios.BRKINT | termios.ICRNL | termios.INPCK | termios.ISTRIP | termios.IXON
    )
    raw[1] &= ~(termios.OPOST)
    raw[2] |= termios.CS8
    raw[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
    raw[6][termios.VMIN] = 0
    raw[6][termios.VTIME] = 1

    try:
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSAFLUSH, raw)
    except termios.error:
        die("tcsetattr")


def editor_read_key() -> int:
    while True:
        try:
            c = sys.stdin.read(1)
            if c:
                break
        except IOError:
            pass

    if c != "\x1b":
        return ord(c)

    seq1 = sys.stdin.read(1)
    seq2 = sys.stdin.read(1)

    if not seq1 or not seq2:
        return ord("\x1b")

    match (seq1, seq2):
        case ("[", d) if d.isdigit():
            seq3 = sys.stdin.read(1)
            if seq3 == "~":
                match d:
                    case "1" | "7":
                        return EditorKey.HOME_KEY
                    case "3":
                        return EditorKey.DEL_KEY
                    case "4" | "8":
                        return EditorKey.END_KEY
                    case "5":
                        return EditorKey.PAGE_UP
                    case "6":
                        return EditorKey.PAGE_DOWN
        case ("[", "A"):
            return EditorKey.ARROW_UP
        case ("[", "B"):
            return EditorKey.ARROW_DOWN
        case ("[", "C"):
            return EditorKey.ARROW_RIGHT
        case ("[", "D"):
            return EditorKey.ARROW_LEFT
        case ("[", "H") | ("O", "H"):
            return EditorKey.HOME_KEY
        case ("[", "F") | ("O", "F"):
            return EditorKey.END_KEY

    return ord("\x1b")


def get_cursor_position() -> tuple:
    sys.stdout.write("\x1b[6n")
    sys.stdout.flush()

    buf = ""
    while True:
        c = sys.stdin.read(1)
        buf += c
        if c == "R":
            break

    if not buf.startswith("\x1b["):
        return (-1, -1)

    try:
        nums = buf[2:-1].split(";")
        rows = int(nums[0])
        cols = int(nums[1])
        return (rows, cols)
    except (ValueError, IndexError):
        return (-1, -1)


def get_window_size() -> tuple:
    try:
        size = struct.unpack(
            "hh", fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, "1234")
        )
        rows, cols = size[0], size[1]
        if rows > 0 and cols > 0:
            return (rows, cols)
    except (OSError, struct.error):
        pass

    sys.stdout.write("\x1b[999C\x1b[999B")
    sys.stdout.flush()
    return get_cursor_position()


# --- syntax highlighting ---


def is_separator(c: str) -> bool:
    return c.isspace() or c == "\0" or c in ",.()+-/*=~%<>[];"


def editor_update_syntax(row: EditorRow):
    row.highlight = [EditorHighlight.HL_NORMAL] * row.render_size

    if E.syntax is None:
        return

    keywords = E.syntax.keywords
    scs = E.syntax.singleline_comment_start
    mcs = E.syntax.multiline_comment_start
    mce = E.syntax.multiline_comment_end

    scs_len = len(scs) if scs else 0
    mcs_len = len(mcs) if mcs else 0
    mce_len = len(mce) if mce else 0

    prev_sep = True
    in_string = None
    in_comment = row.idx > 0 and E.rows[row.idx - 1].highlight_open_comment

    i = 0
    while i < row.render_size:
        c = row.render[i]
        prev_hl = row.highlight[i - 1] if i > 0 else EditorHighlight.HL_NORMAL

        if scs_len and not in_string and not in_comment:
            if row.render[i : i + scs_len] == scs:
                for j in range(i, row.render_size):
                    row.highlight[j] = EditorHighlight.HL_COMMENT
                break

        if mcs_len and mce_len and not in_string:
            if in_comment:
                row.highlight[i] = EditorHighlight.HL_MLCOMMENT
                if row.render[i : i + mce_len] == mce:
                    for j in range(i, min(i + mce_len, row.render_size)):
                        row.highlight[j] = EditorHighlight.HL_MLCOMMENT
                    i += mce_len
                    in_comment = False
                    prev_sep = True
                    continue
                else:
                    i += 1
                    continue
            elif row.render[i : i + mcs_len] == mcs:
                for j in range(i, min(i + mcs_len, row.render_size)):
                    row.highlight[j] = EditorHighlight.HL_MLCOMMENT
                i += mcs_len
                in_comment = True
                continue

        if E.syntax.flags & HL_HIGHLIGHT_STRINGS:
            if in_string:
                row.highlight[i] = EditorHighlight.HL_STRING
                if c == "\\" and i + 1 < row.render_size:
                    row.highlight[i + 1] = EditorHighlight.HL_STRING
                    i += 2
                    continue
                if c == in_string:
                    in_string = None
                i += 1
                prev_sep = True
                continue
            else:
                if c == '"' or c == "'":
                    in_string = c
                    row.highlight[i] = EditorHighlight.HL_STRING
                    i += 1
                    continue

        if E.syntax.flags & HL_HIGHLIGHT_NUMBERS:
            if (c.isdigit() and (prev_sep or prev_hl == EditorHighlight.HL_NUMBER)) or (
                c == "." and prev_hl == EditorHighlight.HL_NUMBER
            ):
                row.highlight[i] = EditorHighlight.HL_NUMBER
                i += 1
                prev_sep = False
                continue

        if prev_sep:
            found_keyword = False
            for kw in keywords:
                kw2 = kw.endswith("|")
                klen = len(kw) - 1 if kw2 else len(kw)
                kw_text = kw[:-1] if kw2 else kw

                if row.render[i : i + klen] == kw_text and (
                    i + klen >= row.render_size or is_separator(row.render[i + klen])
                ):
                    hl_type = (
                        EditorHighlight.HL_KEYWORD2
                        if kw2
                        else EditorHighlight.HL_KEYWORD1
                    )
                    for j in range(i, i + klen):
                        row.highlight[j] = hl_type
                    i += klen
                    found_keyword = True
                    break

            if found_keyword:
                prev_sep = False
                continue

        prev_sep = is_separator(c)
        i += 1

    changed = row.highlight_open_comment != in_comment
    row.highlight_open_comment = in_comment
    if changed and row.idx + 1 < E.num_rows:
        editor_update_syntax(E.rows[row.idx + 1])


def editor_syntax_to_color(hl: int) -> int:
    match hl:
        case EditorHighlight.HL_COMMENT | EditorHighlight.HL_MLCOMMENT:
            return 36  # Cyan
        case EditorHighlight.HL_KEYWORD1:
            return 33  # Yellow
        case EditorHighlight.HL_KEYWORD2:
            return 32  # Green
        case EditorHighlight.HL_STRING:
            return 35  # Magenta
        case EditorHighlight.HL_NUMBER:
            return 31  # Red
        case EditorHighlight.HL_MATCH:
            return 34  # Blue
        case _:
            return 37  # White


def editor_select_syntax_highlight():
    E.syntax = None
    if E.filename is None:
        return

    ext = os.path.splitext(E.filename)[1] if "." in E.filename else None

    for s in HIGHLIGHT_DATABASE:
        for pattern in s.filematch:
            is_ext = pattern.startswith(".")
            if (is_ext and ext and ext == pattern) or (
                not is_ext and pattern in E.filename
            ):
                E.syntax = s

                for filerow in range(E.num_rows):
                    editor_update_syntax(E.rows[filerow])

                return


# --- row operations ---


def editor_row_cx_to_rx(row: EditorRow, cursor_x: int) -> int:
    render_x = 0
    for j in range(cursor_x):
        if j < len(row.chars) and row.chars[j] == "\t":
            render_x += (PYLO_TAB_STOP - 1) - (render_x % PYLO_TAB_STOP)
        render_x += 1
    return render_x


def editor_row_rx_to_cx(row: EditorRow, render_x: int) -> int:
    current_rx = 0
    cursor_x = 0
    while cursor_x < row.size:
        if cursor_x < len(row.chars) and row.chars[cursor_x] == "\t":
            current_rx += (PYLO_TAB_STOP - 1) - (current_rx % PYLO_TAB_STOP)
        current_rx += 1

        if current_rx > render_x:
            return cursor_x
        cursor_x += 1
    return cursor_x


def editor_update_row(row: EditorRow):
    render = []
    for c in row.chars:
        if c == "\t":
            render.append(" ")
            while len(render) % PYLO_TAB_STOP != 0:
                render.append(" ")
        else:
            render.append(c)

    row.render = "".join(render)
    row.render_size = len(row.render)

    editor_update_syntax(row)


def editor_insert_row(at: int, s: str):
    if at < 0 or at > E.num_rows:
        return

    new_row = EditorRow()
    E.rows.insert(at, new_row)

    for j in range(at + 1, len(E.rows)):
        E.rows[j].idx = j

    E.rows[at].idx = at
    E.rows[at].size = len(s)
    E.rows[at].chars = s
    E.rows[at].render_size = 0
    E.rows[at].render = ""
    E.rows[at].highlight = []
    E.rows[at].highlight_open_comment = False

    editor_update_row(E.rows[at])

    E.num_rows += 1
    E.dirty += 1


def editor_del_row(at: int):
    if at < 0 or at >= E.num_rows:
        return

    E.rows.pop(at)

    for j in range(at, len(E.rows)):
        E.rows[j].idx = j

    E.num_rows -= 1
    E.dirty += 1


def editor_row_insert_char(row: EditorRow, at: int, c: str):
    if at < 0 or at > row.size:
        at = row.size

    row.chars = row.chars[:at] + c + row.chars[at:]
    row.size += 1

    editor_update_row(row)
    E.dirty += 1


def editor_row_append_string(row: EditorRow, s: str):
    row.chars += s
    row.size += len(s)

    editor_update_row(row)
    E.dirty += 1


def editor_row_del_char(row: EditorRow, at: int):
    if at < 0 or at >= row.size:
        return

    row.chars = row.chars[:at] + row.chars[at + 1 :]
    row.size -= 1

    editor_update_row(row)
    E.dirty += 1


# --- editor operations ---


def editor_insert_char(c: int):
    if E.cursor_y == E.num_rows:
        editor_insert_row(E.num_rows, "")

    editor_row_insert_char(E.rows[E.cursor_y], E.cursor_x, chr(c))
    E.cursor_x += 1


def editor_insert_newline():
    if E.cursor_x == 0:
        editor_insert_row(E.cursor_y, "")
    else:
        row = E.rows[E.cursor_y]
        editor_insert_row(E.cursor_y + 1, row.chars[E.cursor_x :])
        row = E.rows[E.cursor_y]
        row.size = E.cursor_x
        row.chars = row.chars[: E.cursor_x]
        editor_update_row(row)

    E.cursor_y += 1
    E.cursor_x = 0


def editor_del_char():
    if E.cursor_y == E.num_rows:
        return
    if E.cursor_x == 0 and E.cursor_y == 0:
        return

    row = E.rows[E.cursor_y]
    if E.cursor_x > 0:
        editor_row_del_char(row, E.cursor_x - 1)
        E.cursor_x -= 1
    else:
        E.cursor_x = E.rows[E.cursor_y - 1].size
        editor_row_append_string(E.rows[E.cursor_y - 1], row.chars)
        editor_del_row(E.cursor_y)
        E.cursor_y -= 1


# --- file i/o ---


def editor_rows_to_string() -> str:
    lines = []
    for row in E.rows:
        lines.append(row.chars)
    return "\n".join(lines)


def editor_open(filename: str):
    E.filename = filename

    editor_select_syntax_highlight()

    try:
        with open(filename, "r") as f:
            for line in f:
                line = line.rstrip("\n\r")
                editor_insert_row(E.num_rows, line)
        E.dirty = 0
    except FileNotFoundError:
        die("fopen")


def editor_save():
    if E.filename is None:
        E.filename = editor_prompt("Save as: {} (ESC to cancel)", None)
        if E.filename is None:
            editor_set_status_message("Save aborted")
            return
        editor_select_syntax_highlight()

    buf = editor_rows_to_string()

    try:
        with open(E.filename, "w") as f:
            f.write(buf)
        E.dirty = 0
        editor_set_status_message(f"{len(buf)} bytes written to disk")
    except IOError as e:
        editor_set_status_message(f"Can't save! I/O error: {e}")


# --- find ---


class FindState:
    last_match: int = -1
    direction: int = 1
    saved_hl_line: int = -1
    saved_hl: Optional[List[int]] = None


find_state = FindState()


def editor_find_callback(query: str, key: int):
    global find_state

    if find_state.saved_hl is not None:
        E.rows[find_state.saved_hl_line].highlight = find_state.saved_hl[:]
        find_state.saved_hl = None

    match key:
        case k if k in (ord("\r"), ord("\x1b")):
            find_state.last_match = -1
            find_state.direction = 1
            return
        case EditorKey.ARROW_RIGHT | EditorKey.ARROW_DOWN:
            find_state.direction = 1
        case EditorKey.ARROW_LEFT | EditorKey.ARROW_UP:
            find_state.direction = -1
        case _:
            find_state.last_match = -1
            find_state.direction = 1

    if find_state.last_match == -1:
        find_state.direction = 1

    current = find_state.last_match

    for i in range(E.num_rows):
        current += find_state.direction
        if current == -1:
            current = E.num_rows - 1
        elif current == E.num_rows:
            current = 0

        row = E.rows[current]
        match_pos = row.render.find(query)
        if match_pos != -1:
            find_state.last_match = current
            E.cursor_y = current
            E.cursor_x = editor_row_rx_to_cx(row, match_pos)
            E.row_offset = E.num_rows

            find_state.saved_hl_line = current
            find_state.saved_hl = row.highlight[:]
            for j in range(match_pos, match_pos + len(query)):
                if j < len(row.highlight):
                    row.highlight[j] = EditorHighlight.HL_MATCH
            break


def editor_find():
    saved_cx = E.cursor_x
    saved_cy = E.cursor_y
    saved_coloff = E.col_offset
    saved_rowoff = E.row_offset

    query = editor_prompt("Search: {} (Use ESC/Arrows/Enter)", editor_find_callback)

    if query is None:
        E.cursor_x = saved_cx
        E.cursor_y = saved_cy
        E.col_offset = saved_coloff
        E.row_offset = saved_rowoff


# --- append buffer ---


class AppendBuffer:
    def __init__(self):
        self.buffer = []

    def append(self, s: str):
        self.buffer.append(s)

    def get(self) -> str:
        return "".join(self.buffer)


# --- output ---


def editor_scroll():
    E.render_x = 0
    if E.cursor_y < E.num_rows:
        E.render_x = editor_row_cx_to_rx(E.rows[E.cursor_y], E.cursor_x)

    if E.cursor_y < E.row_offset:
        E.row_offset = E.cursor_y
    if E.cursor_y >= E.row_offset + E.screen_rows:
        E.row_offset = E.cursor_y - E.screen_rows + 1
    if E.render_x < E.col_offset:
        E.col_offset = E.render_x
    if E.render_x >= E.col_offset + E.screen_cols:
        E.col_offset = E.render_x - E.screen_cols + 1


def editor_draw_rows(ab: AppendBuffer):
    for y in range(E.screen_rows):
        filerow = y + E.row_offset
        if filerow >= E.num_rows:
            if E.num_rows == 0 and y == E.screen_rows // 3:
                welcome = f"Pylo editor -- version {PYLO_VERSION}"
                if len(welcome) > E.screen_cols:
                    welcome = welcome[: E.screen_cols]
                padding = (E.screen_cols - len(welcome)) // 2
                if padding:
                    ab.append("~")
                    padding -= 1
                ab.append(" " * padding)
                ab.append(welcome)
            else:
                ab.append("~")
        else:
            length = E.rows[filerow].render_size - E.col_offset
            if length < 0:
                length = 0
            if length > E.screen_cols:
                length = E.screen_cols

            if length > 0:
                c = E.rows[filerow].render[E.col_offset : E.col_offset + length]
                hl = E.rows[filerow].highlight[E.col_offset : E.col_offset + length]
                current_color = -1

                for j in range(len(c)):
                    if ord(c[j]) < 32:
                        sym = chr(ord("@") + ord(c[j])) if ord(c[j]) <= 26 else "?"
                        ab.append("\x1b[7m")
                        ab.append(sym)
                        ab.append("\x1b[m")
                        if current_color != -1:
                            ab.append(f"\x1b[{current_color}m")
                    elif hl[j] == EditorHighlight.HL_NORMAL:
                        if current_color != -1:
                            ab.append("\x1b[39m")
                            current_color = -1
                        ab.append(c[j])
                    else:
                        color = editor_syntax_to_color(hl[j])
                        if color != current_color:
                            current_color = color
                            ab.append(f"\x1b[{color}m")
                        ab.append(c[j])

                ab.append("\x1b[39m")

        ab.append("\x1b[K")
        ab.append("\r\n")


def editor_draw_status_bar(ab: AppendBuffer):
    ab.append("\x1b[7m")

    filename = E.filename if E.filename else "[No Name]"
    if len(filename) > 20:
        filename = filename[:20]

    status = f"{filename} - {E.num_rows} lines"
    if E.dirty:
        status += " (modified)"

    filetype = E.syntax.filetype if E.syntax else "plain text"
    rstatus = f"{filetype} | {E.cursor_y + 1}/{E.num_rows}"

    length = len(status)
    if length > E.screen_cols:
        length = E.screen_cols

    ab.append(status[:length])

    while length < E.screen_cols:
        if E.screen_cols - length == len(rstatus):
            ab.append(rstatus)
            break
        else:
            ab.append(" ")
            length += 1

    ab.append("\x1b[m")
    ab.append("\r\n")


def editor_draw_message_bar(ab: AppendBuffer):
    ab.append("\x1b[K")
    msglen = len(E.status_msg)
    if msglen > E.screen_cols:
        msglen = E.screen_cols
    if msglen and time.time() - E.status_msg_time < 5:
        ab.append(E.status_msg[:msglen])


def editor_refresh_screen():
    editor_scroll()

    ab = AppendBuffer()

    ab.append("\x1b[?25l")
    ab.append("\x1b[H")

    editor_draw_rows(ab)
    editor_draw_status_bar(ab)
    editor_draw_message_bar(ab)

    ab.append(
        f"\x1b[{(E.cursor_y - E.row_offset) + 1};{(E.render_x - E.col_offset) + 1}H"
    )
    ab.append("\x1b[?25h")

    sys.stdout.write(ab.get())
    sys.stdout.flush()


def editor_set_status_message(fmt: str, *args):
    E.status_msg = fmt.format(*args) if args else fmt
    E.status_msg_time = time.time()


# --- input ---


def editor_prompt(prompt: str, callback: Optional[Callable]) -> Optional[str]:
    buf = ""

    while True:
        editor_set_status_message(prompt.format(buf))
        editor_refresh_screen()

        c = editor_read_key()

        if c == EditorKey.DEL_KEY or c == ctrl_key("h") or c == EditorKey.BACKSPACE:
            if buf:
                buf = buf[:-1]
        elif c == ord("\x1b"):
            editor_set_status_message("")
            if callback:
                callback(buf, c)
            return None
        elif c == ord("\r"):
            if buf:
                editor_set_status_message("")
                if callback:
                    callback(buf, c)
                return buf
        elif c < 128 and chr(c).isprintable():
            buf += chr(c)

        if callback:
            callback(buf, c)


def editor_move_cursor(key: int):
    row = E.rows[E.cursor_y] if E.cursor_y < E.num_rows else None

    match key:
        case EditorKey.ARROW_LEFT:
            if E.cursor_x != 0:
                E.cursor_x -= 1
            elif E.cursor_y > 0:
                E.cursor_y -= 1
                E.cursor_x = E.rows[E.cursor_y].size
        case EditorKey.ARROW_RIGHT:
            if row and E.cursor_x < row.size:
                E.cursor_x += 1
            elif row and E.cursor_x == row.size:
                E.cursor_y += 1
                E.cursor_x = 0
        case EditorKey.ARROW_UP:
            if E.cursor_y != 0:
                E.cursor_y -= 1
        case EditorKey.ARROW_DOWN:
            if E.cursor_y < E.num_rows:
                E.cursor_y += 1

    row = E.rows[E.cursor_y] if E.cursor_y < E.num_rows else None
    rowlen = row.size if row else 0
    if E.cursor_x > rowlen:
        E.cursor_x = rowlen


def editor_process_keypress():
    global quit_times

    c = editor_read_key()

    match c:
        case x if x == ord("\r"):
            editor_insert_newline()

        case x if x == ctrl_key("q"):
            if E.dirty and quit_times > 0:
                editor_set_status_message(
                    f"WARNING!!! File has unsaved changes. Press Ctrl-Q {quit_times} more times to quit."
                )
                quit_times -= 1
                return
            sys.stdout.write("\x1b[2J")
            sys.stdout.write("\x1b[H")
            sys.stdout.flush()
            sys.exit(0)

        case x if x == ctrl_key("s"):
            editor_save()

        case x if x == ctrl_key("f"):
            editor_find()

        case x if x == ctrl_key("l") or x == ord("\x1b"):
            pass  # Refresh screen / Escape

        case x if x == ctrl_key("h"):
            editor_del_char()

        case EditorKey.HOME_KEY:
            E.cursor_x = 0

        case EditorKey.END_KEY:
            if E.cursor_y < E.num_rows:
                E.cursor_x = E.rows[E.cursor_y].size

        case EditorKey.BACKSPACE:
            editor_del_char()

        case EditorKey.DEL_KEY:
            editor_move_cursor(EditorKey.ARROW_RIGHT)
            editor_del_char()

        case EditorKey.PAGE_UP:
            E.cursor_y = E.row_offset
            for _ in range(E.screen_rows):
                editor_move_cursor(EditorKey.ARROW_UP)

        case EditorKey.PAGE_DOWN:
            E.cursor_y = E.row_offset + E.screen_rows - 1
            if E.cursor_y > E.num_rows:
                E.cursor_y = E.num_rows
            for _ in range(E.screen_rows):
                editor_move_cursor(EditorKey.ARROW_DOWN)

        case (
            (
                EditorKey.ARROW_UP
                | EditorKey.ARROW_DOWN
                | EditorKey.ARROW_LEFT
                | EditorKey.ARROW_RIGHT
            ) as key
        ):
            editor_move_cursor(key)

        case _:
            editor_insert_char(c)

    quit_times = PYLO_QUIT_TIMES


# --- init ---

quit_times = PYLO_QUIT_TIMES


def init_editor():
    E.cursor_x = 0
    E.cursor_y = 0
    E.render_x = 0
    E.row_offset = 0
    E.col_offset = 0
    E.num_rows = 0
    E.rows = []
    E.dirty = 0
    E.filename = None
    E.status_msg = ""
    E.status_msg_time = 0
    E.syntax = None

    size = get_window_size()
    if size == (-1, -1):
        die("getWindowSize")
    E.screen_rows = size[0] - 2
    E.screen_cols = size[1]


def main():
    enable_raw_mode()
    init_editor()

    if len(sys.argv) >= 2:
        editor_open(sys.argv[1])

    editor_set_status_message("HELP: Ctrl-S = save | Ctrl-Q = quit | Ctrl-F = find")

    while True:
        editor_refresh_screen()
        editor_process_keypress()


if __name__ == "__main__":
    main()

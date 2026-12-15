"""On-screen keyboard state machine for the joystick."""

from __future__ import annotations

from dataclasses import dataclass

from .events import Event


class Result:
    CONTINUE = "continue"
    DONE = "done"
    CANCEL = "cancel"


# 5 rows x 6 columns per page.  A space is an unused cell.
PAGES: tuple[tuple[str, ...], ...] = (
    (
        "abcdef",
        "ghijkl",
        "mnopqr",
        "stuvwx",
        "yz    ",
    ),
    (
        "ABCDEF",
        "GHIJKL",
        "MNOPQR",
        "STUVWX",
        "YZ    ",
    ),
    (
        "012345",
        "6789-_",
        ".,:;!?",
        "@#$%&*",
        "+=/\\()",
    ),
    (
        "[]{}<>",
        "'\"`~|^",
        "      ",
        "      ",
        "      ",
    ),
)

MODE_LABELS = ("abc", "ABC", "123", "#+=")
FUNC_LABELS = ("", "<", ">", "SPC", "DEL", "ESC", "OK")
ROWS = 5
COLS = 6
N_FUNCS = 7


@dataclass
class KeyboardState:
    value: str = ""
    max_len: int = 63
    mask: bool = False
    allow_empty: bool = True
    page: int = 0
    row: int = 0
    col: int = 0
    focus: str = "grid"
    func: int = 0
    message: str = ""
    cursor: int | None = None

    def __post_init__(self) -> None:
        if self.cursor is None:
            self.cursor = len(self.value)
        else:
            self.cursor = max(0, min(int(self.cursor), len(self.value)))

    def cells(self) -> tuple[str, ...]:
        return PAGES[self.page]

    def char_at(self, row: int, col: int) -> str:
        ch = self.cells()[row][col]
        return "" if ch == " " else ch

    def function_labels(self) -> tuple[str, ...]:
        labels = list(FUNC_LABELS)
        labels[0] = MODE_LABELS[self.page]
        return tuple(labels)

    def masked_value(self) -> str:
        if not self.mask:
            return self.value
        return "*" * len(self.value)

    def _add(self, ch: str) -> None:
        if len(self.value) >= self.max_len:
            self.message = f"Max {self.max_len} chars"
            return
        cursor = max(0, min(self.cursor or 0, len(self.value)))
        self.value = self.value[:cursor] + ch + self.value[cursor:]
        self.cursor = cursor + 1
        self.message = ""

    def handle(self, event: Event) -> tuple[str, str]:
        """Apply one event.  Returns (Result.*, value)."""

        if event is Event.BACK:
            return Result.CANCEL, self.value

        if self.focus == "grid":
            if event is Event.UP:
                if self.row > 0:
                    self.row -= 1
                else:
                    self.focus = "func"
                    self.func = min(self.col, N_FUNCS - 1)
            elif event is Event.DOWN:
                if self.row < ROWS - 1:
                    self.row += 1
                else:
                    self.focus = "func"
                    self.func = min(self.col, N_FUNCS - 1)
            elif event is Event.LEFT:
                if self.col > 0:
                    self.col -= 1
                elif self.row > 0:
                    self.row -= 1
                    self.col = COLS - 1
                else:
                    self.row = ROWS - 1
                    self.col = COLS - 1
            elif event is Event.RIGHT:
                if self.col < COLS - 1:
                    self.col += 1
                elif self.row < ROWS - 1:
                    self.row += 1
                    self.col = 0
                else:
                    self.row = 0
                    self.col = 0
            elif event is Event.SELECT:
                ch = self.char_at(self.row, self.col)
                if ch:
                    self._add(ch)
            return Result.CONTINUE, self.value

        # Function row.
        if event is Event.LEFT:
            self.func = (self.func - 1) % N_FUNCS
        elif event is Event.RIGHT:
            self.func = (self.func + 1) % N_FUNCS
        elif event is Event.UP:
            self.focus = "grid"
            self.row = ROWS - 1
            self.col = min(self.func, COLS - 1)
        elif event is Event.SELECT:
            if self.func == 0:
                self.page = (self.page + 1) % len(PAGES)
                self.message = ""
            elif self.func == 1:
                self.cursor = max(0, (self.cursor or 0) - 1)
            elif self.func == 2:
                self.cursor = min(len(self.value), (self.cursor or 0) + 1)
            elif self.func == 3:
                self._add(" ")
            elif self.func == 4:
                cursor = max(0, min(self.cursor or 0, len(self.value)))
                if cursor:
                    self.value = self.value[:cursor - 1] + self.value[cursor:]
                    self.cursor = cursor - 1
                self.message = ""
            elif self.func == 5:
                return Result.CANCEL, self.value
            elif self.func == 6:
                if self.value or self.allow_empty:
                    return Result.DONE, self.value
                self.message = "Type a value first"
        return Result.CONTINUE, self.value

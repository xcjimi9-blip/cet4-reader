"""Selectable options kept in the same Text document as the question stems."""
from dataclasses import dataclass

from ui import ACCENT, ACCENT_HOVER, INK, LINE, WASH, WASH_LINE, WHITE, Button, px, rounded


HOVER = "#f4f4f6"


@dataclass
class Option:
    text_index: str
    key: tuple
    letter: str
    badge: Button
    selected: bool


class OptionRows:
    def __init__(self, text, answer, can_answer):
        self.text, self.answer, self.can_answer = text, answer, can_answer
        self.ink = text.ink
        self.rows = {}
        self.hovered = self.press = self.job = None
        self.padding = int(text.cget("padx"))
        text.tag_configure("option", lmargin1=px(text, 8), lmargin2=px(text, 47),
                           rmargin=px(text, 12), spacing1=px(text, 3),
                           spacing3=px(text, 5), background=WHITE)
        text.tag_configure("option-hover", background=HOVER)
        text.tag_configure("option-selected", background=WASH)
        for tag in ("marker", "sel"):
            text.tag_raise(tag)
        text.bind("<ButtonPress-1>", self.begin, add="+")
        text.bind("<ButtonRelease-1>", self.end, add="+")
        text.bind("<Motion>", self.motion, add="+")
        text.bind("<Leave>", self.leave, add="+")
        text.bind("<Destroy>", self.destroy, add="+")

    def clear(self):
        self.rows.clear()
        self.press = self.hovered = None
        if self.ink is not None:
            self.ink.canvas.delete("option-chrome")

    def add(self, index, key, letter, selected):
        badge = LetterBadge(self.text, letter, lambda: self.select(key, letter), selected=selected)
        if self.ink is not None:
            self.ink.bind_pointer(badge)
        badge.state(("disabled",) if not self.can_answer() else ())
        badge.bind("<Enter>", lambda event: self.set_hover(self.rows.get(index)), add="+")
        badge.bind("<Leave>", self.leave, add="+")
        self.rows[index] = Option(index, key, letter, badge, selected)
        # One embedded index and two spaces preserve stored 2.1/2.2 option anchors.
        self.text.window_create("end", window=badge, padx=3)

    def complete(self, index):
        self.text.tag_add("option", index, self.line_end(index))
        self.style(self.rows[index])

    def line_end(self, index):
        return f"{index} lineend +1c"

    def style(self, row):
        index = row.text_index
        for tag in ("option-hover", "option-selected"):
            self.text.tag_remove(tag, index, self.line_end(index))
        if row.selected or row is self.hovered:
            self.text.tag_add("option-selected" if row.selected else "option-hover", index, self.line_end(index))
        row.badge.row_background = self.fill(row)
        row.badge.set_visual("selected", row.selected)
        row.badge.paint()

    def fill(self, row):
        return WASH if row.selected else HOVER if row is self.hovered else WHITE

    def set_hover(self, row):
        if row is self.hovered:
            return
        previous, self.hovered = self.hovered, row
        if previous is not None:
            self.style(previous)
        if row is not None:
            self.style(row)
        self.invalidate()

    def row_at(self, event):
        text = self.text
        x, y = event.x_root - text.winfo_rootx(), event.y_root - text.winfo_rooty()
        if not (self.padding <= x < text.winfo_width() - self.padding):
            return None
        if not (int(text.cget("pady")) <= y < text.winfo_height() - int(text.cget("pady"))):
            return None
        index = text.index(f"@{x},{y}")
        line = text.dlineinfo(index)
        if line and line[1] <= y < line[1] + line[3]:
            return self.rows.get(text.index(f"{index} linestart"))
        return None

    def begin(self, event):
        row = self.row_at(event) if self.can_answer() else None
        self.press = (row, event.x_root, event.y_root) if row is not None else None

    def end(self, event):
        press, self.press = self.press, None
        if press is None or not self.can_answer():
            return None
        row, x, y = press
        if abs(x - event.x_root) + abs(y - event.y_root) <= px(self.text, 4) and row is self.row_at(event):
            self.text.tag_remove("sel", "1.0", "end")
            self.select(row.key, row.letter)
            return "break"
        return None

    def select(self, key, letter):
        if not self.can_answer():
            return
        for row in self.rows.values():
            if row.key == key and row.selected != (row.letter == letter):
                row.selected = row.letter == letter
                self.style(row)
        self.invalidate()
        self.answer(key, letter)

    def motion(self, event):
        if self.can_answer():
            self.set_hover(self.row_at(event))

    def leave(self, event):
        self.set_hover(None)

    def invalidate(self):
        if self.ink is not None and self.job is None:
            self.job = self.text.after_idle(self.draw)

    def destroy(self, event):
        if self.job is not None:
            self.text.after_cancel(self.job)
            self.job = None

    def draw(self):
        self.job = None
        text, canvas = self.text, self.ink.canvas
        canvas.delete("option-chrome")
        pad_y = int(text.cget("pady"))
        bottom = text.winfo_height() - pad_y
        start_of_view = text.index(f"@0,{pad_y}")
        end_of_view = text.index(f"@0,{max(pad_y, bottom - 1)}")
        x1, x2 = self.padding - 1, text.winfo_width() - self.padding
        inset, radius = px(text, 2), px(text, 8)
        for index, row in self.rows.items():
            last = text.index(f"{index} lineend")
            if text.compare(last, "<", start_of_view) or text.compare(index, ">", end_of_view):
                continue
            first_line, last_line = text.dlineinfo(index), text.dlineinfo(last)
            y1 = max(pad_y, first_line[1] + inset) if first_line else pad_y
            y2 = min(bottom, last_line[1] + last_line[3] - inset) if last_line else bottom
            if y2 - y1 < 2 or x2 - x1 < 2:
                continue
            color = WASH_LINE if row.selected else LINE
            fill = self.fill(row)
            # Tk paints the selected text lines; the thin right edge and outline
            # extend the same treatment over the row without covering the words.
            canvas.create_rectangle(x2 - px(text, 9), y1 + inset, x2 - 1, y2 - inset,
                                    fill=fill, outline="", tags="option-chrome")
            rounded(canvas, x1, y1, x2, y2, radius if first_line and last_line else 0,
                    fill="", outline=color, tags="option-chrome")
        canvas.tag_lower("option-chrome")


class LetterBadge(Button):
    def __init__(self, parent, letter, command, *, selected):
        self.row_background = WHITE
        super().__init__(parent, letter, command, kind="ghost", selected=selected,
                         tooltip=f"选项 {letter}")

    def measure(self):
        self.configure(width=px(self, 27), height=px(self, 30))

    def paint(self, event=None):
        self.delete("all")
        self.configure(bg=self.row_background)
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            return
        radius = px(self, 10)
        fill = ACCENT if self.selected else "#f0f0f2"
        outline = ACCENT_HOVER if self.focused and not self.disabled else ""
        self.create_oval(w / 2 - radius, h / 2 - radius, w / 2 + radius, h / 2 + radius,
                         fill=fill, outline=outline)
        self.create_text(w / 2, h / 2, text=self.title, font=self.small, fill=WHITE if self.selected else INK)

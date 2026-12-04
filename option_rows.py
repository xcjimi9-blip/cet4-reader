"""Selectable options kept in the same Text document as the question stems."""
import sys
import time
import tkinter as tk
from dataclasses import dataclass

from ink import TRANSPARENT_COLOR, make_transparent
from ui import (ACCENT, ACCENT_HOVER, BAD, BAD_WASH, BG, CHINESE, GOOD, GOOD_WASH, LINE,
                MUTED, WASH, WHITE, Button, blend, px, rounded)


HOVER = BG


@dataclass
class Option:
    text_index: str
    key: tuple
    letter: str
    badge: Button
    selected: bool
    end: str = ""
    result: str = ""
    fill: str = WHITE
    outline: str = LINE


class OptionRows:
    def __init__(self, text, answer, can_answer, lookup_enabled):
        self.text, self.answer, self.can_answer = text, answer, can_answer
        self.lookup_enabled = lookup_enabled
        self.rows = {}
        self.explanations = []
        self.hovered = self.press = self.job = None
        self.pending = None
        self.canvas = None
        if sys.platform == "win32":
            self.canvas = tk.Canvas(text, bg=TRANSPARENT_COLOR, bd=0, highlightthickness=0, takefocus=False)
            make_transparent(self.canvas)
            self.canvas.place(x=0, y=0, relwidth=1, relheight=1, bordermode="outside")
            if text.ink is not None:
                self.canvas.tk.call("lower", str(self.canvas), str(text.ink.canvas))

        self.padding = int(text.cget("padx"))
        text.tag_configure("option", lmargin1=px(text, 8), lmargin2=px(text, 47),
                           rmargin=px(text, 12), spacing1=px(text, 3), spacing2=px(text, 7),
                           spacing3=px(text, 5), background=WHITE)
        text.bind("<ButtonPress-1>", self.begin, add="+")
        text.bind("<ButtonRelease-1>", self.end, add="+")
        text.bind("<Motion>", self.motion, add="+")
        text.bind("<Leave>", self.leave, add="+")
        text.bind("<Destroy>", self.destroy, add="+")

    def clear(self):
        self.take_click()
        for row in self.rows.values():
            self.text.tag_delete(row.text_index)
        self.rows.clear()
        self.explanations.clear()
        self.press = self.hovered = None
        if self.canvas is not None:
            self.canvas.delete("all")

    def add(self, key, letter, selected, result=""):
        index = self.text.pin(self.text.end())
        badge = LetterBadge(self.text, letter, lambda: self.select(key, letter), selected=selected, result=result)
        if self.text.ink is not None:
            self.text.ink.bind_pointer(badge)
        badge.state(("disabled",) if not self.can_answer() else ())
        badge.bind("<Enter>", lambda event: self.set_hover(self.rows.get(index)), add="+")
        badge.bind("<Leave>", self.leave, add="+")
        self.rows[index] = Option(index, key, letter, badge, selected, result=result)
        # One embedded index and two spaces preserve stored 2.1/2.2 option anchors.
        self.text.window_create("end", window=badge, padx=3)
        return self.rows[index]

    def complete(self, row):
        row.end = self.text.pin(self.text.end())
        self.text.tag_add("option", row.text_index, row.end)
        self.text.tag_source(row.text_index, row.text_index, row.end)
        for tag in ("marker", "sel"):
            self.text.tag_raise(tag)
        self.style(row, animate=False)

    def add_explanation(self, start, end):
        self.explanations.append((start, self.text.pin(end)))

    def style(self, row, *, animate=True):
        target, outline = ({"correct": (GOOD_WASH, LINE), "wrong": (BAD_WASH, LINE)}.get(row.result)
                           or ((WASH, ACCENT) if row.selected else (HOVER if row is self.hovered else WHITE, LINE)))
        before, before_outline = row.fill, row.outline
        row.badge.set_visual("selected", row.selected)

        def frame(progress):
            row.fill = blend(before, target, progress)
            row.outline = blend(before_outline, outline, progress)
            row.badge.row_background = row.fill
            row.badge.paint()
            self.text.tag_configure(row.text_index, background=row.fill)
            self.invalidate()

        if animate:
            row.badge.animation.play(120, frame)
        else:
            frame(1)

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
        display = text.index(f"@{x},{y}")
        line = text.dlineinfo(display)
        index = text.source_at(display)
        if line and line[1] <= y < line[1] + line[3] and index is not None:
            return next((row for row in self.rows.values()
                         if text.compare(row.text_index, "<=", index) and text.compare(index, "<", row.end)), None)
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
            if self.pending is not None:
                self.commit_click()
            if self.lookup_enabled() and self.text.word_at(event.x, event.y):
                self.pending = row, time.monotonic(), self.text.after(520, self.commit_click)
            else:
                self.select(row.key, row.letter)
            return "break"
        return None

    def commit_click(self):
        pending = self.take_click()
        if pending is not None:
            row, when = pending
            self.select(row.key, row.letter, when)

    def take_click(self):
        self.press = None
        pending, self.pending = self.pending, None
        if pending is not None:
            row, when, job = pending
            self.text.after_cancel(job)
            return row, when
        return None

    def select(self, key, letter, when=None):
        if self.pending is not None:
            self.commit_click()
        if not self.can_answer():
            return
        for row in self.rows.values():
            if row.key == key and row.selected != (row.letter == letter):
                row.selected = row.letter == letter
                self.style(row)
        self.invalidate()
        self.answer(key, letter, when)

    def motion(self, event):
        if self.can_answer():
            self.set_hover(self.row_at(event))

    def leave(self, event):
        self.set_hover(None)

    def invalidate(self):
        if self.canvas is not None and self.job is None:
            self.job = self.text.after_idle(self.draw)

    def destroy(self, event):
        self.take_click()
        if self.job is not None:
            self.text.after_cancel(self.job)
            self.job = None

    def draw(self):
        self.job = None
        text, canvas = self.text, self.canvas
        canvas.delete("all")
        pad_y = int(text.cget("pady"))
        bottom = text.winfo_height() - pad_y
        start_of_view = text.index(f"@0,{pad_y}")
        end_of_view = text.index(f"@0,{max(pad_y, bottom - 1)}")
        x1, x2 = self.padding - 1, text.winfo_width() - self.padding
        inset, radius = px(text, 2), px(text, 10)
        for index, row in self.rows.items():
            last = text.display_index(text.index(f"{row.end}-1indices"))
            if text.compare(last, "<", start_of_view) or text.compare(index, ">", end_of_view):
                continue
            first_line, last_line = text.dlineinfo(index), text.dlineinfo(last)
            y1 = max(pad_y, first_line[1] + inset) if first_line else pad_y
            y2 = min(bottom, last_line[1] + last_line[3] - inset) if last_line else bottom
            if y2 - y1 < 2 or x2 - x1 < 2:
                continue
            # The text supplies the selectable row's background. The separate
            # overlay supplies the border and fills the remaining right inset.
            if row.fill != WHITE:
                if first_line and first_line[1] < y1:
                    canvas.create_rectangle(x1, max(pad_y, first_line[1]), x2, y1, fill=WHITE, outline="")
                if last_line and last_line[1] + last_line[3] > y2:
                    canvas.create_rectangle(x1, y2, x2, min(bottom, last_line[1] + last_line[3]),
                                            fill=WHITE, outline="")
                canvas.create_rectangle(x2 - px(text, 9), y1 + inset, x2 - 1, y2 - inset,
                                        fill=row.fill, outline="")
            rounded(canvas, x1, y1, x2, y2, radius if first_line and last_line else 0,
                    fill="", outline=row.outline, width=(px(text, 1.5) if row.outline != LINE else 1))
        for start, end in self.explanations:
            last = text.index(f"{end}-1indices")
            if text.compare(last, "<", start_of_view) or text.compare(start, ">", end_of_view):
                continue
            first_line, last_line = text.dlineinfo(start), text.dlineinfo(last)
            y1 = max(pad_y, first_line[1] + inset) if first_line else pad_y
            y2 = min(bottom, last_line[1] + last_line[3] - inset) if last_line else bottom
            if y2 - y1 > 2:
                rounded(canvas, x1, y1, x1 + px(text, 3), y2, px(text, 1.5), fill="#b2d3c5", outline="")
            if first_line and y1 + px(text, 18) < y2:
                badge_x, badge_y = x1 + px(text, 12), y1 + px(text, 3)
                rounded(canvas, badge_x, badge_y, badge_x + px(text, 37), badge_y + px(text, 17),
                        px(text, 7), fill=GOOD_WASH, outline="")
                canvas.create_text(badge_x + px(text, 18), badge_y + px(text, 8), text="解析",
                                   font=(CHINESE, 9), fill=GOOD)


class LetterBadge(Button):
    def __init__(self, parent, letter, command, *, selected, result):
        self.row_background = WHITE
        self.result = result
        super().__init__(parent, letter, command, kind="ghost", selected=selected,
                         tooltip=f"选项 {letter}")

    def measure(self):
        self.configure(width=px(self, 27), height=px(self, 30))

    def paint(self, event=None, *, transition_from=None):
        self.delete("all")
        self.configure(bg=self.row_background)
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            return
        radius = px(self, 12)
        fills = {"correct": GOOD, "wrong": BAD}
        fill = fills.get(self.result, ACCENT if self.selected else WHITE)
        outline = ACCENT_HOVER if self.focused and not self.disabled else ("" if fill != WHITE else "#d1d1d6")
        symbol = {"correct": "✓", "wrong": "✕"}.get(self.result, self.title)
        x, y = w / 2, h / 2 + (px(self, 1) if self.pressed else 0)
        self.create_oval(x - radius, y - radius, x + radius, y + radius, fill=fill, outline=outline)
        self.create_text(x, y, text=symbol, font=self.small, fill=WHITE if fill != WHITE else MUTED)

"""Selectable options kept in the same Text document as the question stems."""
import sys
import time
import tkinter as tk
from collections import OrderedDict
from dataclasses import dataclass

from PIL import ImageTk

import ui
from ink import TRANSPARENT_COLOR, make_transparent
from ui import Button, blend, button_face, px, rounded
from ui_raster import Raster, corner_photos, place_corners


DOUBLE_CLICK_WINDOW = 0.34


@dataclass
class Option:
    text_index: str
    key: tuple
    letter: str
    badge: Button
    selected: bool
    end: str = ""
    result: str = ""
    fill: str = ""
    outline: str = ""


class OptionRows:
    def __init__(self, text, answer, can_answer, lookup_enabled, focus_question):
        self.text, self.answer, self.can_answer = text, answer, can_answer
        self.lookup_enabled = lookup_enabled
        self.focus_question = focus_question
        self.rows = {}
        self.explanations = []
        self.hovered = self.pressed = self.press = self.job = None
        self.pending = None
        self.recent_click = None
        self.suppress_release = False
        self.canvas = None
        self.border_photos = OrderedDict()
        self.visible_borders = []
        if sys.platform == "win32":
            self.canvas = tk.Canvas(text, bg=TRANSPARENT_COLOR, bd=0, highlightthickness=0, takefocus=False)
            make_transparent(self.canvas)
            self.canvas.place(x=0, y=0, relwidth=1, relheight=1, bordermode="outside")
            if text.ink is not None:
                self.canvas.tk.call("lower", str(self.canvas), str(text.ink.canvas))

        self.padding = int(text.cget("padx"))
        text.tag_configure("option", lmargin1=px(text, 8), lmargin2=px(text, 47),
                           rmargin=px(text, 30), spacing1=px(text, 3), spacing2=px(text, 7),
                           spacing3=px(text, 5), background=ui.WHITE)
        text.bind("<ButtonPress-1>", self.begin, add="+")
        text.bind("<ButtonRelease-1>", self.end, add="+")
        text.bind("<Motion>", self.motion, add="+")
        text.bind("<B1-Motion>", self.motion, add="+")
        text.bind("<Leave>", self.leave, add="+")
        text.bind("<Destroy>", self.destroy, add="+")

    def clear(self):
        self.clear_recent_click()
        for row in self.rows.values():
            self.text.tag_delete(row.text_index)
        self.rows.clear()
        self.explanations.clear()
        self.press = self.hovered = self.pressed = None
        self.suppress_release = False
        if self.canvas is not None:
            self.canvas.delete("all")
        self.visible_borders.clear()

    def add(self, key, letter, selected, result="", description=""):
        index = self.text.pin(self.text.end())
        badge = LetterBadge(self.text, letter, lambda: self.select(key, letter), selected=selected, result=result,
                            question=key[1], description=description,
                            show_press=lambda pressed: self.set_pressed(self.rows[index] if pressed else None))
        if self.text.ink is not None:
            self.text.ink.bind_pointer(badge)
        badge.state(("disabled",) if not self.can_answer() else ())
        badge.bind("<Enter>", lambda event: self.set_hover(self.rows.get(index)), add="+")
        badge.bind("<Leave>", self.leave, add="+")
        badge.bind("<FocusIn>", lambda event: self.focus_question(key), add="+")
        badge.bind("<Up>", lambda event: self.focus_neighbor(key, letter, -1))
        badge.bind("<Down>", lambda event: self.focus_neighbor(key, letter, 1))
        self.rows[index] = Option(index, key, letter, badge, selected, result=result,
                                  fill=ui.WHITE, outline=ui.LINE)
        # One embedded index and two spaces preserve stored 2.1/2.2 option anchors.
        self.text.window_create("end", window=badge, padx=3)
        return self.rows[index]

    def focus_neighbor(self, key, letter, delta):
        options = [row for row in self.rows.values() if row.key == key]
        index = next(i for i, row in enumerate(options) if row.letter == letter)
        self.focus_row(options[(index + delta) % len(options)])
        return "break"

    def focus_row(self, row):
        if self.can_answer():
            self.text.scroll_animation.cancel()
            self.text.see(row.text_index)
            self.text.update_idletasks()
            row.badge.focus_set()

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
        hover_bg = ui.BG
        target, outline = (
            {"correct": (ui.GOOD_WASH, ui.LINE), "wrong": (ui.BAD_WASH, ui.LINE)}.get(row.result)
            or ((ui.WASH, ui.ACCENT) if row.selected else (hover_bg if row is self.hovered else ui.WHITE, ui.LINE))
        )
        if row is self.pressed:
            target = blend(target, ui.ACCENT, 0.12)
            outline = blend(outline, ui.ACCENT, 0.48)
            animate = False
        before = row.fill or ui.WHITE
        row.outline = outline
        row.badge.set_visual("selected", row.selected)

        def frame(progress):
            row.fill = blend(before, target, round(progress * 6) / 6)
            row.badge.row_background = row.fill
            row.badge.paint()
            self.text.tag_configure(row.text_index, background=row.fill)
            self.invalidate()

        if animate:
            row.badge.animation.play(120, frame)
        else:
            row.badge.animation.cancel()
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

    def set_pressed(self, row):
        if row is self.pressed:
            return
        previous, self.pressed = self.pressed, row
        if previous is not None:
            self.style(previous, animate=False)
        if row is not None:
            self.style(row, animate=False)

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
        if self.suppress_release:
            self.suppress_release = False
        row = self.row_at(event) if self.can_answer() else None
        self.press = (row, event.x_root, event.y_root) if row is not None else None
        self.set_pressed(row)

    def end(self, event):
        self.set_pressed(None)
        if self.suppress_release:
            self.suppress_release = False
            self.press = None
            return "break"
        press, self.press = self.press, None
        if press is None or not self.can_answer():
            return None
        row, x, y = press
        if abs(x - event.x_root) + abs(y - event.y_root) <= px(self.text, 4) and row is self.row_at(event):
            self.text.tag_remove("sel", "1.0", "end")
            prev_letter = next((r.letter for r in self.rows.values() if r.key == row.key and r.selected), "")
            now = time.monotonic()
            # Apply selection immediately with zero latency; record undo snapshot if double-click lookup may follow.
            self.clear_recent_click()
            self.select(row.key, row.letter, now)
            if self.lookup_enabled() and self.text.word_at(event.x, event.y):
                expire_job = self.text.after(int(DOUBLE_CLICK_WINDOW * 1000), self.clear_recent_click)
                self.recent_click = (row.key, prev_letter, now, getattr(event, "time", 0), expire_job)
            return "break"
        return None

    def clear_recent_click(self):
        recent, self.recent_click = self.recent_click, None
        if recent is not None:
            *_, job = recent
            try:
                self.text.after_cancel(job)
            except tk.TclError:
                pass

    def rollback_lookup_click(self, event=None):
        """Revert the immediate single-click selection when a double-click word lookup occurs."""
        self.press = None
        self.set_pressed(None)
        self.suppress_release = True
        recent, self.recent_click = self.recent_click, None
        if recent is None:
            return False
        key, prev_letter, clicked_mono, clicked_ev_time, job = recent
        try:
            self.text.after_cancel(job)
        except tk.TclError:
            pass
        ev_time = getattr(event, "time", 0) if event is not None else 0
        within_mono = (time.monotonic() - clicked_mono) <= DOUBLE_CLICK_WINDOW + 0.15
        within_ev = bool(ev_time and clicked_ev_time and 0 <= (ev_time - clicked_ev_time) <= 450)
        if not (within_mono or within_ev) or not self.can_answer():
            return False
        for row in self.rows.values():
            if row.key == key and row.selected != (row.letter == prev_letter):
                row.selected = row.letter == prev_letter
                self.style(row, animate=False)
        self.invalidate()
        self.answer(key, prev_letter)
        return True

    def commit_click(self):
        self.clear_recent_click()

    def take_click(self):
        self.press = None
        self.set_pressed(None)
        self.clear_recent_click()
        return None

    def select(self, key, letter, when=None):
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
            row = self.row_at(event)
            self.set_hover(row)
            if row is not self.pressed:
                self.set_pressed(None)

    def leave(self, event):
        self.set_hover(None)
        self.set_pressed(None)

    def invalidate(self):
        if self.canvas is not None and self.job is None:
            self.job = self.text.after_idle(self.draw)

    def destroy(self, event):
        self.clear_recent_click()
        if self.job is not None:
            self.text.after_cancel(self.job)
            self.job = None

    def draw(self):
        self.job = None
        text, canvas = self.text, self.canvas
        canvas.delete("all")
        self.visible_borders.clear()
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
            if row.fill != ui.WHITE:
                if first_line and first_line[1] < y1:
                    canvas.create_rectangle(x1, max(pad_y, first_line[1]), x2, y1, fill=ui.WHITE, outline="")
                if last_line and last_line[1] + last_line[3] > y2:
                    canvas.create_rectangle(x1, y2, x2, min(bottom, last_line[1] + last_line[3]),
                                            fill=ui.WHITE, outline="")
                canvas.create_rectangle(x2 - px(text, 28), y1 + inset, x2 - 1, y2 - inset,
                                        fill=row.fill, outline="")
            stroke = max(1, px(text, 1.5 if row.outline != ui.LINE else 0.75))
            if first_line and last_line and y2 - y1 > 4:
                self.draw_border(x1, y1, x2, y2, radius, stroke, row.outline, row.fill)
            else:
                for x in (x1 + 1, x2 - stroke):
                    canvas.create_rectangle(x, y1, x + stroke, y2, fill=row.outline, outline="")
                if first_line:
                    canvas.create_rectangle(x1 + 1, y1, x2, y1 + stroke, fill=row.outline, outline="")
                if last_line:
                    canvas.create_rectangle(x1 + 1, y2 - stroke, x2, y2, fill=row.outline, outline="")
            if row.result in ("correct", "wrong") and y2 - y1 >= px(text, 16):
                mark = "✓" if row.result == "correct" else "✕"
                mark_color = ui.GOOD if row.result == "correct" else ui.BAD
                canvas.create_text(x2 - px(text, 15), (y1 + y2) / 2, text=mark,
                                   font=(ui.CHINESE, 10, "bold"), fill=mark_color, tags="option-result")
        for start, end in self.explanations:
            last = text.index(f"{end}-1indices")
            if text.compare(last, "<", start_of_view) or text.compare(start, ">", end_of_view):
                continue
            first_line, last_line = text.dlineinfo(start), text.dlineinfo(last)
            y1 = max(pad_y, first_line[1] + inset) if first_line else pad_y
            y2 = min(bottom, last_line[1] + last_line[3] - inset) if last_line else bottom
            if y2 - y1 > 2:
                rounded(canvas, x1, y1, x1 + px(text, 3), y2, px(text, 1.5), fill=ui.EXPLANATION_BAR, outline="")
            if first_line and y1 + px(text, 18) < y2:
                badge_x, badge_y = x1 + px(text, 12), y1 + px(text, 3)
                rounded(canvas, badge_x, badge_y, badge_x + px(text, 37), badge_y + px(text, 17),
                        px(text, 7), fill=ui.GOOD_WASH, outline="")
                canvas.create_text(badge_x + px(text, 18), badge_y + px(text, 8), text="解析",
                                   font=(ui.CHINESE, 9), fill=ui.GOOD)

    def draw_border(self, x1, y1, x2, y2, radius, stroke, color, fill):
        canvas = self.canvas
        width, height = x2 - x1 + 1, y2 - y1 + 1
        tile = min(radius + stroke + 2, width // 2, height // 2)
        radius = min(radius, tile - 1)
        key = tile, radius, stroke, color, fill
        photos = self.border_photos.get(key)
        if photos is None:
            frame = Raster(2 * tile, 2 * tile)
            frame.rounded(1, 1, 2 * tile - 2, 2 * tile - 2, radius, outline=color, width=stroke)
            photos = corner_photos(canvas, frame.render(key=TRANSPARENT_COLOR, matte=fill), tile)
            self.border_photos[key] = photos
            if len(self.border_photos) > 32:
                self.border_photos.popitem(last=False)
        self.border_photos.move_to_end(key)
        self.visible_borders.append(photos)
        left, right = x1 + tile, x2 + 1 - tile
        top, bottom = y1 + tile, y2 + 1 - tile
        for bounds in ((left, y1 + 1, right, y1 + 1 + stroke), (left, y2 - stroke, right, y2),
                       (x1 + 1, top, x1 + 1 + stroke, bottom), (x2 - stroke, top, x2, bottom)):
            canvas.create_rectangle(*bounds, fill=color, outline="")
        place_corners(canvas, photos, x1, y1, x2 + 1, y2 + 1)


class LetterBadge(Button):
    def __init__(self, parent, letter, command, *, selected, result, question, description, show_press):
        self.row_background = ui.WHITE
        self.result = result
        self.question, self.description = question, description
        self.show_press = show_press
        super().__init__(parent, letter, command, kind="ghost", selected=selected,
                         tooltip=f"选项 {letter}", bg=ui.WHITE)
        self.update_accessible_name()

    def describe(self):
        state = {"correct": "正确答案", "wrong": "选错"}.get(self.result, "已选中" if self.selected else "未选中")
        return f"第 {self.question} 题，选项 {self.title}，{state}。{self.description}"

    def measure(self):
        self.configure(width=px(self, 27), height=px(self, 30))

    def press(self, event):
        if not self.disabled:
            self.show_press(True)
        return super().press(event)

    def release(self, event):
        if self.pressed:
            self.show_press(False)
        return super().release(event)

    def paint(self, event=None, *, transition_from=None):
        self.delete("all")
        self.configure(bg=self.row_background)
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            return
        radius = px(self, 12)
        fills = {"correct": ui.GOOD_SOLID, "wrong": ui.BAD_SOLID}
        fill = fills.get(self.result, ui.ACCENT if self.selected else ui.WHITE)
        is_filled = fill != ui.WHITE
        outline = ui.ACCENT_TEXT if self.focused and not self.disabled else ("" if is_filled else ui.BADGE_OUTLINE)
        x, y = w / 2, h / 2 + (px(self, 1) if self.pressed else 0)
        diameter = radius * 2 + 2
        ring = max(1, px(self, 1.5)) if self.focused and not self.disabled else 0
        self.badge_photo = ImageTk.PhotoImage(
            button_face(diameter, diameter, radius, fill, outline, self.row_background, ring), master=self)
        self.create_image(x, y, image=self.badge_photo)
        # Keep option letter A/B/C/D visible after submission; check/cross is shown at row trailing edge.
        self.create_text(x, y, text=self.title, font=self.small, fill="#ffffff" if is_filled else ui.MUTED)

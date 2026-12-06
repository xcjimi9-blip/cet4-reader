from dataclasses import dataclass
from itertools import count
import tkinter as tk
from tkinter import font

from core import WORD
import ui
from ui import Animation, animations_enabled, px, tk_points


INLINE = "inline-translation"


@dataclass(frozen=True)
class Segment:
    key: str
    start: str
    end: str
    english: str
    chinese: str


class StudyText(tk.Text):
    def __init__(self, parent, *, family, size, translation_size, article=False):
        title_size = tk_points(parent, max(18, size), pixels=article)
        size = tk_points(parent, size, pixels=article)
        translation_size = tk_points(parent, translation_size)
        typeface = font.Font(root=parent, family=family, size=size)
        super().__init__(parent, bg=ui.WHITE, fg=ui.INK, insertbackground=ui.INK, relief="flat", bd=0,
                         height=1, width=1, wrap="word", font=(family, size),
                         padx=px(parent, 21), pady=px(parent, 5), selectbackground=ui.SELECTION,
                         spacing2=round(typeface.metrics("linespace") * 0.66),
                         selectforeground=ui.INK, exportselection=False)
        self.segments = []
        self.ink_starts = {}
        self.pins = set()
        self.pin_numbers = count()
        self.inline_slots = set()
        self.ink = self.options = None
        self.scroll_animation = Animation(self)
        self.scroll_target = 0
        self.wheel_direction = 0
        self.manual_scroll = None
        self.right_selection = None
        self.right_dragging = False
        self.bind("<ButtonPress-1>", self.interrupt_scroll, add="+")
        for key in ("Up", "Down", "Prior", "Next", "Home", "End"):
            self.bind(f"<KeyPress-{key}>", self.interrupt_scroll, add="+")
        self.tag_configure("title", font=(family, title_size, "bold"), spacing2=px(self, 6), spacing3=px(self, 12))
        self.tag_configure("label", font=(ui.CHINESE, 11), foreground=ui.MUTED, spacing3=px(self, 4))
        self.tag_configure("stem", font=(family, size, "bold"))
        self.tag_configure("title-gap", font=(family, -px(self, 5)))
        self.tag_configure("paragraph-gap", font=(family, -px(self, 11)), spacing3=px(self, 11))
        inset = px(self, 12)
        self.tag_configure("explanation", font=(ui.CHINESE, 11), foreground=ui.INK, background=ui.EXPLANATION,
                           lmargin1=inset, lmargin2=inset, rmargin=inset, spacing2=px(self, 7),
                           lmargincolor=ui.EXPLANATION, rmargincolor=ui.EXPLANATION)
        self.tag_configure("explanation-button-row", background=ui.EXPLANATION,
                           lmargin1=inset, lmargin2=inset, rmargin=inset,
                           spacing1=px(self, 4), spacing3=px(self, 8),
                           lmargincolor=ui.EXPLANATION, rmargincolor=ui.EXPLANATION)
        self.tag_configure("explanation-title", font=(ui.CHINESE, 9, "bold"), foreground=ui.GOOD,
                           spacing1=px(self, 27), spacing3=px(self, 4))
        self.tag_configure("correct", font=(ui.CHINESE, 10, "bold"), foreground=ui.GOOD)
        self.tag_configure("incorrect", font=(ui.CHINESE, 10, "bold"), foreground=ui.BAD)
        self.tag_configure("unanswered", font=(ui.CHINESE, 10, "bold"), foreground=ui.MUTED)
        self.tag_configure("evidence", background=ui.EVIDENCE, underline=True, underlinefg=ui.EVIDENCE_LINE)
        self.tag_configure("marker", background=ui.MARKER)
        self.tag_configure(INLINE, font=(ui.CHINESE, translation_size), foreground=ui.INLINE_GREEN, background=ui.WASH,
                           spacing1=px(self, 3), spacing2=px(self, 2), spacing3=px(self, 5),
                           lmargin1=px(self, 7), lmargin2=px(self, 7), rmargin=px(self, 12))
        self.tag_raise("sel")
        self.configure(state="disabled")

    def wheel(self, event):
        if not event.delta:
            return "break"
        if self.ink is not None and self.ink.pan_y is not None:
            return "break"
        start = self.yview()[0]
        direction = 1 if event.delta < 0 else -1
        animate = animations_enabled()
        continuing = animate and self.scroll_animation.job is not None and self.wheel_direction == direction
        if not continuing:
            self.scroll_animation.cancel()
        if self.manual_scroll is not None:
            self.manual_scroll()
        self.wheel_direction = direction
        if continuing:
            self.yview_moveto(self.scroll_target)
        self.yview_scroll(round(-event.delta * px(self, 88) / 120), "pixels")
        target = self.yview()[0]
        if animate:
            self.yview_moveto(start)
            self.smooth_to(target)
        else:
            self.scroll_target = target
        return "break"

    def jump(self, index):
        self.wheel_direction = 0
        start = self.yview()[0]
        self.yview(index)
        self.yview_scroll(-px(self, 14), "pixels")
        target = self.yview()[0]
        if animations_enabled():
            self.yview_moveto(start)
            self.smooth_to(target)
        else:
            self.scroll_animation.cancel()
            self.scroll_target = target

    def smooth_to(self, target):
        start = self.yview()[0]
        self.scroll_target = target
        self.scroll_animation.play_spring(start, target, lambda position, _: self.yview_moveto(position),
                                          damping=1.0, response=0.26)

    def scroll(self, *args):
        self.interrupt_scroll()
        self.yview(*args)

    def interrupt_scroll(self, event=None):
        self.scroll_animation.cancel()
        self.wheel_direction = 0
        if self.manual_scroll is not None:
            self.manual_scroll()

    def blank_at(self, x, y):
        index = self.index(f"@{x},{y}")
        box = self.bbox(index)
        on_character = box and box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]
        return not on_character or self.get(index, f"{index}+1indices") in ("", "\n")

    def selection_gap(self, x, y):
        index = self.index(f"@{x},{y}")
        box = self.bbox(index)
        if box and x >= box[0] + box[2] / 2 and self.get(index, f"{index}+1indices") != "\n":
            return self.index(f"{index}+1indices")
        return index

    def begin_right_selection(self, event):
        self.cancel_right_selection()
        self.interrupt_scroll()
        anchor = self.pin(self.selection_gap(event.x, event.y))
        self.right_selection = anchor, event.x_root, event.y_root

    def extend_right_selection(self, event):
        if self.right_selection is None:
            return
        anchor, x, y = self.right_selection
        if not self.right_dragging:
            if abs(x - event.x_root) + abs(y - event.y_root) <= px(self, 4):
                return
            self.right_dragging = True
            self.focus_set()
        endpoint = self.selection_gap(event.x, event.y)
        start, end = (endpoint, anchor) if self.compare(endpoint, "<", anchor) else (anchor, endpoint)
        self.tag_remove("sel", "1.0", "end")
        self.tag_add("sel", start, end)

    def finish_right_selection(self, event):
        self.extend_right_selection(event)
        dragged = self.right_dragging
        self.clear_right_anchor()
        return dragged

    def clear_right_anchor(self):
        if self.right_selection is not None:
            self.unpin((self.right_selection[0],))
        self.right_selection = None
        self.right_dragging = False

    def cancel_right_selection(self):
        if self.right_selection is not None:
            if self.right_dragging:
                self.tag_remove("sel", "1.0", "end")
            self.clear_right_anchor()
            return "break"
        return None

    def scroll_position(self):
        top = int(self.cget("pady"))
        index = self.index(f"@0,{top} display linestart")
        line = self.dlineinfo(index)
        return index, top - line[1] if line else 0

    def restore_position(self, position):
        index, offset = position
        self.scroll_animation.cancel()
        self.yview(index)
        self.yview_scroll(offset, "pixels")

    def word_at(self, x, y):
        index = self.index(f"@{x},{y}")
        box = self.bbox(index)
        if box is None or not (box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]):
            return None
        if INLINE in self.tag_names(index):
            return None
        next_index = self.index(f"{index}+1c")
        for segment, _, _ in self.intersections(index, next_index):
            offset = self.source_length(segment.start, index)
            for match in WORD.finditer(segment.english):
                if match.start() <= offset < match.end():
                    first = self.source_index(segment.start, segment.end, match.start())
                    last = self.source_index(segment.start, segment.end, match.end())
                    return segment, match.group(), first, last
        return None

    def pin(self, index, gravity="left"):
        name = f"source_{next(self.pin_numbers)}"
        self.mark_set(name, index)
        self.mark_gravity(name, gravity)
        self.pins.add(name)
        return name

    def unpin(self, pins):
        present = self.pins.intersection(pins)
        if present:
            self.mark_unset(*present)
            self.pins.difference_update(present)

    def reset(self):
        self.scroll_animation.cancel()
        self.wheel_direction = 0
        self.cancel_right_selection()
        self.clear_inline()
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.unpin(self.pins)
        self.segments.clear()
        self.ink_starts.clear()

    def end(self):
        return self.index("end-1c")

    def write(self, value, *tags):
        self.insert("end", value, tags)

    def ink_block(self, key):
        self.ink_starts[key] = self.pin(self.end())

    def segment(self, key, en, zh, *tags):
        index = self.end()
        self.write(en, *tags)
        segment = Segment(key, self.pin(index, "right"), self.pin(self.end()), en, zh)
        self.segments.append(segment)
        return segment

    def selected(self):
        if not self.tag_ranges("sel"):
            return []
        return [part for part in self.intersections("sel.first", "sel.last")
                if self.source_text(part[1], part[2]).strip()]

    def intersections(self, lo, hi):
        for segment in self.segments:
            start = lo if self.compare(lo, ">", segment.start) else segment.start
            end = hi if self.compare(hi, "<", segment.end) else segment.end
            if self.compare(start, "<", end):
                yield segment, self.index(start), self.index(end)

    def source_spans(self, start, end):
        ranges = self.tag_ranges(INLINE)
        for first, last in zip(ranges[::2], ranges[1::2]):
            if self.compare(first, ">=", end):
                break
            if self.compare(last, "<=", start):
                continue
            if self.compare(start, "<", first):
                yield start, first
            start = last
        if self.compare(start, "<", end):
            yield start, end

    def source_text(self, start, end):
        return "".join(self.get(first, last) for first, last in self.source_spans(start, end))

    def source_length(self, start, end, unit="chars"):
        if not self.inline_slots:
            return (self.count(start, end, unit) or (0,))[0]
        return sum((self.count(first, last, unit) or (0,))[0]
                   for first, last in self.source_spans(start, end))

    def source_index(self, start, end, offset, unit="chars"):
        if not self.inline_slots:
            return self.index(f"{start}+{offset}{unit}")
        for first, last in self.source_spans(start, end):
            length = (self.count(first, last, unit) or (0,))[0]
            if offset < length:
                return self.index(f"{first}+{offset}{unit}")
            offset -= length
        return self.index(end)

    def display_index(self, index):
        if self.inline_slots and self.get(index, f"{index}+1indices") == "\n":
            previous = self.tag_prevrange(INLINE, index)
            if previous and self.compare(previous[1], "==", index):
                return previous[0]
        return index

    def source_at(self, index):
        if not self.inline_slots or INLINE not in self.tag_names(index):
            return index
        inserted = self.tag_nextrange(INLINE, index)
        if inserted and self.compare(inserted[0], "==", index):
            end = inserted[1]
            if self.get(end, f"{end}+1indices") == "\n":
                return end
            return self.index(f"{index}-1indices")
        return None

    def tag_source(self, tag, start, end, *, remove=False):
        change = self.tag_remove if remove else self.tag_add
        for first, last in self.source_spans(start, end):
            change(tag, first, last)

    def restore_markers(self, saved):
        for segment in self.segments:
            length = self.source_length(segment.start, segment.end)
            for start, end in saved.get(segment.key, ()):
                if 0 <= start < end <= length:
                    first = self.source_index(segment.start, segment.end, start)
                    last = self.source_index(segment.start, segment.end, end)
                    self.tag_source("marker", first, last)

    def update_markers(self, ranges, action):
        updates = {segment.key: [] for segment, _, _ in ranges}
        for _, start, end in ranges:
            self.tag_source("marker", start, end, remove=action == "remove")
        tagged = self.tag_ranges("marker")
        for lo, hi in zip(tagged[::2], tagged[1::2]):
            for segment, start, end in self.intersections(lo, hi):
                if segment.key in updates:
                    first, last = (self.source_length(segment.start, index) for index in (start, end))
                    parts = updates[segment.key]
                    if parts and parts[-1][1] == first:
                        parts[-1] = (parts[-1][0], last)
                    elif first < last:
                        parts.append((first, last))
        return updates

    def translation_pin(self, end, segment, whole):
        if whole:
            return self.pin(segment.end)
        last = self.index(f"{end}-1indices display lineend")
        if self.compare(last, "<", f"{last} lineend"):
            last = self.index(f"{last}+1indices")
        return self.pin(last if self.compare(last, "<", segment.end) else segment.end)

    def inline_result(self, pin):
        bounds = self.tag_ranges(f"translation_{pin}")
        return self.get(*bounds).strip() if bounds else ""

    def insert_inline(self, pin, value):
        slot = f"translation_{pin}"
        state = self.cget("state")
        self.configure(state="normal")
        previous = self.tag_ranges(slot)
        if previous:
            self.delete(*previous)
        suffix = "" if self.get(pin, f"{pin}+1indices") == "\n" else "\n"
        self.insert(pin, f"\n{value}{suffix}", (INLINE, slot))
        self.inline_slots.add(slot)
        self.configure(state=state)
        self.inline_layout()

    def clear_inline(self):
        if not self.inline_slots:
            return
        state = self.cget("state")
        self.configure(state="normal")
        ranges = self.tag_ranges(INLINE)
        for start, end in reversed(list(zip(ranges[::2], ranges[1::2]))):
            self.delete(start, end)
        self.tag_delete(*self.inline_slots)
        self.inline_slots.clear()
        self.configure(state=state)
        self.inline_layout()

    def inline_layout(self):
        if self.ink is not None:
            self.ink.layout(self.ink_starts)
        if self.options is not None:
            self.options.invalidate()

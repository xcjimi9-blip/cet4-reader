from dataclasses import dataclass
from itertools import count
import tkinter as tk
from tkinter import font

from core import WORD
from ui import (ACCENT, BAD, CHINESE, EVIDENCE, EXPLANATION, GOOD,
                INK, MARKER, MUTED, SELECTION, WASH, WHITE, Animation, px)


INLINE = "inline-translation"


@dataclass(frozen=True)
class Segment:
    key: str
    start: str
    end: str
    english: str
    chinese: str


class StudyText(tk.Text):
    def __init__(self, parent, *, family, size, translation_size):
        typeface = font.Font(root=parent, family=family, size=size)
        super().__init__(parent, bg=WHITE, fg=INK, relief="flat", bd=0,
                         height=1, width=1, wrap="word", font=(family, size),
                         padx=px(parent, 21), pady=px(parent, 5), selectbackground=SELECTION,
                         spacing2=round(typeface.metrics("linespace") * 0.66),
                         selectforeground=INK, exportselection=False)
        self.segments = []
        self.ink_starts = {}
        self.pins = set()
        self.pin_numbers = count()
        self.inline_slots = set()
        self.ink = self.options = None
        self.scroll_animation = Animation(self)
        self.scroll_target = 0
        self.tag_configure("title", font=(family, 18, "bold"), spacing2=px(self, 6), spacing3=px(self, 12))
        self.tag_configure("label", font=(CHINESE, 11), foreground=MUTED, spacing3=px(self, 4))
        self.tag_configure("stem", font=(family, size, "bold"))
        self.tag_configure("title-gap", font=(family, -px(self, 5)))
        self.tag_configure("paragraph-gap", font=(family, -px(self, 11)), spacing3=px(self, 11))
        inset = px(self, 11)
        self.tag_configure("explanation", font=(CHINESE, 11), foreground=INK, background=EXPLANATION,
                           lmargin1=inset, lmargin2=inset, rmargin=inset, spacing2=px(self, 7),
                           lmargincolor=EXPLANATION, rmargincolor=EXPLANATION)
        self.tag_configure("explanation-title", font=(CHINESE, 9, "bold"), foreground=GOOD,
                           spacing1=px(self, 27), spacing3=px(self, 4))
        self.tag_configure("correct", font=(CHINESE, 10, "bold"), foreground=GOOD)
        self.tag_configure("incorrect", font=(CHINESE, 10, "bold"), foreground=BAD)
        self.tag_configure("unanswered", font=(CHINESE, 10, "bold"), foreground=MUTED)
        self.tag_configure("evidence", background=EVIDENCE, underline=True, underlinefg="#7998ba")
        self.tag_configure("marker", background=MARKER)
        self.tag_configure(INLINE, font=(CHINESE, translation_size), foreground=ACCENT, background=WASH,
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
        if self.scroll_animation.job is not None:
            self.yview_moveto(self.scroll_target)
        self.yview_scroll(round(-event.delta * px(self, 88) / 120), "pixels")
        target = self.yview()[0]
        self.yview_moveto(start)
        self.smooth_to(target)
        return "break"

    def jump(self, index):
        start = self.yview()[0]
        self.yview(index)
        self.yview_scroll(-px(self, 14), "pixels")
        target = self.yview()[0]
        self.yview_moveto(start)
        self.smooth_to(target, duration=230)

    def smooth_to(self, target, *, duration=170):
        start = self.yview()[0]
        self.scroll_target = target
        if start == target:
            self.scroll_animation.cancel()
            return
        self.scroll_animation.play(duration, lambda t: self.yview_moveto(start + (target - start) * t))

    def scroll(self, *args):
        self.scroll_animation.cancel()
        self.yview(*args)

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
        # The first inserted newline now draws the end of the original line.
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

import ctypes
import math
import tkinter as tk
from bisect import bisect_right
from ctypes import wintypes
from dataclasses import replace

from ink_geometry import EraserSweep, cut_path
import ui


PEN_COLORS = {"red": "#bd2639", "black": "#151821"}
DARK_PEN_COLORS = {"red": "#ff5a67", "black": "#e5e5ea"}


def pen_display_color(name):
    return (DARK_PEN_COLORS if ui.DARK_MODE else PEN_COLORS)[name]
PEN_WIDTHS = {"small": 1.25, "medium": 2.5, "large": 5}
ERASER_DIAMETERS = {"small": 18, "medium": 42, "large": 96}
TRANSPARENT_COLOR = "#ff00ff"
SAMPLE_DISTANCE = 7
DRAFT_CHUNK = 48


def make_transparent(widget, *, passthrough=True, opacity=255):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
    user32.SetLayeredWindowAttributes.argtypes = (
        wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD,
    )
    ex_style, layered, mouse_passthrough, color_key = -20, 0x80000, 0x20, 1
    handle = widget.winfo_id()
    style = user32.GetWindowLongW(handle, ex_style)
    user32.SetWindowLongW(handle, ex_style, style | layered | (mouse_passthrough if passthrough else 0))
    color_and_alpha = color_key | (2 if opacity < 255 else 0)
    if not user32.SetLayeredWindowAttributes(handle, 0xFF00FF, opacity, color_and_alpha):
        raise ctypes.WinError(ctypes.get_last_error())


def index_key(index):
    line, column = index.split(".")
    return int(line), int(column)


class InkOverlay:
    def __init__(self, text, pen_settings, save, erase, space_held):
        self.text = text
        self.pen_settings = pen_settings
        self.save = save
        self.erase = erase
        self.space_held = space_held
        self.primary_pan = False
        self.scale = text.winfo_fpixels("1i") / 96
        self.link_distance = 3 * SAMPLE_DISTANCE * self.scale
        self.tool = None
        self.whole = False
        self.radius = 0
        self.pointer_tool = None
        self.strokes = []
        self.rendered = {}
        self.rebuild = True
        self.strokes_dirty = True
        self.draft = []
        self.draft_style = ("red", "medium")
        self.draft_drawn = 0
        self.draft_chunk = []
        self.draft_item = None
        self.tail_item = None
        self.erased = {}
        self.gesture = None
        self.last_point = None
        self.curve_end = None
        self.pan_y = None
        self.redraw_id = None
        self.resize_id = None
        self.blocks = {}
        self.boxes = {}
        self.ordered_blocks = []
        self.block_positions = []
        self.canvas = tk.Canvas(text, borderwidth=0, highlightthickness=0, takefocus=False,
                                background=TRANSPARENT_COLOR)
        make_transparent(self.canvas)
        self.ring = self.canvas.create_oval(0, 0, 0, 0, outline="#417d6b",
                                            fill="", tags="pointer",
                                            state="hidden", width=max(1, round(self.scale)))
        self.tip = self.canvas.create_oval(0, 0, 0, 0, outline="", state="hidden", tags="pointer")
        self.tint = tk.Canvas(text, borderwidth=0, highlightthickness=0, takefocus=False,
                              background=TRANSPARENT_COLOR)
        make_transparent(self.tint, opacity=24)
        self.ring_fill = self.tint.create_oval(0, 0, 0, 0, fill="#4e907b", outline="", state="hidden")
        self.child_bindtag = f"InkPointer:{self.canvas}"
        self.bind_pointer(text)
        text.bind("<Configure>", lambda event: self.viewport_changed(resizing=True), add="+")
        text.bind("<Destroy>", self.destroy, add="+")

    def bind_pointer(self, widget):
        if widget is not self.text:
            widget.bindtags((self.child_bindtag, *widget.bindtags()))
            return
        self.pointer_bindings = {
            "<ButtonPress-1>": self.press, "<B1-Motion>": self.draw,
            "<ButtonRelease-1>": self.release, "<ButtonPress-2>": self.pan_start,
            "<B2-Motion>": self.pan_move, "<ButtonRelease-2>": self.pan_end,
            "<Motion>": self.hover, "<Enter>": self.hover, "<Leave>": self.leave,
        }
        self.child_callbacks = {}
        for event, action in self.pointer_bindings.items():
            self.text.bind(event, action, add="+")
            self.child_callbacks[event] = self.text.bind_class(self.child_bindtag, event, action)
        self.text.bind("<MouseWheel>", self.wheel, add="+")
        self.child_callbacks["<MouseWheel>"] = self.text.bind_class(self.child_bindtag, "<MouseWheel>", self.forward_wheel)

    def destroy(self, event):
        for binding, callback in self.child_callbacks.items():
            self.text.unbind_class(self.child_bindtag, binding)
            self.text.winfo_toplevel().deletecommand(callback)
        if self.redraw_id is not None:
            self.text.after_cancel(self.redraw_id)
            self.redraw_id = None
        if self.resize_id is not None:
            self.text.after_cancel(self.resize_id)
            self.resize_id = None

    def set_tool(self, tool, eraser_size, whole):
        self.finish()
        self.pan_y = None
        self.primary_pan = False
        self.tool = tool
        self.update_canvas_visibility()
        self.whole = whole
        self.radius = ERASER_DIAMETERS[eraser_size] * self.scale / 2
        cursor = "none" if tool else "xterm"
        self.text.configure(cursor=cursor)
        for child in self.text.window_names():
            self.text.nametowidget(child).configure(cursor=cursor if tool else "")
        x, y = self.text.winfo_pointerxy()
        self.preview((x - self.text.winfo_rootx(), y - self.text.winfo_rooty())
                     if self.over_text(x, y) else None)

    def set_strokes(self, strokes):
        if self.strokes == strokes:
            return
        self.strokes = strokes
        self.strokes_dirty = True
        self.update_canvas_visibility()

    def show_layer(self, canvas, visible):
        if visible == bool(canvas.winfo_manager()):
            return
        if visible:
            # Match the complete Text viewport, including its internal padding.
            canvas.place(x=0, y=0, relwidth=1, relheight=1, bordermode="outside")
            canvas.tk.call("raise", canvas._w)
        else:
            canvas.place_forget()

    def update_canvas_visibility(self):
        visible = bool(self.tool or self.strokes)
        self.show_layer(self.canvas, visible)
        if visible:
            self.schedule_redraw()

    def layout(self, starts):
        # Keys follow the source content when the text widget is rebuilt or wrapped.
        self.ordered_blocks = [(key, start) for key, start in starts.items()]
        self.block_positions = [index_key(self.text.index(start)) for _, start in self.ordered_blocks]
        self.blocks = {}
        ends = [start for _, start in self.ordered_blocks[1:]] + [self.text.index("end")]
        for (key, start), end in zip(self.ordered_blocks, ends):
            self.blocks[key] = (start, end, self.text.source_length(start, end, "indices"))
        self.viewport_changed()

    def pointer(self, event):
        return event.x_root - self.text.winfo_rootx(), event.y_root - self.text.winfo_rooty()

    def inside(self, point):
        x, y = point
        return 0 <= x < self.text.winfo_width() and 0 <= y < self.text.winfo_height()

    def over_text(self, x, y):
        target = self.text.winfo_containing(x, y)
        return target is self.text or (target is not None and str(target).startswith(f"{self.text}."))

    def preview(self, point=None):
        tool = self.tool if point is not None and self.inside(point) else None
        if tool != self.pointer_tool:
            self.pointer_tool = tool
            self.show_layer(self.tint, tool == "eraser")
            if tool == "eraser":
                self.canvas.tk.call("raise", self.canvas._w)
            eraser_state = "normal" if tool == "eraser" else "hidden"
            self.canvas.itemconfigure(self.ring, state=eraser_state)
            self.tint.itemconfigure(self.ring_fill, state=eraser_state)
            self.canvas.itemconfigure(self.tip, state="normal" if tool == "pen" else "hidden")
        if tool is None:
            return
        x, y = point
        if self.tool == "eraser":
            item, radius = self.ring, self.radius
            self.tint.coords(self.ring_fill, x - radius, y - radius, x + radius, y + radius)
        else:
            color, width = self.draft_style if self.gesture == "pen" else self.pen_settings()
            item, radius = self.tip, max(1.25 * self.scale, self.stroke_width(width) / 2)
            self.canvas.itemconfigure(item, fill=pen_display_color(color))
        self.canvas.coords(item, x - radius, y - radius, x + radius, y + radius)

    def hover(self, event):
        if self.tool is not None:
            self.preview(self.pointer(event))

    def leave(self, event):
        if self.tool is not None and not self.over_text(event.x_root, event.y_root):
            self.preview()

    def anchor(self, x, y):
        display_index = self.text.index(f"@{round(x)},{round(y)}")
        index = self.text.source_at(display_index)
        if index is None:
            return None
        box = self.text.bbox(index if self.text.compare(index, "<", display_index) else display_index)
        position = bisect_right(self.block_positions, index_key(index)) - 1
        if box is None or position < 0:
            return None
        key, start = self.ordered_blocks[position]
        distance = self.text.source_length(start, index, "indices")
        return key, distance, round((x - box[0]) / self.scale, 2), round((y - box[1]) / self.scale, 2)

    def press(self, event):
        if self.tool is None:
            return None
        self.text.scroll_animation.cancel()
        if self.space_held() or ctypes.windll.user32.GetKeyState(0x20) & 0x8000:
            self.primary_pan = True
            return self.pan_start(event)
        self.text.focus_set()
        self.finish()
        self.gesture = self.tool
        self.draft_style = self.pen_settings()
        self.advance(self.pointer(event))
        return "break"

    def draw(self, event):
        if self.primary_pan:
            return self.pan_move(event)
        if self.tool is None:
            return None
        if self.gesture is not None and self.pan_y is None:
            self.advance(self.pointer(event))
        return "break"

    def release(self, event):
        if self.primary_pan:
            self.primary_pan = False
            return self.pan_end(event)
        if self.tool is None:
            return None
        if self.gesture is not None and self.pan_y is None:
            self.advance(self.pointer(event), final=True)
            self.finish()
        return "break"

    def advance(self, point, *, final=False):
        self.preview(point)
        if self.gesture == "eraser":
            if point != self.last_point:
                self.erase_between(self.last_point or point, point)
                self.last_point = point
        elif self.gesture == "pen":
            x, y = point
            self.extend(max(0, min(x, self.text.winfo_width() - 1)),
                        max(0, min(y, self.text.winfo_height() - 1)), final=final)

    def erase_between(self, start, end):
        sweeps = {}
        changed = False
        for original in self.strokes:
            stroke = self.erased.get(original.id, original)
            if stroke is None:
                continue
            if stroke.width not in sweeps:
                radius = self.radius + self.stroke_width(stroke.width) / 2
                sweeps[stroke.width] = EraserSweep(start, end, radius)
            sweep = sweeps[stroke.width]
            if not self.rebuild and self.resize_id is None:
                bounds = self.canvas.bbox(f"stroke-{stroke.id}")
                left, top, right, bottom = sweep.bounds
                if (bounds is None and stroke.id in self.rendered
                        or bounds is not None and (bounds[2] < left or bounds[0] > right
                                                   or bounds[3] < top or bounds[1] > bottom)):
                    continue
            remaining = []
            hit = False
            for path in stroke.paths:
                result = cut_path(path, self.project, self.anchor,
                                  sweep, self.link_distance, self.whole)
                if result is None:
                    remaining.append(path)
                elif self.whole:
                    remaining.clear()
                    hit = True
                    break
                else:
                    remaining.extend(result)
                    hit = True
            if hit:
                self.erased[stroke.id] = replace(stroke, paths=remaining) if remaining else None
                changed = True
        if changed:
            self.strokes_dirty = True
            self.schedule_redraw()

    def extend(self, x, y, *, final=False):
        point = (x, y)
        if self.last_point is None:
            self.curve_end = self.last_point = point
            self.add_sample(point)
        elif math.dist(self.last_point, point) >= self.scale or final:
            midpoint = ((self.last_point[0] + x) / 2, (self.last_point[1] + y) / 2)
            self.sample_curve(self.curve_end, self.last_point, midpoint)
            self.curve_end, self.last_point = midpoint, point
        self.schedule_redraw()

    def add_sample(self, position):
        point = self.anchor(*position)
        if point is not None and (not self.draft or self.draft[-1] != point):
            self.draft.append(point)

    def sample_curve(self, start, control, end):
        length = math.dist(start, control) + math.dist(control, end)
        steps = max(1, math.ceil(length / (SAMPLE_DISTANCE * self.scale)))
        for i in range(1, steps + 1):
            t = i / steps
            a, b, c = (1 - t) ** 2, 2 * t * (1 - t), t * t
            self.add_sample((a * start[0] + b * control[0] + c * end[0],
                             a * start[1] + b * control[1] + c * end[1]))

    def finish(self):
        if self.gesture == "pen" and self.curve_end != self.last_point:
            self.sample_curve(self.curve_end, self.last_point, self.last_point)
        points, self.draft = self.draft, []
        erased, self.erased = self.erased, {}
        gesture = self.gesture
        self.gesture = self.curve_end = self.last_point = None
        self.reset_draft_items()
        if gesture == "pen" and points:
            self.save(*self.draft_style, points)
        if gesture == "eraser" and erased:
            self.erase(erased)
        if points or erased:
            self.schedule_redraw()

    def pan_start(self, event):
        if self.tool is None:
            return None
        self.text.scroll_animation.cancel()
        self.finish()
        self.preview()
        self.pan_y = event.y_root
        return "break"

    def pan_move(self, event):
        if self.tool is None:
            return None
        if self.pan_y is not None:
            self.text.yview_scroll(self.pan_y - event.y_root, "pixels")
            self.pan_y = event.y_root
            self.viewport_changed()
        return "break"

    def pan_end(self, event):
        if self.tool is None:
            return None
        self.pan_y = None
        self.hover(event)
        return "break"

    def wheel(self, event):
        if self.tool is not None:
            self.finish()

    def forward_wheel(self, event):
        self.text.event_generate("<MouseWheel>", delta=event.delta, state=event.state)
        return "break"

    def schedule_redraw(self):
        if self.redraw_id is None and self.canvas.winfo_manager():
            self.redraw_id = self.text.after_idle(self.redraw)

    def viewport_changed(self, *, resizing=False):
        self.boxes.clear()
        if not self.strokes and not self.draft and not self.rendered:
            return
        if resizing:
            if self.resize_id is not None:
                self.text.after_cancel(self.resize_id)
            self.resize_id = self.text.after(50, self.resize_redraw)
        # 文本重排也会触发 yscrollcommand，将它一并合入本次缩放重绘。
        if self.resize_id is not None:
            return
        self.rebuild = True
        self.strokes_dirty = True
        self.schedule_redraw()

    def resize_redraw(self):
        self.resize_id = None
        self.viewport_changed()

    def redraw(self):
        self.redraw_id = None
        if not self.canvas.winfo_manager():
            return
        if self.rebuild:
            if self.pointer_tool == "eraser":
                self.tint.tk.call("raise", self.tint._w)
            self.canvas.tk.call("raise", self.canvas._w)
            self.canvas.delete("ink")
            self.rendered.clear()
            self.reset_draft_items()
            self.rebuild = False
        if self.strokes_dirty:
            self.sync_strokes()
        if self.draft:
            self.render_draft()
        self.canvas.tag_raise("pointer")

    def sync_strokes(self):
        self.strokes_dirty = False
        visible = {stroke.id: updated for stroke in self.strokes
                   if (updated := self.erased.get(stroke.id, stroke)) is not None}
        for id_ in self.rendered.keys() - visible.keys():
            self.canvas.delete(f"stroke-{id_}")
        next_tag = None
        for id_, stroke in reversed(list(visible.items())):
            tag = f"stroke-{id_}"
            if self.rendered.get(id_) is not stroke:
                self.canvas.delete(tag)
                for path in stroke.paths:
                    self.render(path, stroke.color, stroke.width, ("ink", tag))
                if next_tag is not None:
                    self.canvas.tag_lower(tag, next_tag)
            if self.canvas.find_withtag(tag):
                next_tag = tag
        self.rendered = visible

    def reset_draft_items(self):
        if self.draft_item is not None or self.draft_drawn or self.tail_item is not None:
            self.canvas.delete("draft")
        self.draft_chunk.clear()
        self.draft_item = self.tail_item = None
        self.draft_drawn = 0

    def render_draft(self):
        color, width = self.draft_style
        color, width = pen_display_color(color), self.stroke_width(width)
        for source in self.draft[self.draft_drawn:]:
            point = self.project(source)
            if point is None or (self.draft_chunk and math.dist(self.draft_chunk[-1], point) > self.link_distance):
                self.draw_chunk(color, width)
                self.draft_chunk.clear()
                self.draft_item = None
            if point is not None:
                self.draft_chunk.append(point)
                if len(self.draft_chunk) == DRAFT_CHUNK:
                    self.draw_chunk(color, width)
                    self.draft_chunk[:] = [point]
                    self.draft_item = None
        if self.draft_drawn < len(self.draft):
            self.draw_chunk(color, width)
            self.draft_drawn = len(self.draft)
        if self.last_point != self.curve_end:
            coords = (*self.curve_end, *self.last_point)
            if self.tail_item is None:
                self.tail_item = self.canvas.create_line(*coords, fill=color, width=width, capstyle="round",
                                                         tags=("ink", "draft"))
            else:
                self.canvas.coords(self.tail_item, *coords)
                self.canvas.itemconfigure(self.tail_item, state="normal")
        elif self.tail_item is not None:
            self.canvas.itemconfigure(self.tail_item, state="hidden")
        self.canvas.tag_raise("draft")

    def draw_chunk(self, color, width):
        if not self.draft_chunk:
            return
        if self.draft_item is not None:
            if len(self.draft_chunk) < 2:
                return
            if self.canvas.type(self.draft_item) == "line":
                self.canvas.coords(self.draft_item, *(value for point in self.draft_chunk for value in point))
                return
            self.canvas.delete(self.draft_item)
        self.draft_item = self.paint(self.draft_chunk, color, width, ("ink", "draft"))

    def project(self, point):
        key, offset, dx, dy = point
        anchor = (key, offset)
        if anchor not in self.boxes:
            start, end, length = self.blocks.get(key, ("", "", 0))
            box = None
            if 0 <= offset < length:
                index = self.text.source_index(start, end, offset, "indices")
                box = self.text.bbox(self.text.display_index(index))
            self.boxes[anchor] = box
        box = self.boxes[anchor]
        return (box[0] + dx * self.scale, box[1] + dy * self.scale) if box else None

    def stroke_width(self, width):
        return max(2 if width == "medium" else 1, round(PEN_WIDTHS[width] * self.scale))

    def render(self, points, color, width, tags):
        path = []
        color, width = pen_display_color(color), self.stroke_width(width)
        for source in points:
            point = self.project(source)
            # A formerly continuous line may have moved across a new wrap boundary.
            if path and (point is None or math.dist(path[-1], point) > self.link_distance):
                self.paint(path, color, width, tags)
                path = []
            if point is not None:
                path.append(point)
        self.paint(path, color, width, tags)

    def paint(self, path, color, width, tags):
        if len(path) == 1:
            x, y = path[0]
            radius = width / 2
            return self.canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                                           fill=color, outline="", tags=tags)
        elif path:
            coords = [value for point in path for value in point]
            return self.canvas.create_line(*coords, fill=color, width=width, capstyle="round", joinstyle="round", tags=tags)
        return None

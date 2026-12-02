import ctypes
import math
import tkinter as tk
from bisect import bisect_right
from ctypes import wintypes
from dataclasses import replace
from functools import cache

from ink_geometry import EraserSweep, cut_path


PEN_COLORS = {"red": "#bd2639", "black": "#151821"}
PEN_WIDTHS = {"small": 1.25, "medium": 2.5, "large": 5}
ERASER_DIAMETERS = {"small": 18, "medium": 42, "large": 96}
TRANSPARENT_COLOR = "#ff00ff"
SAMPLE_DISTANCE = 7


def make_transparent(canvas):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
    user32.SetLayeredWindowAttributes.argtypes = (
        wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD,
    )
    ex_style, layered, mouse_passthrough, color_key = -20, 0x80000, 0x20, 1
    handle = canvas.winfo_id()
    style = user32.GetWindowLongW(handle, ex_style)
    user32.SetWindowLongW(handle, ex_style, style | layered | mouse_passthrough)
    if not user32.SetLayeredWindowAttributes(handle, 0xFF00FF, 0, color_key):
        raise ctypes.WinError(ctypes.get_last_error())


@cache
def load_pen_cursor(path):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.LoadCursorFromFileW.argtypes = (wintypes.LPCWSTR,)
    user32.LoadCursorFromFileW.restype = wintypes.HANDLE
    user32.SetCursor.argtypes = (wintypes.HANDLE,)
    user32.SetCursor.restype = wintypes.HANDLE
    # Tk's file-cursor loader on Windows cannot read some Unicode install paths.
    cursor = user32.LoadCursorFromFileW(str(path))
    if not cursor:
        raise ctypes.WinError(ctypes.get_last_error())
    return user32.SetCursor, cursor


def index_key(index):
    line, column = index.split(".")
    return int(line), int(column)


class InkOverlay:
    def __init__(self, text, pen_cursor, pen_settings, save, erase):
        self.text = text
        self.set_cursor, self.pen_cursor = load_pen_cursor(pen_cursor)
        self.pen_settings = pen_settings
        self.save = save
        self.erase = erase
        self.scale = text.winfo_fpixels("1i") / 96
        self.link_distance = 3 * SAMPLE_DISTANCE * self.scale
        self.tool = None
        self.whole = False
        self.radius = 0
        self.strokes = []
        self.draft = []
        self.draft_style = ("red", "medium")
        self.erased = {}
        self.last_point = None
        self.pan_y = None
        self.redraw_id = None
        self.blocks = {}
        self.boxes = {}
        self.ordered_blocks = []
        self.block_positions = []
        self.canvas = tk.Canvas(text, borderwidth=0, highlightthickness=0, takefocus=False,
                                background=TRANSPARENT_COLOR)
        make_transparent(self.canvas)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.ring = self.canvas.create_oval(0, 0, 0, 0, outline="#536675", dash=(3, 2),
                                            state="hidden", width=max(1, round(self.scale)))
        self.bind_pointer(text)
        text.bind("<Configure>", lambda event: self.viewport_changed(), add="+")
        text.bind("<Destroy>", self.destroy, add="+")

    def bind_pointer(self, widget):
        for event, action in (
            ("<ButtonPress-1>", self.press), ("<B1-Motion>", self.draw),
            ("<ButtonRelease-1>", self.release), ("<ButtonPress-2>", self.pan_start),
            ("<B2-Motion>", self.pan_move), ("<ButtonRelease-2>", self.pan_end),
            ("<Motion>", self.hover), ("<Enter>", self.hover), ("<Leave>", self.leave),
        ):
            widget.bind(event, action, add="+")
        wheel = self.wheel if widget is self.text else self.forward_wheel
        widget.bind("<MouseWheel>", wheel, add="+")

    def destroy(self, event):
        if self.redraw_id is not None:
            self.text.after_cancel(self.redraw_id)
            self.redraw_id = None

    def set_tool(self, tool, eraser_size, whole):
        self.finish()
        self.pan_y = None
        self.tool = tool
        self.whole = whole
        self.radius = ERASER_DIAMETERS[eraser_size] * self.scale / 2
        cursor = {None: "xterm", "pen": "arrow", "eraser": "crosshair"}[tool]
        self.text.configure(cursor=cursor)
        for child in self.text.window_names():
            self.text.nametowidget(child).configure(cursor=cursor if tool else "")
        self.preview()

    def set_strokes(self, strokes):
        self.strokes = strokes
        self.schedule_redraw()

    def layout(self, starts):
        # Keys follow the source content when the text widget is rebuilt or wrapped.
        self.ordered_blocks = [(key, start) for key, start in starts.items()]
        self.block_positions = [index_key(start) for _, start in self.ordered_blocks]
        self.blocks = {}
        ends = [start for _, start in self.ordered_blocks[1:]] + [self.text.index("end")]
        for (key, start), end in zip(self.ordered_blocks, ends):
            length = self.text.count(start, end, "indices")
            self.blocks[key] = (start, length[0] if length else 0)
        self.viewport_changed()

    def pointer(self, event):
        return event.x_root - self.text.winfo_rootx(), event.y_root - self.text.winfo_rooty()

    def inside(self, point):
        x, y = point
        return 0 <= x < self.text.winfo_width() and 0 <= y < self.text.winfo_height()

    def preview(self, point=None):
        if self.tool == "eraser" and point is not None and self.inside(point):
            x, y = point
            radius = self.radius
            self.canvas.coords(self.ring, x - radius, y - radius, x + radius, y + radius)
            self.canvas.itemconfigure(self.ring, state="normal")
        else:
            self.canvas.itemconfigure(self.ring, state="hidden")

    def hover(self, event):
        if self.tool == "pen":
            self.set_cursor(self.pen_cursor)
        elif self.tool == "eraser":
            self.preview(self.pointer(event))

    def leave(self, event):
        if self.tool == "eraser" and not self.inside(self.pointer(event)):
            self.preview()

    def anchor(self, x, y):
        index = self.text.index(f"@{round(x)},{round(y)}")
        box = self.text.bbox(index)
        position = bisect_right(self.block_positions, index_key(index)) - 1
        if box is None or position < 0:
            return None
        key, start = self.ordered_blocks[position]
        distance = self.text.count(start, index, "indices")
        return key, distance[0] if distance else 0, round((x - box[0]) / self.scale, 2), round((y - box[1]) / self.scale, 2)

    def press(self, event):
        if self.tool is None:
            return None
        self.text.focus_set()
        self.finish()
        self.draft_style = self.pen_settings()
        self.advance(self.pointer(event))
        return "break"

    def draw(self, event):
        if self.tool is None:
            return None
        if self.last_point is not None and self.pan_y is None:
            self.advance(self.pointer(event))
        return "break"

    def release(self, event):
        if self.tool is None:
            return None
        if self.last_point is not None and self.pan_y is None:
            self.advance(self.pointer(event), final=True)
            self.finish()
        return "break"

    def advance(self, point, *, final=False):
        if self.tool == "eraser":
            self.preview(point)
            if point != self.last_point:
                self.erase_between(self.last_point or point, point)
                self.last_point = point
        else:
            self.set_cursor(self.pen_cursor)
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
            self.schedule_redraw()

    def extend(self, x, y, *, final=False):
        left, top = self.last_point if self.last_point is not None else (x, y)
        distance = math.hypot(x - left, y - top)
        if self.last_point is not None and distance < self.scale and not final:
            return
        steps = max(1, math.ceil(distance / (SAMPLE_DISTANCE * self.scale)))
        for step in range(1, steps + 1):
            fraction = step / steps
            point = self.anchor(left + (x - left) * fraction, top + (y - top) * fraction)
            if point is not None and (not self.draft or self.draft[-1] != point):
                self.draft.append(point)
        self.last_point = (x, y)
        self.schedule_redraw()

    def finish(self):
        points, self.draft = self.draft, []
        erased, self.erased = self.erased, {}
        self.last_point = None
        if points:
            self.save(*self.draft_style, points)
        if erased:
            self.erase(erased)
        if points or erased:
            self.schedule_redraw()

    def pan_start(self, event):
        if self.tool is None:
            return None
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
        if self.redraw_id is None:
            self.redraw_id = self.text.after_idle(self.redraw)

    def viewport_changed(self):
        self.boxes.clear()
        self.schedule_redraw()

    def redraw(self):
        self.redraw_id = None
        self.canvas.tk.call("raise", self.canvas._w)
        self.canvas.delete("ink")
        for original in self.strokes:
            stroke = self.erased.get(original.id, original)
            if stroke is not None:
                for path in stroke.paths:
                    self.render(path, stroke.color, stroke.width)
        if self.draft:
            self.render(self.draft, *self.draft_style)
        self.canvas.tag_raise(self.ring)

    def project(self, point):
        key, offset, dx, dy = point
        anchor = (key, offset)
        if anchor not in self.boxes:
            start, length = self.blocks.get(key, ("", 0))
            self.boxes[anchor] = self.text.bbox(f"{start}+{offset}indices") if 0 <= offset < length else None
        box = self.boxes[anchor]
        return (box[0] + dx * self.scale, box[1] + dy * self.scale) if box else None

    def stroke_width(self, width):
        return max(2 if width == "medium" else 1, round(PEN_WIDTHS[width] * self.scale))

    def render(self, points, color, width):
        path = []
        color, width = PEN_COLORS[color], self.stroke_width(width)
        for source in points:
            point = self.project(source)
            # A formerly continuous line may have moved across a new wrap boundary.
            if path and (point is None or math.dist(path[-1], point) > self.link_distance):
                self.paint(path, color, width)
                path = []
            if point is not None:
                path.append(point)
        self.paint(path, color, width)

    def paint(self, path, color, width):
        if len(path) == 1:
            x, y = path[0]
            radius = width / 2
            self.canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                                    fill=color, outline="", tags="ink")
        elif path:
            coords = [value for point in path for value in point]
            self.canvas.create_line(*coords, fill=color, width=width, capstyle="round", joinstyle="round", tags="ink")

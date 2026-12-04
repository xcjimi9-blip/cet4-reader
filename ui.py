"""Tk widgets and shared visual tokens for the Windows reader."""
import ctypes
import math
import sys
import time
import tkinter as tk
from functools import lru_cache
from tkinter import font

from PIL import ImageTk

from ui_raster import CardRaster, Raster


BG = "#f5f5f7"
BAR = "#f8f8fa"
WHITE = "#ffffff"
INK = "#1d1d1f"
MUTED = "#6e6e73"
WEAK = "#aeaeb2"
LINE = "#e5e5ea"
SLOT = "#e9e9ee"
SIDEBAR = "#f9f9fb"
ROW_SELECTED = "#e6f2ed"
SELECTION = "#d4ebe1"
MARKER = "#fef0b2"
EVIDENCE = "#e8f2ff"
EXPLANATION = "#f7f8fa"
ACCENT = "#16805c"
ACCENT_HOVER = "#126b4d"
WASH = "#ecf5f2"
WASH_LINE = "#b8d6ca"
GOOD = "#136651"
BAD = "#a32732"
GOOD_WASH = "#eaf6f0"
BAD_WASH = "#fdf0f1"
NUMBER_FONT = "Segoe UI"
CHINESE = "Microsoft YaHei UI"
ENGLISH = "Georgia"


def px(widget, value):
    return round(widget.winfo_fpixels("1i") * value / 96)


def rounded(canvas, x1, y1, x2, y2, radius, **options):
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    if radius == 0:
        return canvas.create_rectangle(x1, y1, x2, y2, **options)
    points = []
    for cx, cy, start in ((x2 - radius, y1 + radius, -90), (x2 - radius, y2 - radius, 0),
                          (x1 + radius, y2 - radius, 90), (x1 + radius, y1 + radius, 180)):
        for angle in range(start, start + 91, 15):
            radians = math.radians(angle)
            points.extend((cx + radius * math.cos(radians), cy + radius * math.sin(radians)))
    return canvas.create_polygon(*points, **options)


def light_caption(root):
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
        return
    from ctypes import wintypes

    root.update_idletasks()
    ancestor = ctypes.windll.user32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    window = ancestor(root.winfo_id(), 2)
    if window:
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        for attribute, color in ((35, BAR), (36, INK)):
            colorref = wintypes.DWORD(int.from_bytes(bytes.fromhex(color[1:]), "little"))
            set_attribute(window, attribute, ctypes.byref(colorref), ctypes.sizeof(colorref))


class Card(tk.Frame):
    def __init__(self, parent, *, outer=BG, fill=WHITE, radius=14, padding=12, inset_x=None,
                 shadow=True, keyed=False):
        super().__init__(parent, bg=outer, bd=0)
        self.frame_color, self.radius, self.shadow = fill, px(self, radius), shadow
        self.keyed = keyed
        self.background = tk.Canvas(self, bg=outer, bd=0, highlightthickness=0, takefocus=False)
        self.background.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=px(self, padding if inset_x is None else inset_x),
                       pady=px(self, padding))
        self.background.bind("<Configure>", self.paint)

    def paint(self, event):
        canvas = self.background
        w, h = event.width, event.height
        canvas.delete("all")
        if min(w, h) < 8:
            return
        outer = canvas.cget("bg")
        raster = Raster(w, h) if self.keyed else CardRaster(w, h, outer)
        if self.shadow:
            raster.rounded(0, 3, w - 1, h - 1, self.radius, fill="#eeeeef")
            raster.rounded(1, 2, w - 2, h - 3, self.radius, fill="#e8e8eb")
        raster.rounded(1, 0, w - 2, h - (5 if self.shadow else 1), self.radius,
                       fill=self.frame_color, outline=LINE)
        if self.keyed:
            raster.place(canvas, key=outer, matte=BG)
        else:
            raster.place(canvas)


def draw_icon(canvas, name, x, y, size, color):
    unit = size / 24
    width = size / 17 * 1.5
    thickness = max(1, width if isinstance(canvas, Raster) else round(width))

    def line(*points):
        coords = [(x if index % 2 == 0 else y) + value * unit for index, value in enumerate(points)]
        canvas.create_line(*coords, fill=color, width=thickness, capstyle="round", joinstyle="round")

    if name == "pen":
        line(4, 20, 6, 14, 17, 3, 21, 7, 10, 18, 4, 20)
        line(14, 6, 18, 10)
    elif name == "eraser":
        line(6, 19, 3, 16, 3, 14, 13, 4, 15, 4, 21, 10, 21, 12, 14, 19, 6, 19)
        line(8, 9, 16, 17)
        line(14, 19, 22, 19)
    elif name == "undo":
        line(8, 5, 3, 10, 8, 15)
        turn = []
        for angle in range(-90, 91, 15):
            radians = math.radians(angle)
            turn.extend((14 + 6 * math.cos(radians), 15 + 5 * math.sin(radians)))
        line(4, 10, *turn, 12, 20)
    elif name == "grip":
        for cx in (9, 15):
            for cy in (5, 12, 19):
                canvas.create_oval(x + (cx - 1.6) * unit, y + (cy - 1.6) * unit,
                                   x + (cx + 1.6) * unit, y + (cy + 1.6) * unit, fill=color, outline="")
    elif name == "partial-erase":
        line(4, 12, 9, 12)
        line(15, 12, 20, 12)
        line(12, 8, 12, 16)
    elif name == "whole-erase":
        line(4, 12, 20, 12)
        line(8, 8, 16, 16)
        line(16, 8, 8, 16)
    elif name == "search":
        canvas.create_oval(x + 3 * unit, y + 3 * unit, x + 16 * unit, y + 16 * unit,
                           fill="", outline=color, width=thickness)
        line(14, 14, 21, 21)
    elif name == "warning":
        line(12, 3, 22, 20, 2, 20, 12, 3)
        line(12, 9, 12, 13)
        line(12, 16, 12, 16.2)
    elif name == "chevron":
        line(9, 6, 15, 12, 9, 18)
    elif name == "book":
        line(12, 6, 9, 4, 3, 4, 3, 19, 9, 19, 12, 21, 15, 19, 21, 19, 21, 4, 15, 4, 12, 6, 12, 21)
    elif name == "detail":
        line(3, 5, 21, 5, 21, 19, 3, 19, 3, 5)
        line(10, 5, 10, 19)


def blend(first, last, progress):
    start = bytes.fromhex(first[1:])
    end = bytes.fromhex(last[1:])
    return "#" + bytes(round(a + (b - a) * progress) for a, b in zip(start, end)).hex()


class Animation:
    def __init__(self, widget):
        self.widget, self.job = widget, None
        widget.bind("<Destroy>", self.dispose, add="+")

    def dispose(self, event):
        self.cancel()
        self.widget = None

    def cancel(self):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def play(self, duration, frame, done=None):
        self.cancel()
        start = time.perf_counter()

        def step():
            self.job = None
            time_elapsed = (time.perf_counter() - start) * 1000
            progress = min(1, time_elapsed / duration)
            frame(1 - (1 - progress) ** 3)
            if progress < 1:
                self.job = self.widget.after(16, step)
            elif done is not None:
                done()

        step()


@lru_cache(maxsize=128)
def button_face(width, height, radius, fill, outline, background):
    surface = CardRaster(width, height, background)
    surface.rounded(1, 1, width - 1, height - 1, radius, fill=fill, outline=outline)
    return surface.image


class SegmentedControl(tk.Canvas):
    def __init__(self, parent, choices, command):
        super().__init__(parent, background=parent.cget("bg"), highlightthickness=0, takefocus=True)
        self.keys = tuple(choices)
        self.command = command
        self.active = self.position = None
        self.focus_slot = 0
        self.face = font.Font(self, family=CHINESE, size=10)
        self.padding = px(self, 3)
        self.item_width = max(self.face.measure(title) for title in choices.values()) + px(self, 25)
        self.item_height = max(px(self, 29), self.face.metrics("linespace") + px(self, 8))
        self.configure(width=self.item_width * len(choices) + 2 * self.padding,
                       height=self.item_height + 2 * self.padding)
        tray_width, tray_height = int(self.cget("width")), int(self.cget("height"))
        tray = Raster(tray_width, tray_height)
        tray.rounded(0, 0, tray_width - 1, tray_height - 1, px(self, 10), fill=SLOT)
        tray.place(self)
        p = self.padding
        pill = Raster(self.item_width, self.item_height + px(self, 1))
        pill.rounded(0, px(self, 1), self.item_width - 1, self.item_height, px(self, 8), fill=LINE)
        pill.rounded(0, 0, self.item_width - 1, self.item_height - 1, px(self, 8), fill=WHITE)
        self.pill_image = pill.photo(self)
        self.pill = self.create_image(p, p, anchor="nw", image=self.pill_image)
        self.labels = [self.create_text(p + (index + .5) * self.item_width, p + self.item_height / 2,
                                        text=title, font=self.face, fill=MUTED)
                       for index, title in enumerate(choices.values())]
        self.animation = Animation(self)
        self.bind("<Button-1>", self.click)
        self.bind("<FocusIn>", self.focus_ring)
        self.bind("<FocusOut>", self.focus_ring)
        self.bind("<Left>", lambda event: self.move_focus(-1))
        self.bind("<Right>", lambda event: self.move_focus(1))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda event: self.invoke(self.keys[self.focus_slot]))
        self.itemconfigure(self.pill, state="hidden")

    def destroy(self):
        super().destroy()
        self.command = self.face = self.pill_image = None

    def click(self, event):
        index = (event.x - self.padding) // self.item_width
        if 0 <= index < len(self.keys):
            self.focus_slot = index
            self.focus_set()
            self.invoke(self.keys[index])

    def invoke(self, key):
        self.command(key)
        return "break"

    def move_focus(self, delta):
        self.focus_slot = (self.focus_slot + delta) % len(self.keys)
        self.focus_ring()
        return "break"

    def focus_ring(self, event=None):
        self.delete("segment-focus")
        if self.focus_get() is self:
            x = self.padding + self.item_width * self.focus_slot
            rounded(self, x, self.padding, x + self.item_width - 1, self.padding + self.item_height - 1,
                    px(self, 8), fill="", outline=ACCENT, tags="segment-focus")

    def select(self, key):
        if key == self.active:
            return
        self.active = key
        self.animation.cancel()
        if key not in self.keys:
            self.itemconfigure(self.pill, state="hidden")
            for label in self.labels:
                self.itemconfigure(label, fill=MUTED)
            return
        index = self.keys.index(key)
        target = index * self.item_width
        self.focus_slot = index
        start = self.position
        colors = [self.itemcget(label, "fill") for label in self.labels]
        self.itemconfigure(self.pill, state="normal")

        def frame(progress):
            next_x = target if start is None else start + (target - start) * progress
            offset = next_x - (self.position or 0)
            self.position = next_x
            self.move(self.pill, offset, 0)
            for i, label in enumerate(self.labels):
                self.itemconfigure(label, fill=blend(colors[i], INK if i == index else MUTED, progress))

        if start is None:
            frame(1)
        else:
            self.animation.play(200, frame)
        self.focus_ring()


class SplitPane(tk.PanedWindow):
    def __init__(self, parent):
        self.gutter = px(parent, 10)
        super().__init__(parent, sashwidth=self.gutter, background=BG, borderwidth=0,
                         relief="flat", sashrelief="flat", orient="horizontal", opaqueresize=True)
        self.divider = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0, cursor="sb_h_double_arrow")
        self.handle = None
        self.drag_origin = None
        self.bind("<Configure>", lambda event: self.position())
        self.bind("<Map>", lambda event: self.position())
        self.divider.bind("<Configure>", self.draw_handle)
        self.divider.bind("<Enter>", lambda event: self.show_handle(True))
        self.divider.bind("<Leave>", lambda event: self.show_handle(self.drag_origin is not None))
        self.divider.bind("<ButtonPress-1>", self.grab)
        self.divider.bind("<B1-Motion>", self.drag)
        self.divider.bind("<ButtonRelease-1>", self.release)

    def position(self):
        if len(self.panes()) > 1:
            x, _ = self.sash_coord(0)
            self.divider.place(x=x, y=0, width=self.gutter, relheight=1)
            self.divider.tk.call("raise", str(self.divider))

    def draw_handle(self, event):
        self.divider.delete("all")
        x, y = event.width / 2, event.height / 2
        self.divider.create_line(x, 0, x, event.height, fill=LINE)
        self.handle = rounded(self.divider, x - px(self, 2), y - px(self, 14), x + px(self, 2), y + px(self, 14),
                              px(self, 2), fill="#c7c7cc", outline="", state="hidden")
        self.show_handle(self.drag_origin is not None)

    def show_handle(self, active):
        if self.handle is not None:
            self.divider.itemconfigure(self.handle, state="normal" if active else "hidden")

    def grab(self, event):
        x, _ = self.sash_coord(0)
        self.drag_origin = x - event.x_root

    def drag(self, event):
        if self.drag_origin is not None:
            self.sash_place(0, self.drag_origin + event.x_root, 0)
            self.position()

    def release(self, event):
        self.drag_origin = None
        self.show_handle(0 <= event.x < self.gutter)


class Button(tk.Canvas):
    """A rounded button with stable keyboard, pointer and Tk command behavior."""

    def __init__(self, parent, text="", command=None, *, kind="secondary", selected=False,
                 icon=None, dot=None, dot_size=None, subtext="", english=False, tooltip=None):
        super().__init__(parent, bg=parent.cget("bg"), bd=0, highlightthickness=0, takefocus=True)
        self.title, self.command, self.kind = text, command, kind
        self.selected, self.icon = selected, icon
        self.dot, self.dot_size, self.subtext = dot, dot_size, subtext
        self.disabled = self.hovered = self.pressed = self.focused = False
        self.animation = Animation(self)
        self.face_images = ()
        self.fill_color = None
        self.typeface = font.Font(root=self, family=ENGLISH if english else CHINESE,
                                  size=12 if english else 10, weight="bold" if kind in ("primary", "row") else "normal")
        self.small = font.Font(root=self, family=CHINESE, size=9)
        self.measure()
        self.bind("<Configure>", self.paint)
        self.bind("<Enter>", lambda event: self.set_visual("hovered", True))
        self.bind("<Leave>", lambda event: self.set_visual("hovered", False))
        self.bind("<FocusIn>", lambda event: self.set_visual("focused", True))
        self.bind("<FocusOut>", lambda event: self.set_visual("focused", False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<space>", self.activate)
        self.bind("<Return>", self.activate)
        if tooltip:
            Tooltip(self, tooltip)

    def destroy(self):
        super().destroy()
        self.command = self.typeface = self.small = None
        self.face_images = ()

    def measure(self):
        if self.kind == "row":
            width, height = px(self, 160), px(self, 57)
        elif self.kind == "question":
            width = height = px(self, 25)
        elif self.icon or self.dot_size:
            width = height = px(self, 31)
        else:
            width = self.typeface.measure(self.title) + px(self, 24)
            height = max(px(self, 32), self.typeface.metrics("linespace") + px(self, 10))
        super().configure(width=width, height=height)

    def configure(self, cnf=None, **kwargs):
        if "text" in kwargs:
            self.title = kwargs.pop("text")
            self.measure()
            self.paint()
        if kwargs or cnf is not None:
            return super().configure(cnf, **kwargs)
        return None

    config = configure

    def set_visual(self, name, value):
        if getattr(self, name) != value:
            setattr(self, name, value)
            self.paint(transition_from=self.fill_color if name in ("selected", "hovered") else None)

    def state(self, spec=()):
        for value in spec:
            if value in ("disabled", "!disabled"):
                self.set_visual("disabled", value == "disabled")
                self.configure(takefocus=not self.disabled)
        return ("disabled",) if self.disabled else ()

    def instate(self, spec):
        return all((value == "disabled") == self.disabled for value in spec)

    def invoke(self):
        if not self.disabled and self.command:
            return self.command()
        return None

    def press(self, event):
        if not self.disabled:
            self.focus_set()
            self.set_visual("pressed", True)
        return "break"

    def release(self, event):
        pressed = self.pressed
        self.set_visual("pressed", False)
        if pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.invoke()
        return "break"

    def activate(self, event):
        self.invoke()
        return "break"

    def palette(self):
        hover = self.hovered and not self.disabled
        if self.disabled:
            return self.cget("bg"), LINE if self.kind == "secondary" else "", WEAK
        if self.kind == "primary":
            return (ACCENT_HOVER if hover or self.pressed else ACCENT), "", WHITE
        if self.kind == "question":
            return (ACCENT, "", WHITE) if self.selected else (SLOT, "", MUTED)
        if self.kind == "row" and self.selected:
            return ROW_SELECTED, "", ACCENT_HOVER
        if self.selected:
            return WASH, WASH_LINE, ACCENT_HOVER
        if self.kind == "secondary":
            return ("#f0f0f2" if hover else WHITE), LINE, INK
        return ("#f1f1f3" if hover or self.pressed else self.cget("bg")), "", INK

    def line_text(self, text, face, max_width):
        if face.measure(text) <= max_width:
            return text
        while text and face.measure(text + "…") > max_width:
            text = text[:-1]
        return text + "…"

    def paint(self, event=None, *, transition_from=None):
        self.animation.cancel()
        self.delete("all")
        self.face_images = ()
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            return
        base, border, foreground = self.palette()
        if self.focused and not self.disabled:
            border = ACCENT
        radius = min(w, h) // 2 if self.kind == "question" else px(self, 8)
        background = self.cget("bg")
        colors = [base]
        if transition_from and transition_from != base:
            colors = [blend(transition_from, base, i / 6) for i in range(7)]
        faces = self.face_images = tuple(
            ImageTk.PhotoImage(button_face(w, h, radius, color, border, background), master=self)
            for color in colors
        )
        item = self.create_image(0, 0, anchor="nw", image=faces[0])
        self.fill_color = colors[0]
        if len(faces) > 1:
            def frame(t):
                index = min(len(colors) - 1, round(t * (len(colors) - 1)))
                self.itemconfigure(item, image=faces[index])
                self.fill_color = colors[index]

            self.animation.play(120, frame, lambda: setattr(self, "face_images", (faces[-1],)))
        self.paint_symbol(self, w, h, foreground)
        if self.kind == "row":
            margin = px(self, 11)
            room = w - 3 * margin - px(self, 12)
            self.create_text(margin, h / 2 - px(self, 8), anchor="w", fill=INK,
                             font=self.typeface, text=self.line_text(self.title, self.typeface, room))
            self.create_text(margin, h / 2 + px(self, 11), anchor="w", fill=MUTED,
                             font=self.small, text=self.line_text(self.subtext, self.small, room))
        elif not (self.icon or self.dot_size):
            self.create_text(w / 2, h / 2, text=self.title, fill=foreground, font=self.typeface)
        if self.pressed:
            for item in self.find_all()[1:]:
                self.move(item, 0, px(self, 1))

    def paint_symbol(self, surface, w, h, foreground):
        if self.kind == "row":
            size = px(self, 13)
            draw_icon(surface, "chevron", w - px(self, 11) - size, (h - size) / 2, size,
                      ACCENT_HOVER if self.selected else WEAK)
        elif self.icon:
            size = px(self, 17)
            draw_icon(surface, self.icon, (w - size) / 2, (h - size) / 2, size, foreground)
        elif self.dot_size:
            radius = px(self, self.dot_size) / 2 * (0.84 if self.pressed else 1)
            if self.selected:
                ring = radius + px(self, 4)
                surface.create_oval(w / 2 - ring, h / 2 - ring, w / 2 + ring, h / 2 + ring,
                                    outline=ACCENT, width=max(1, px(self, 1)))
            surface.create_oval(w / 2 - radius, h / 2 - radius, w / 2 + radius, h / 2 + radius,
                                outline="", fill=self.dot or foreground)


def raster_icon(canvas, name, size, color):
    w, h = canvas.winfo_width(), canvas.winfo_height()
    if min(w, h) < 4:
        return
    canvas.delete("all")
    raster = Raster(w, h, canvas.cget("bg"))
    draw_icon(raster, name, (w - size) / 2, (h - size) / 2, size, color)
    raster.place(canvas)


def show_floating(window, x, y):
    window.animation = Animation(window)
    window.attributes("-alpha", 0)
    window.deiconify()

    def frame(t):
        window.attributes("-alpha", t)
        window.geometry(f"+{x}+{y + round(px(window, 6) * (1 - t))}")

    window.animation.play(140, frame)


def hide_floating(window):
    opacity = float(window.attributes("-alpha"))
    window.animation.play(100, lambda t: window.attributes("-alpha", opacity * (1 - t)), window.destroy)


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.timer = self.window = None
        widget.bind("<Enter>", self.schedule, add="+")
        for event in ("<Leave>", "<ButtonPress-1>", "<Destroy>"):
            widget.bind(event, self.hide, add="+")

    def schedule(self, event):
        self.hide()
        self.timer = self.widget.after(600, self.show)

    def show(self):
        self.timer = None
        self.window = tk.Toplevel(self.widget)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        message = tk.Label(self.window, bg=INK, fg=WHITE, text=self.text,
                           font=(CHINESE, 9), padx=8, pady=4)
        message.pack()
        self.window.update_idletasks()
        x = min(self.widget.winfo_rootx(), self.widget.winfo_screenwidth() - self.window.winfo_reqwidth() - 6)
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
        show_floating(self.window, max(0, x), max(0, y))

    def hide(self, event=None):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.window is not None:
            window, self.window = self.window, None
            if event is not None and event.type == tk.EventType.Destroy:
                window.destroy()
            else:
                hide_floating(window)


class Scrollbar(tk.Canvas):
    """An inset, rounded vertical thumb without track or arrow buttons."""

    def __init__(self, parent, command, *, wheel=None):
        super().__init__(parent, bg=parent.cget("bg"), width=px(parent, 10), bd=0,
                         highlightthickness=0, takefocus=False)
        self.command = command
        self.first, self.last = 0, 1
        self.active = False
        self.grab_offset = None
        self.bind("<Configure>", self.paint)
        self.bind("<Enter>", lambda event: self.hover(True))
        self.bind("<Leave>", lambda event: self.hover(False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<MouseWheel>", wheel or self.wheel)

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self.paint()

    def hover(self, active):
        self.active = active
        self.paint()

    def thumb(self):
        inset = px(self, 4)
        span = max(1, self.winfo_height() - 2 * inset)
        size = min(span, max(px(self, 26), span * (self.last - self.first)))
        travel = span - size
        first = inset + travel * self.first / max(1e-8, 1 - (self.last - self.first))
        return first, size, inset, travel

    def paint(self, event=None):
        self.delete("all")
        if self.last - self.first >= 0.9999 or self.winfo_height() <= px(self, 8):
            return
        x = self.winfo_width() / 2
        radius = px(self, 6) / 2
        y, size, _, _ = self.thumb()
        color = "#8e8e93" if self.active else "#d1d1d6"
        rounded(self, x - radius, y, x + radius, y + size, radius, fill=color, outline="")

    def press(self, event):
        y, size, _, _ = self.thumb()
        self.grab_offset = event.y - y if y <= event.y <= y + size else size / 2
        self.drag(event)

    def drag(self, event):
        _, _, inset, travel = self.thumb()
        if self.grab_offset is not None and travel > 0:
            fraction = (event.y - self.grab_offset - inset) / travel
            self.command("moveto", min(1, max(0, fraction)) * (1 - self.last + self.first))

    def release(self, event):
        self.grab_offset = None

    def wheel(self, event):
        if event.delta:
            step = max(1, abs(event.delta) // 120)
            self.command("scroll", step if event.delta < 0 else -step, "units")
        return "break"

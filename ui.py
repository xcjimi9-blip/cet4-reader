"""Tk widgets and shared visual tokens for the Windows reader."""
import ctypes
import math
import sys
import tkinter as tk
from tkinter import font

from ui_raster import CardRaster, Raster


BG = "#f5f5f7"
BAR = "#fbfbfc"
WHITE = "#ffffff"
INK = "#1d1d1f"
MUTED = "#6e6e73"
WEAK = "#aeaeb2"
LINE = "#eeeeef"
SLOT = "#ebebee"
ACCENT = "#16805c"
ACCENT_HOVER = "#126b4d"
WASH = "#ecf5f2"
WASH_LINE = "#b8d6ca"
GOOD = "#136651"
BAD = "#a32732"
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
    def __init__(self, parent, *, outer=BG, fill=WHITE, radius=15, padding=12, inset_x=None,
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
    width = unit * 1.9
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
    elif name == "chevron":
        line(9, 6, 15, 12, 9, 18)
    elif name == "book":
        line(12, 6, 9, 4, 3, 4, 3, 19, 9, 19, 12, 21, 15, 19, 21, 19, 21, 4, 15, 4, 12, 6, 12, 21)
    elif name == "detail":
        line(3, 5, 21, 5, 21, 19, 3, 19, 3, 5)
        line(10, 5, 10, 19)


class Button(tk.Canvas):
    """A rounded button with stable keyboard, pointer and Tk command behavior."""

    def __init__(self, parent, text="", command=None, *, kind="secondary", selected=False,
                 icon=None, dot=None, dot_size=None, subtext="", english=False, tooltip=None):
        super().__init__(parent, bg=parent.cget("bg"), bd=0, highlightthickness=0, takefocus=True)
        self.title, self.command, self.kind = text, command, kind
        self.selected, self.icon = selected, icon
        self.dot, self.dot_size, self.subtext = dot, dot_size, subtext
        self.disabled = self.hovered = self.pressed = self.focused = False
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

    def measure(self):
        if self.kind == "row":
            width, height = px(self, 160), px(self, 59)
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
            self.paint()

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
        if self.kind == "segment":
            return (WHITE if self.selected else "#f3f3f5" if hover else SLOT), (LINE if self.selected else ""), INK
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

    def paint(self, event=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            return
        base, border, foreground = self.palette()
        if self.focused and not self.disabled:
            border = ACCENT
        raster = Raster(w, h, self.cget("bg"))
        if self.kind == "segment" and self.selected:
            raster.rounded(0, 1, w - 1, h - 1, px(self, 8), fill="#dedee2")
        raster.rounded(1, 1, w - 2, h - 2, px(self, 9), fill=base, outline=border)
        self.paint_symbol(raster, w, h, foreground)
        raster.place(self)
        if self.kind == "row":
            margin = px(self, 11)
            room = w - 3 * margin - px(self, 12)
            self.create_text(margin, h / 2 - px(self, 8), anchor="w", fill=INK,
                             font=self.typeface, text=self.line_text(self.title, self.typeface, room))
            self.create_text(margin, h / 2 + px(self, 11), anchor="w", fill=MUTED,
                             font=self.small, text=self.line_text(self.subtext, self.small, room))
        elif not (self.icon or self.dot_size):
            self.create_text(w / 2, h / 2, text=self.title, fill=foreground, font=self.typeface)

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
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        message = tk.Label(self.window, bg=INK, fg=WHITE, text=self.text,
                           font=(CHINESE, 9), padx=8, pady=4)
        message.pack()
        self.window.update_idletasks()
        x = min(self.widget.winfo_rootx(), self.widget.winfo_screenwidth() - self.window.winfo_reqwidth() - 6)
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
        self.window.geometry(f"+{max(0, x)}+{max(0, y)}")

    def hide(self, event=None):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


class Scrollbar(tk.Canvas):
    """An inset, rounded vertical thumb without track or arrow buttons."""

    def __init__(self, parent, command):
        super().__init__(parent, bg=parent.cget("bg"), width=px(parent, 12), bd=0,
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
        self.bind("<MouseWheel>", self.wheel)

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
        radius = px(self, 6 if self.active else 4) / 2
        y, size, _, _ = self.thumb()
        color = "#949499" if self.active else "#c9c9cd"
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

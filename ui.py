"""Tk widgets and shared visual tokens for the Windows reader."""
import ctypes
import math
import sys
import time
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from tkinter import font

from PIL import Image, ImageDraw, ImageTk

from ui_raster import CardRaster, Raster, corner_photos, place_corners
from win_accessibility import accessibility


NUMBER_FONT = "Segoe UI"
CHINESE = "Microsoft YaHei UI"
ENGLISH = "Georgia"

LIGHT_PALETTE = {
    "BG": "#f5f5f7",
    "BAR": "#f8f8fa",
    "WHITE": "#ffffff",
    "INK": "#1d1d1f",
    "MUTED": "#6e6e73",
    "WEAK": "#aeaeb2",
    "LINE": "#e5e5ea",
    "SLOT": "#e9e9ee",
    "SWITCH_OFF": "#d1d1d6",
    "SIDEBAR": "#f9f9fb",
    "ROW_SELECTED": "#e6f2ed",
    "SELECTION": "#d4ebe1",
    "MARKER": "#fef0b2",
    "EVIDENCE": "#e8f2ff",
    "EVIDENCE_LINE": "#7998ba",
    "EXPLANATION": "#f7f8fa",
    "EXPLANATION_BAR": "#b2d3c5",
    "ACCENT": "#16805c",
    "ACCENT_HOVER": "#126b4d",
    "ACCENT_TEXT": "#126b4d",
    "INLINE_GREEN": "#126b4d",
    "SCROLL_THUMB": "#85858c",
    "WASH": "#ecf5f2",
    "WASH_HOVER": "#dfeee9",
    "WASH_LINE": "#b8d6ca",
    "GOOD": "#136651",
    "GOOD_SOLID": "#136651",
    "BAD": "#a32732",
    "BAD_SOLID": "#a32732",
    "DESTRUCTIVE_HOVER": "#8c1f29",
    "GOOD_WASH": "#eaf6f0",
    "BAD_WASH": "#fdf0f1",
    "HOVER_SECONDARY": "#f0f0f2",
    "HOVER_GHOST": "#f1f1f3",
    "DOT_SELECTED_BG": "#ededf0",
    "DOT_SELECTED_RING": "#8e8e93",
    "BADGE_OUTLINE": "#d1d1d6",
    "HANDLE": "#c7c7cc",
    "SHADOW_OUTER": "#eeeeef",
    "SHADOW_INNER": "#e8e8eb",
}

DARK_PALETTE = {
    "BG": "#1c1c1e",
    "BAR": "#242426",
    "WHITE": "#2c2c2e",
    "INK": "#f5f5f7",
    "MUTED": "#98989f",
    "WEAK": "#6e6e75",
    "LINE": "#3d3d41",
    "SLOT": "#3a3a3c",
    "SWITCH_OFF": "#48484a",
    "SIDEBAR": "#252528",
    "ROW_SELECTED": "#213d34",
    "SELECTION": "#295244",
    "MARKER": "#5c4d16",
    "EVIDENCE": "#1e344d",
    "EVIDENCE_LINE": "#6494c7",
    "EXPLANATION": "#232326",
    "EXPLANATION_BAR": "#366b58",
    "ACCENT": "#1a8761",
    "ACCENT_HOVER": "#219c71",
    "ACCENT_TEXT": "#52d6a4",
    "INLINE_GREEN": "#5adbb0",
    "SCROLL_THUMB": "#7c7c84",
    "WASH": "#1d352d",
    "WASH_HOVER": "#244339",
    "WASH_LINE": "#2d5447",
    "GOOD": "#52d6a4",
    "GOOD_SOLID": "#197a5e",
    "BAD": "#ff6961",
    "BAD_SOLID": "#c9343b",
    "DESTRUCTIVE_HOVER": "#df424a",
    "GOOD_WASH": "#1c362d",
    "BAD_WASH": "#3b2023",
    "HOVER_SECONDARY": "#363639",
    "HOVER_GHOST": "#38383b",
    "DOT_SELECTED_BG": "#3a3a3e",
    "DOT_SELECTED_RING": "#98989f",
    "BADGE_OUTLINE": "#545458",
    "HANDLE": "#636366",
    "SHADOW_OUTER": "#141416",
    "SHADOW_INNER": "#101012",
}

DARK_MODE = False
BG = BAR = WHITE = INK = MUTED = WEAK = LINE = SLOT = SWITCH_OFF = SIDEBAR = ""
ROW_SELECTED = SELECTION = MARKER = EVIDENCE = EVIDENCE_LINE = EXPLANATION = EXPLANATION_BAR = ""
ACCENT = ACCENT_HOVER = ACCENT_TEXT = INLINE_GREEN = SCROLL_THUMB = ""
WASH = WASH_HOVER = WASH_LINE = GOOD = GOOD_SOLID = BAD = BAD_SOLID = DESTRUCTIVE_HOVER = ""
GOOD_WASH = BAD_WASH = HOVER_SECONDARY = HOVER_GHOST = DOT_SELECTED_BG = DOT_SELECTED_RING = ""
BADGE_OUTLINE = HANDLE = SHADOW_OUTER = SHADOW_INNER = ""


def system_dark_mode():
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except OSError:
        return False


def set_theme(dark=None):
    global DARK_MODE
    DARK_MODE = system_dark_mode() if dark is None else bool(dark)
    palette = DARK_PALETTE if DARK_MODE else LIGHT_PALETTE
    globals().update(palette)
    button_face.cache_clear()
    icon_image.cache_clear()
    return DARK_MODE


def px(widget, value):
    return round(widget.winfo_fpixels("1i") * value / 96)


def tk_points(widget, points, *, pixels=False):
    if pixels or points % 1:
        return -max(1, px(widget, points * 96 / 72))
    return int(points)


def animations_enabled():
    if sys.platform != "win32":
        return True
    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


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


def apply_window_theme(root):
    if sys.platform != "win32":
        return
    build = sys.getwindowsversion().build
    if build < 19041:
        return
    from ctypes import wintypes

    root.update_idletasks()
    ancestor = ctypes.windll.user32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    window = ancestor(root.winfo_id(), 2)
    if not window:
        return
    set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
    set_attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    dark_flag = wintypes.DWORD(1 if DARK_MODE else 0)
    set_attribute(window, 20, ctypes.byref(dark_flag), ctypes.sizeof(dark_flag))
    if build >= 22000:
        for attribute, color in ((35, BAR), (36, INK)):
            colorref = wintypes.DWORD(int.from_bytes(bytes.fromhex(color[1:]), "little"))
            set_attribute(window, attribute, ctypes.byref(colorref), ctypes.sizeof(colorref))


light_caption = apply_window_theme


def render_app_icon(size):
    scale = 4
    dim = size * scale
    image = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad = max(1, round(dim * 0.04))
    radius = round((dim - 2 * pad) * 0.225)
    # Soft layered green tile with subtle top highlight.
    draw.rounded_rectangle((pad, pad, dim - 1 - pad, dim - 1 - pad), radius=radius,
                           fill="#16805c", outline="#1e9c71", width=max(1, round(scale * 0.8)))
    inner_pad = pad + round(dim * 0.03)
    draw.rounded_rectangle((inner_pad, inner_pad, dim - 1 - inner_pad, round(dim * 0.52)),
                           radius=max(1, radius - round(dim * 0.03)), fill="#1a8e67")

    # Crisp white open-book glyph centered inside the tile.
    unit = (dim - 2 * pad) / 24
    ox = oy = pad
    stroke = max(2, round(unit * 1.85))

    def pts(*coords):
        return [(ox if i % 2 == 0 else oy) + v * unit for i, v in enumerate(coords)]

    pts_book = pts(12, 6.4, 9.0, 4.6, 4.2, 4.6, 4.2, 18.4, 9.0, 18.4, 12, 20.2,
                   15.0, 18.4, 19.8, 18.4, 19.8, 4.6, 15.0, 4.6, 12, 6.4)
    draw.line(pts_book, fill="#ffffff", width=stroke, joint="curve")
    spine = pts(12, 6.4, 12, 20.2)
    draw.line(spine, fill="#ffffff", width=stroke)
    r = (stroke - 1) / 2
    for x, y in (pts_book[:2], pts_book[-2:], spine[:2], spine[-2:]):
        draw.ellipse((x - r, y - r, x + r, y + r), fill="#ffffff")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def ensure_app_icon(path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    sizes = (16, 24, 32, 48, 64, 128, 256)
    frames = [render_app_icon(s) for s in sizes]
    frames[-1].save(target, format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    return target


def apply_app_icon(root, ico_path=None):
    photos = tuple(ImageTk.PhotoImage(render_app_icon(size), master=root) for size in (16, 32, 48, 64))
    root._app_icon_photos = photos
    root.iconphoto(True, *photos)
    if sys.platform == "win32" and ico_path is not None and Path(ico_path).exists():
        try:
            root.iconbitmap(default=str(ico_path))
        except tk.TclError:
            pass


class Card(tk.Frame):
    def __init__(self, parent, *, outer=None, fill=None, radius=14, padding=12, inset_x=None,
                 shadow=True, keyed=False, elevation=None, matte=None):
        outer = BG if outer is None else outer
        fill = WHITE if fill is None else fill
        super().__init__(parent, bg=outer, bd=0)
        if elevation is None:
            elevation = "card" if shadow else "none"
        self.elevation = elevation
        self.shadow = elevation != "none"
        self.frame_color, self.radius = fill, px(self, radius)
        self.keyed = keyed
        self.matte = matte
        self.corner_tiles = None
        self._tile_theme = None
        self._rect_items = ()
        self._corner_items = ()
        self._paint_key = None
        self.background = tk.Canvas(self, bg=outer, bd=0, highlightthickness=0, takefocus=False)
        self.background.place(x=0, y=0, relwidth=1, relheight=1)
        pad_x = px(self, padding if inset_x is None else inset_x)
        pad_y = px(self, padding)
        extra_x = px(self, 3) if elevation == "floating" else 0
        extra_bottom = px(self, 4) if elevation == "floating" else 0
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=pad_x + extra_x,
                       pady=(pad_y + (px(self, 1) if elevation == "floating" else 0), pad_y + extra_bottom))
        self.background.bind("<Configure>", self.paint)

    def paint(self, event):
        canvas = self.background
        w, h = event.width, event.height
        if min(w, h) < 8:
            canvas.delete("all")
            self._rect_items = ()
            self._corner_items = ()
            self._paint_key = None
            return
        outer = canvas.cget("bg")
        theme_key = (outer, self.frame_color, LINE, SHADOW_OUTER, SHADOW_INNER, DARK_MODE)
        paint_key = (w, h, theme_key)
        if paint_key == self._paint_key:
            return
        self._paint_key = paint_key
        tile = self.radius + (9 if self.elevation == "floating" else 5)
        if not self.keyed and self.elevation != "floating" and min(w, h) >= 2 * tile:
            if self.corner_tiles is None or self._tile_theme != theme_key:
                sample = CardRaster(2 * tile, 2 * tile, outer)
                self.draw_face(sample, 2 * tile, 2 * tile)
                self.corner_tiles = corner_photos(canvas, sample.image, tile)
                self._tile_theme = theme_key
                self._rect_items = ()
                self._corner_items = ()
            bottom = h - (5 if self.shadow else 1)
            rect_specs = []
            if self.shadow:
                rect_specs.append((0, 3, w - 1, h - 1, SHADOW_OUTER))
                rect_specs.append((1, 2, w - 2, h - 3, SHADOW_INNER))
            rect_specs.append((1, 0, w - 2, bottom, LINE))
            rect_specs.append((2, 1, w - 3, bottom - 1, self.frame_color))
            corner_coords = ((0, 0), (w, 0), (0, h), (w, h))
            if len(self._rect_items) == len(rect_specs) and len(self._corner_items) == 4:
                for item, (x1, y1, x2, y2, _) in zip(self._rect_items, rect_specs):
                    canvas.coords(item, x1, y1, x2, y2)
                for item, (cx, cy) in zip(self._corner_items, corner_coords):
                    canvas.coords(item, cx, cy)
                return
            canvas.delete("all")
            self._rect_items = tuple(
                canvas.create_rectangle(x1, y1, x2, y2, fill=color, outline="")
                for x1, y1, x2, y2, color in rect_specs
            )
            self._corner_items = tuple(
                canvas.create_image(cx, cy, image=photo, anchor=anchor)
                for photo, (cx, cy), anchor in zip(self.corner_tiles, corner_coords, ("nw", "ne", "sw", "se"))
            )
            return
        canvas.delete("all")
        self._rect_items = ()
        self._corner_items = ()
        raster = Raster(w, h) if (self.keyed or self.elevation == "floating") else CardRaster(w, h, outer)
        if not self.keyed and isinstance(raster, Raster):
            raster = Raster(w, h, outer)
        self.draw_face(raster, w, h)
        if self.keyed:
            raster.place(canvas, key=outer, matte=self.matte or WHITE)
        else:
            raster.place(canvas)

    def draw_face(self, raster, w, h):
        if self.elevation == "floating":
            if DARK_MODE:
                layers = (
                    (0, 3, w - 1, h - 1, self.radius + 3, "#09090b66"),
                    (1, 3, w - 2, h - 2, self.radius + 2, "#09090b99"),
                    (2, 2, w - 3, h - 4, self.radius + 1, "#09090bcc"),
                )
            else:
                layers = (
                    (0, 3, w - 1, h - 1, self.radius + 3, "#1d1d1f14"),
                    (1, 3, w - 2, h - 2, self.radius + 2, "#1d1d1f21"),
                    (2, 2, w - 3, h - 4, self.radius + 1, "#1d1d1f2e"),
                )
            for x1, y1, x2, y2, r, shade in layers:
                raster.rounded(x1, y1, x2, y2, r, fill=shade)
            border = "#525257" if DARK_MODE else "#d8d8de"
            raster.rounded(3, 1, w - 4, h - 6, self.radius, fill=self.frame_color, outline=border)
            return
        if self.shadow:
            raster.rounded(0, 3, w - 1, h - 1, self.radius, fill=SHADOW_OUTER)
            raster.rounded(1, 2, w - 2, h - 3, self.radius, fill=SHADOW_INNER)
        raster.rounded(1, 0, w - 2, h - (5 if self.shadow else 1), self.radius,
                       fill=self.frame_color, outline=LINE)


class ContextMenu(tk.Toplevel):
    def __init__(self, owner, groups, x, y, *, from_keyboard=False):
        super().__init__(owner)
        self.withdraw()
        self.overrideredirect(True)
        self.transient(owner.winfo_toplevel())
        self.owner = owner
        from ink import TRANSPARENT_COLOR

        keyed = sys.platform == "win32"
        outer = TRANSPARENT_COLOR if keyed else BG
        self.configure(bg=outer)
        if keyed:
            self.attributes("-transparentcolor", outer)
        card = Card(self, outer=outer, radius=12, padding=7, elevation="floating", keyed=keyed, matte=WHITE)
        card.pack(fill="both", expand=True)
        self.items = []
        for index, group in enumerate(group for group in groups if group):
            if index:
                tk.Frame(card.body, bg=LINE, height=1).pack(fill="x", padx=px(card, 5), pady=px(card, 3))
            for title, action in group:
                item = tk.Button(card.body, text=title, command=lambda run=action: self.run(run),
                                 font=(CHINESE, 10), anchor="w", width=14,
                                 bg=WHITE, fg=INK, activebackground=WASH, activeforeground=ACCENT_TEXT,
                                 bd=0, relief="flat", highlightthickness=max(1, px(card, 1)),
                                 highlightbackground=WHITE, highlightcolor=ACCENT_TEXT,
                                 padx=px(card, 10), pady=px(card, 5))
                item.pack(fill="x")
                item.bind("<Enter>", lambda event: event.widget.focus_set())
                item.bind("<FocusIn>", lambda event: event.widget.configure(bg=WASH))
                item.bind("<FocusOut>", lambda event: event.widget.configure(bg=WHITE))
                item.bind("<Return>", lambda event: event.widget.invoke())
                self.items.append(item)
        self.bind("<Down>", lambda event: self.move(1))
        self.bind("<Up>", lambda event: self.move(-1))
        self.bind("<Tab>", lambda event: self.move(1))
        self.bind("<Shift-Tab>", lambda event: self.move(-1))
        self.bind("<Escape>", lambda event: self.dismiss())
        self.bind("<ButtonPress>", self.outside)
        self.bind("<FocusOut>", lambda event: self.owner.after_idle(self.check_focus))
        self.update_idletasks()
        root = owner.winfo_toplevel()
        edge = px(root, 5)
        left, top = root.winfo_rootx() + edge, root.winfo_rooty() + edge
        right, bottom = left + root.winfo_width() - 2 * edge, top + root.winfo_height() - 2 * edge
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        if x + width > right:
            x -= width
        if y + height > bottom:
            y -= height
        x, y = max(left, min(right - width, x)), max(top, min(bottom - height, y))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()
        self.update_idletasks()
        self.grab_set()
        (self.items[0] if from_keyboard else self).focus_force()

    def move(self, delta):
        focus = self.focus_get()
        index = self.items.index(focus) + delta if focus in self.items else (0 if delta > 0 else -1)
        self.items[index % len(self.items)].focus_set()
        return "break"

    def run(self, action):
        self.dismiss()
        action()
        return "break"

    def outside(self, event):
        if event.widget is self and not (0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()):
            return self.dismiss()
        return None

    def check_focus(self):
        if self.winfo_exists() and self.focus_get() not in (self, *self.items):
            self.dismiss(restore_focus=False)

    def dismiss(self, *, restore_focus=True):
        self.destroy()
        if restore_focus and self.owner.winfo_viewable():
            self.owner.focus_force()
        return "break"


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
    elif name == "clear":
        canvas.create_oval(x + 2 * unit, y + 2 * unit, x + 22 * unit, y + 22 * unit,
                           fill=color, outline="")
        inner = WHITE if not DARK_MODE else INK
        cross_w = max(1, thickness * 0.9)
        for x1, y1, x2, y2 in ((8.5, 8.5, 15.5, 15.5), (15.5, 8.5, 8.5, 15.5)):
            canvas.create_line(x + x1 * unit, y + y1 * unit, x + x2 * unit, y + y2 * unit,
                               fill=inner, width=cross_w, capstyle="round")
    elif name == "check":
        line(5, 12.5, 10, 17.5, 19, 7)
    elif name == "cross":
        line(7, 7, 17, 17)
        line(17, 7, 7, 17)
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
    progress = max(0.0, min(1.0, progress))
    start = bytes.fromhex(first[1:7])
    end = bytes.fromhex(last[1:7])
    return "#" + bytes(round(a + (b - a) * progress) for a, b in zip(start, end)).hex()


def rubberband(overshoot, dimension, constant=0.55):
    """Progressive boundary resistance modeled on Apple's fluid interface curve."""
    dim = max(1.0, float(dimension))
    return (overshoot * dim * constant) / (dim + constant * abs(overshoot))


class Animation:
    def __init__(self, widget):
        self.widget, self.job = widget, None
        self.spring_value = None
        self.spring_velocity = 0.0
        widget.bind("<Destroy>", self.dispose, add="+")

    def dispose(self, event):
        self.cancel()
        self.widget = None

    def cancel(self):
        if self.job is not None and self.widget is not None:
            self.widget.after_cancel(self.job)
            self.job = None
        self.spring_velocity = 0.0

    def play(self, duration, frame, done=None):
        self.cancel()
        if duration <= 0 or not animations_enabled():
            frame(1)
            if done is not None:
                done()
            return
        start = time.perf_counter()

        def step():
            self.job = None
            time_elapsed = (time.perf_counter() - start) * 1000
            progress = min(1, time_elapsed / duration)
            frame(1 - (1 - progress) ** 3)
            if progress < 1 and self.widget is not None:
                self.job = self.widget.after(16, step)
            elif done is not None:
                done()

        step()

    def play_spring(self, start, target, frame, *, damping=1.0, response=0.28, initial_velocity=0.0, done=None):
        active = self.job is not None and self.spring_value is not None
        pos = self.spring_value if active else float(start)
        vel = self.spring_velocity if active else float(initial_velocity)
        if self.job is not None and self.widget is not None:
            self.widget.after_cancel(self.job)
            self.job = None
        if not animations_enabled() or abs(target - pos) < 1e-5 and abs(vel) < 1e-5:
            self.spring_value = float(target)
            self.spring_velocity = 0.0
            frame(self.spring_value, 1.0)
            if done is not None:
                done()
            return
        omega = 2 * math.pi / max(0.08, response)
        span = abs(target - pos) or 1.0
        tol_pos = max(0.002, span * 0.003)
        tol_vel = max(0.02, span * 0.04)
        initial = pos
        last_time = time.perf_counter()

        def step():
            nonlocal pos, vel, last_time
            self.job = None
            now = time.perf_counter()
            dt = min(0.032, max(0.004, now - last_time))
            last_time = now
            for _ in range(2):
                sub = dt / 2
                accel = -omega * omega * (pos - target) - 2 * damping * omega * vel
                vel += accel * sub
                pos += vel * sub
            self.spring_value = pos
            self.spring_velocity = vel
            progress = 1.0 if target == initial else max(0.0, min(1.2, (pos - initial) / (target - initial)))
            if abs(target - pos) <= tol_pos and abs(vel) <= tol_vel:
                self.spring_value = float(target)
                self.spring_velocity = 0.0
                frame(self.spring_value, 1.0)
                if done is not None:
                    done()
                return
            frame(pos, min(1.0, max(0.0, progress)))
            if self.widget is not None:
                self.job = self.widget.after(16, step)

        self.spring_value = pos
        if active:
            frame(pos, 0.0)
            if self.widget is not None:
                self.job = self.widget.after(16, step)
        else:
            step()


@lru_cache(maxsize=256)
def button_face(width, height, radius, fill, outline, background, ring=0):
    surface = CardRaster(width, height, background)
    if ring:
        surface.rounded(1, 1, width - 1, height - 1, radius, fill=outline)
        region = 1 + ring
        surface.rounded(region, region, width - region, height - region, max(0, radius - ring), fill=fill)
    else:
        surface.rounded(1, 1, width - 1, height - 1, radius, fill=fill, outline=outline)
    return surface.image


class SegmentedControl(tk.Canvas):
    def __init__(self, parent, choices, command, *, item_fonts=None, bg=None):
        super().__init__(parent, background=bg or parent.cget("bg"), highlightthickness=0, takefocus=True, bd=0)
        self.choices = dict(choices)
        self.keys = tuple(self.choices)
        self.command = command
        self.active = self.position = None
        self.focus_slot = 0
        self.face = font.Font(self, family=CHINESE, size=10)
        self.custom_fonts = {}
        if item_fonts:
            for key, spec in item_fonts.items():
                self.custom_fonts[key] = font.Font(self, family=spec[0], size=spec[1])
        self.padding = px(self, 3)
        widths = [
            (self.custom_fonts.get(k) or self.face).measure(title)
            for k, title in self.choices.items()
        ]
        self.item_width = (max(widths) if widths else px(self, 40)) + px(self, 24)
        self.item_height = max(px(self, 29), self.face.metrics("linespace") + px(self, 8))
        self.configure(width=self.item_width * len(self.choices) + 2 * self.padding,
                       height=self.item_height + 2 * self.padding)
        tray_width, tray_height = int(self.cget("width")), int(self.cget("height"))
        tray = Raster(tray_width, tray_height, self.cget("bg"))
        tray.rounded(0, 0, tray_width - 1, tray_height - 1, px(self, 10), fill=SLOT)
        tray.place(self)
        p = self.padding
        pill = Raster(self.item_width, self.item_height + px(self, 1))
        pill.rounded(0, px(self, 1), self.item_width - 1, self.item_height, px(self, 8), fill=LINE)
        pill.rounded(0, 0, self.item_width - 1, self.item_height - 1, px(self, 8), fill=WHITE)
        self.pill_image = pill.photo(self)
        self.pill = self.create_image(p, p, anchor="nw", image=self.pill_image)
        self.labels = [
            self.create_text(
                p + (index + .5) * self.item_width, p + self.item_height / 2,
                text=title, font=self.custom_fonts.get(key) or self.face, fill=MUTED,
            )
            for index, (key, title) in enumerate(self.choices.items())
        ]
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
        self.custom_fonts.clear()

    def click(self, event):
        index = int((event.x - self.padding) // self.item_width)
        if 0 <= index < len(self.keys):
            self.focus_slot = index
            self.focus_set()
            self.invoke(self.keys[index])

    def invoke(self, key):
        self.select(key)
        if self.command is not None:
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
        if key not in self.keys:
            self.animation.cancel()
            self.position = None
            self.itemconfigure(self.pill, state="hidden")
            for label in self.labels:
                self.itemconfigure(label, fill=MUTED)
            return
        index = self.keys.index(key)
        target = float(index * self.item_width)
        self.focus_slot = index
        start = self.position
        colors = [self.itemcget(label, "fill") for label in self.labels]
        self.itemconfigure(self.pill, state="normal")

        def apply_pos(next_x, progress):
            self.position = next_x
            self.coords(self.pill, self.padding + next_x, self.padding)
            for i, label in enumerate(self.labels):
                self.itemconfigure(label, fill=blend(colors[i], INK if i == index else MUTED, progress))

        if start is None:
            self.animation.cancel()
            apply_pos(target, 1.0)
        else:
            self.animation.play_spring(start, target, apply_pos, damping=1.0, response=0.26)
        self.focus_ring()


class Slider(tk.Canvas):
    """Apple-style rounded progress slider with 18px shadowed thumb and 1:1 tracking."""

    def __init__(self, parent, low, high, value=None, command=None, *, step=0.5, variable=None, bg=None):
        super().__init__(parent, bg=bg or parent.cget("bg"), height=px(parent, 26),
                         bd=0, highlightthickness=0, takefocus=True, cursor="hand2")
        self.low, self.high, self.step = float(low), float(high), float(step)
        self.variable = variable
        self.command = command
        initial = variable.get() if variable is not None and value is None else (low if value is None else value)
        self._value = self._clamp(initial)
        self._display_value = self._value
        if variable is not None:
            variable.set(self._value)
        self.grab_offset = None
        self.hovered = self.focused = False
        self.thumb_photo = self.track_photo = None
        self._paint_key = None
        self.animation = Animation(self)
        self.bind("<Configure>", self.paint)
        self.bind("<Enter>", lambda e: self._set_state("hovered", True))
        self.bind("<Leave>", lambda e: self._set_state("hovered", False))
        self.bind("<FocusIn>", lambda e: self._set_state("focused", True))
        self.bind("<FocusOut>", lambda e: self._set_state("focused", False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Left>", lambda e: self.step_by(-1))
        self.bind("<Down>", lambda e: self.step_by(-1))
        self.bind("<Right>", lambda e: self.step_by(1))
        self.bind("<Up>", lambda e: self.step_by(1))

    def _clamp(self, raw):
        snapped = round((float(raw) - self.low) / self.step) * self.step + self.low
        return round(max(self.low, min(self.high, snapped)), 4)

    def _set_state(self, attr, val):
        if getattr(self, attr) != val:
            setattr(self, attr, val)
            self.paint()

    def get(self):
        return self._value

    def set(self, value, *, notify=True, animate=False):
        clamped = self._clamp(value)
        changed = clamped != self._value
        self._value = clamped
        if self.variable is not None and self.variable.get() != clamped:
            self.variable.set(clamped)
        if animate and animations_enabled() and abs(clamped - self._display_value) > 1e-4:
            self.animation.play_spring(
                self._display_value, clamped,
                lambda pos, _: (setattr(self, "_display_value", max(self.low, min(self.high, pos))), self.paint()),
                damping=1.0, response=0.20,
            )
        else:
            self.animation.cancel()
            self._display_value = clamped
            self.paint()
        if changed and notify and self.command is not None:
            self.command(clamped)

    def step_by(self, count):
        self.set(self._value + count * self.step, animate=True)
        return "break"

    def _metrics(self):
        w = max(px(self, 60), self.winfo_width())
        h = max(px(self, 24), self.winfo_height())
        knob_r = px(self, 9)
        pad = knob_r + px(self, 3)
        span = max(1, w - 2 * pad)
        frac = 0.0 if self.high <= self.low else (self._display_value - self.low) / (self.high - self.low)
        cx = pad + frac * span
        return w, h, pad, span, cx, h / 2, knob_r

    def press(self, event):
        self.focus_set()
        _, _, pad, span, cx, _, knob_r = self._metrics()
        if abs(event.x - cx) <= knob_r + px(self, 2):
            self.animation.cancel()
            self.grab_offset = event.x - cx
        else:
            self.grab_offset = 0.0
            self._update_from_x(event.x, pad, span, animate=True)
        self.paint()
        return "break"

    def drag(self, event):
        if self.grab_offset is not None:
            _, _, pad, span, _, _, _ = self._metrics()
            self._update_from_x(event.x - self.grab_offset, pad, span, animate=False)
        return "break"

    def release(self, event):
        self.grab_offset = None
        self.paint()
        return "break"

    def _update_from_x(self, x, pad, span, *, animate=False):
        frac = max(0.0, min(1.0, (x - pad) / max(1, span)))
        self.set(self.low + frac * (self.high - self.low), animate=animate)

    def paint(self, event=None):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 8:
            self.delete("all")
            self._paint_key = None
            return
        bg = self.cget("bg")
        paint_key = (w, h, round(self._display_value, 4), self.hovered, self.focused,
                     self.grab_offset is not None, DARK_MODE, bg)
        if paint_key == self._paint_key:
            return
        self._paint_key = paint_key
        self.delete("all")
        w, h, pad, span, cx, cy, knob_r = self._metrics()
        raster = Raster(w, h, bg)
        track_h = max(3, px(self, 4))
        ty1, ty2 = cy - track_h / 2, cy + track_h / 2
        tr = track_h / 2
        raster.rounded(pad, ty1, pad + span, ty2, tr, fill=SLOT)
        if cx > pad + 0.5:
            raster.rounded(pad, ty1, cx, ty2, tr, fill=ACCENT)
        # Subtle shadow + crisp white circular thumb
        sr = knob_r + (px(self, 0.5) if self.grab_offset is not None else 0)
        shadow_fill = "#00000044" if DARK_MODE else "#1d1d1f24"
        raster.create_oval(cx - sr, cy - sr + px(self, 1.2), cx + sr, cy + sr + px(self, 1.6), fill=shadow_fill)
        thumb_outline = ACCENT if self.focused else (ACCENT_HOVER if self.grab_offset is not None else BADGE_OUTLINE)
        thumb_fill = "#f5f5f7" if DARK_MODE else "#ffffff"
        raster.create_oval(cx - sr, cy - sr, cx + sr, cy + sr, fill=thumb_fill,
                           outline=thumb_outline, width=1.6 if self.focused else 1.0)
        self.track_photo = raster.photo(self)
        self.create_image(0, 0, anchor="nw", image=self.track_photo)


class Switch(tk.Canvas):
    """Apple-style pill toggle switch with text label and spring thumb motion."""

    def __init__(self, parent, text="", command=None, *, selected=False, tooltip=None, bg=None):
        super().__init__(parent, bg=bg or parent.cget("bg"), bd=0, highlightthickness=0,
                         takefocus=True, cursor="hand2")
        self.title = text
        self.command = command
        self.selected = bool(selected)
        self.disabled = self.hovered = self.focused = self.pressed = False
        self.progress = 1.0 if self.selected else 0.0
        self.typeface = font.Font(root=self, family=CHINESE, size=10)
        self.animation = Animation(self)
        self.accessible_handle = None
        self.accessible_name = None
        self.face_photo = None
        self._paint_key = None
        self.measure()
        self.bind("<Configure>", self.paint)
        self.bind("<Enter>", lambda e: self.set_visual("hovered", True))
        self.bind("<Leave>", lambda e: self.set_visual("hovered", False))
        self.bind("<FocusIn>", lambda e: self.set_visual("focused", True))
        self.bind("<FocusOut>", lambda e: self.set_visual("focused", False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<space>", lambda e: self.invoke() or "break")
        self.bind("<Return>", lambda e: self.invoke() or "break")
        if tooltip:
            Tooltip(self, tooltip)
        self.update_accessible_name()

    def destroy(self):
        if self.accessible_handle:
            service = accessibility()
            if service is not None:
                service.blur(self.accessible_handle, self.winfo_toplevel().winfo_id())
                service.drop(self.accessible_handle)
            self.accessible_handle = None
        super().destroy()
        self.command = self.typeface = self.face_photo = None

    def measure(self):
        track_w, track_h = px(self, 34), px(self, 20)
        gap = px(self, 7) if self.title else 0
        text_w = self.typeface.measure(self.title) if self.title else 0
        w = text_w + gap + track_w + px(self, 6)
        h = max(px(self, 28), self.typeface.metrics("linespace") + px(self, 8))
        super().configure(width=w, height=h)

    def describe(self):
        state = "已开启" if self.selected else "已关闭"
        return f"{self.title}，开关，{state}" if self.title else f"开关，{state}"

    def update_accessible_name(self):
        name = self.describe()
        if name == self.accessible_name:
            return
        self.accessible_name = name
        service = accessibility()
        if service is not None:
            first = self.accessible_handle is None
            if first:
                self.accessible_handle = self.winfo_id()
            service.name(self.accessible_handle, name, first=first)

    def set_visual(self, name, value):
        if getattr(self, name) == value:
            return
        setattr(self, name, value)
        if name == "selected":
            self.update_accessible_name()
            target = 1.0 if value else 0.0
            self.animation.play_spring(
                self.progress, target,
                lambda pos, _: (setattr(self, "progress", max(0.0, min(1.0, pos))), self.paint()),
                damping=1.0, response=0.22,
            )
            return
        if name == "focused" and self.accessible_handle:
            service = accessibility()
            if service is not None:
                if value:
                    service.focus(self.accessible_handle)
                else:
                    service.blur(self.accessible_handle, self.winfo_toplevel().winfo_id())
        self.paint()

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

    def invoke(self):
        if not self.disabled and self.command is not None:
            return self.command()
        return None

    def paint(self, event=None):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 6:
            self.delete("all")
            self._paint_key = None
            return
        bg = self.cget("bg")
        paint_key = (w, h, round(self.progress, 4), self.hovered, self.focused,
                     self.pressed, self.disabled, self.title, DARK_MODE, bg)
        if paint_key == self._paint_key:
            return
        self._paint_key = paint_key
        self.delete("all")
        track_w, track_h = px(self, 34), px(self, 20)
        tx2 = w - px(self, 3)
        tx1 = tx2 - track_w
        ty1 = (h - track_h) / 2
        ty2 = ty1 + track_h
        raster = Raster(w, h, bg)
        off_color = blend(SWITCH_OFF, INK, 0.08 if self.hovered else 0.0)
        on_color = ACCENT_HOVER if self.hovered else ACCENT
        track_fill = blend(off_color, on_color, self.progress)
        outline = ACCENT if self.focused else ""
        raster.rounded(tx1, ty1, tx2, ty2, track_h / 2, fill=track_fill,
                       outline=outline, width=1.5 if self.focused else 1)
        inset = px(self, 2)
        knob_d = track_h - 2 * inset
        stretch = px(self, 2) if self.pressed else 0
        travel = track_w - 2 * inset - knob_d - stretch
        kx1 = tx1 + inset + travel * self.progress
        kx2 = kx1 + knob_d + stretch
        ky1, ky2 = ty1 + inset, ty2 - inset
        raster.rounded(kx1, ky1 + px(self, 0.8), kx2, ky2 + px(self, 0.8), knob_d / 2,
                       fill="#00000030" if DARK_MODE else "#1d1d1f20")
        raster.rounded(kx1, ky1, kx2, ky2, knob_d / 2, fill="#ffffff")
        self.face_photo = raster.photo(self)
        self.create_image(0, 0, anchor="nw", image=self.face_photo)
        if self.title:
            self.create_text(px(self, 2), h / 2, anchor="w", text=self.title,
                             font=self.typeface, fill=WEAK if self.disabled else INK)


class SplitPane(tk.PanedWindow):
    def __init__(self, parent):
        self.gutter = px(parent, 10)
        super().__init__(parent, sashwidth=self.gutter, background=BG, borderwidth=0,
                         relief="flat", sashrelief="flat", orient="horizontal", opaqueresize=True)
        self.divider = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0, cursor="sb_h_double_arrow")
        self.handle = None
        self.handle_photo = None
        self._handle_key = None
        self._divider_line = None
        self.drag_origin = None
        self.drag_target = None
        self.drag_job = None
        self._pos_job = None
        self._watched_left = None
        self.default_fraction = 0.52
        self.reset_animation = Animation(self)
        self.bind("<Configure>", lambda event: self.schedule_position())
        self.bind("<Map>", lambda event: self.schedule_position())
        self.divider.bind("<Configure>", self.draw_handle)
        self.divider.bind("<Enter>", lambda event: self.show_handle(True))
        self.divider.bind("<Leave>", lambda event: self.show_handle(self.drag_origin is not None))
        self.divider.bind("<ButtonPress-1>", self.grab)
        self.divider.bind("<B1-Motion>", self.drag)
        self.divider.bind("<ButtonRelease-1>", self.release)
        self.divider.bind("<Double-Button-1>", self.reset_split)
        self.bind("<Destroy>", self._cleanup, add="+")

    def _cleanup(self, event):
        if event.widget is self:
            if self.drag_job is not None:
                self.after_cancel(self.drag_job)
                self.drag_job = None
            if self._pos_job is not None:
                self.after_cancel(self._pos_job)
                self._pos_job = None
            self.reset_animation.cancel()

    def schedule_position(self):
        if self._pos_job is None and self.winfo_exists():
            self._pos_job = self.after_idle(self._run_position)

    def _run_position(self):
        self._pos_job = None
        if self.winfo_exists():
            self.position()

    def _divider_x(self):
        panes = self.panes()
        if len(panes) <= 1:
            return 0
        x, _ = self.sash_coord(0)
        try:
            left = self.nametowidget(panes[0])
        except KeyError:
            left = None
        if left is not None and left.winfo_width() > 1 and self.drag_origin is None:
            x = left.winfo_x() + left.winfo_width()
        total = self.winfo_width()
        if total > self.gutter:
            x = max(0, min(total - self.gutter, x))
        return x

    def position(self):
        panes = self.panes()
        if len(panes) > 1:
            try:
                left = self.nametowidget(panes[0])
            except KeyError:
                left = None
            if left is not None and left is not self._watched_left:
                left.bind("<Configure>", lambda event: self.schedule_position(), add="+")
                self._watched_left = left
            x = self._divider_x()
            self.divider.place(x=x, y=0, width=self.gutter, relheight=1)
            self.divider.tk.call("raise", str(self.divider))
        else:
            self.drag_origin = None
            self._watched_left = None
            self.reset_animation.cancel()
            self.divider.place_forget()

    def draw_handle(self, event):
        x, y = event.width / 2, event.height / 2
        theme_key = (BG, LINE, HANDLE, DARK_MODE)
        if self._handle_key != theme_key or self.handle_photo is None:
            self.divider.delete("all")
            self.divider.configure(bg=BG)
            self._divider_line = self.divider.create_line(x, 0, x, event.height, fill=LINE)
            handle = Raster(max(3, px(self, 6)), max(3, px(self, 30)), BG)
            handle.rounded(1, 1, handle.size[0] - 1, handle.size[1] - 1, px(self, 2), fill=HANDLE)
            self.handle_photo = handle.photo(self.divider)
            self.handle = self.divider.create_image(x, y, image=self.handle_photo, state="hidden")
            self._handle_key = theme_key
        else:
            if self._divider_line is not None:
                self.divider.coords(self._divider_line, x, 0, x, event.height)
            if self.handle is not None:
                self.divider.coords(self.handle, x, y)
        self.show_handle(self.drag_origin is not None)

    def show_handle(self, active):
        if self.handle is not None:
            self.divider.itemconfigure(self.handle, state="normal" if active else "hidden")

    def grab(self, event):
        self.reset_animation.cancel()
        x = self._divider_x()
        self.drag_origin = x - event.x_root

    def _flush_drag(self):
        self.drag_job = None
        if self.drag_target is not None and len(self.panes()) > 1:
            target, self.drag_target = self.drag_target, None
            self.sash_place(0, target, 0)
            self.schedule_position()

    def drag(self, event):
        if self.drag_origin is not None:
            pos = self.drag_position(event)
            self.drag_target = pos
            self.divider.place_configure(x=pos)
            if self.drag_job is None:
                self._flush_drag()
                self.drag_job = self.after(24, self._flush_drag)

    def drag_position(self, event):
        left, right = self.panes()
        minimum = int(self.panecget(left, "minsize"))
        maximum = self.winfo_width() - self.gutter - int(self.panecget(right, "minsize"))
        if maximum < minimum:
            return max(0, min(max(0, self.winfo_width() - self.gutter), minimum))
        return max(minimum, min(maximum, self.drag_origin + event.x_root))

    def release(self, event):
        if self.drag_job is not None:
            self.after_cancel(self.drag_job)
            self.drag_job = None
        if self.drag_origin is not None:
            self.drag_target = None
            self.sash_place(0, self.drag_position(event), 0)
        self.drag_origin = None
        self.schedule_position()
        self.show_handle(0 <= event.x < self.gutter)

    def reset_split(self, event=None):
        if len(self.panes()) <= 1:
            return "break"
        span = self.winfo_width() - self.gutter
        if span <= 1:
            return "break"
        left, right = self.panes()
        minimum = int(self.panecget(left, "minsize"))
        maximum = span - int(self.panecget(right, "minsize"))
        target = round(span * self.default_fraction)
        if maximum >= minimum:
            target = max(minimum, min(maximum, target))
        start = self._divider_x()

        def apply_x(pos, _):
            if len(self.panes()) > 1:
                x = round(pos)
                self.sash_place(0, x, 0)
                self.divider.place_configure(x=x)

        self.reset_animation.play_spring(start, target, apply_x, damping=1.0, response=0.26,
                                         done=self.schedule_position)
        return "break"


class Button(tk.Canvas):
    """A rounded button with stable keyboard, pointer and Tk command behavior."""

    def __init__(self, parent, text="", command=None, *, kind="secondary", selected=False,
                 icon=None, dot=None, dot_size=None, subtext="", english=False, tooltip=None,
                 review="", bg=None, chevron=True):
        super().__init__(parent, bg=bg or parent.cget("bg"), bd=0, highlightthickness=0, takefocus=True)
        self.title, self.command, self.kind = text, command, kind
        self.selected, self.icon = selected, icon
        self.chevron = chevron
        self.current = False
        self.review = review
        self.accessible_name = None
        self.accessible_handle = None
        self.dot, self.dot_size, self.subtext = dot, dot_size, subtext
        self.disabled = self.hovered = self.pressed = self.focused = False
        self.animation = Animation(self)
        self.face_images = ()
        self.badge_photo = None
        self.fill_color = None
        self._paint_key = None
        bold_kinds = ("primary", "tinted", "destructive", "row")
        self.typeface = font.Font(root=self, family=ENGLISH if english else CHINESE,
                                  size=12 if english else 10, weight="bold" if kind in bold_kinds else "normal")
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
        if kind == "question":
            self.update_accessible_name()

    def destroy(self):
        if self.accessible_handle:
            service = accessibility()
            if service is not None:
                service.blur(self.accessible_handle, self.winfo_toplevel().winfo_id())
                service.drop(self.accessible_handle)
            self.accessible_handle = None
        super().destroy()
        self.command = self.typeface = self.small = None
        self.face_images = ()
        self.icon_photo = self.badge_photo = None

    def describe(self):
        if self.kind == "question":
            state = "已作答" if self.selected else "未作答"
            state = {"correct": "答对", "wrong": "答错", "unanswered": "未作答"}.get(self.review, state)
            current = "，当前题" if self.current else ""
            return f"第 {self.title} 题，{state}{current}"
        return None

    def update_accessible_name(self):
        name = self.describe()
        if not name or name == self.accessible_name:
            return
        self.accessible_name = name
        service = accessibility()
        if service is not None:
            first = self.accessible_handle is None
            if first:
                self.accessible_handle = self.winfo_id()
            service.name(self.accessible_handle, name, first=first)

    def measure(self):
        if self.kind == "row":
            width, height = px(self, 160), px(self, 57)
        elif self.kind == "question":
            width = height = px(self, 34)
        elif self.icon or self.dot_size:
            width = height = px(self, 31)
        else:
            pad = 26 if self.kind in ("primary", "tinted", "destructive") else 24
            width = self.typeface.measure(self.title) + px(self, pad)
            height = max(px(self, 32), self.typeface.metrics("linespace") + px(self, 10))
        super().configure(width=width, height=height)

    def configure(self, cnf=None, **kwargs):
        redraw = False
        if "text" in kwargs:
            self.title = kwargs.pop("text")
            self.measure()
            redraw = True
        if "chevron" in kwargs:
            self.chevron = bool(kwargs.pop("chevron"))
            redraw = True
        if "dot" in kwargs:
            self.dot = kwargs.pop("dot")
            redraw = True
        result = super().configure(cnf, **kwargs) if (kwargs or cnf is not None) else None
        if redraw:
            self.paint()
        return result

    config = configure

    def set_visual(self, name, value):
        if getattr(self, name) != value:
            setattr(self, name, value)
            self.paint(transition_from=self.fill_color if name in ("selected", "hovered") else None)
            if name in ("selected", "current", "disabled"):
                self.update_accessible_name()
            if name == "focused" and self.accessible_handle:
                service = accessibility()
                if service is not None:
                    if value:
                        service.focus(self.accessible_handle)
                    else:
                        service.blur(self.accessible_handle, self.winfo_toplevel().winfo_id())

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
            fill = blend(ACCENT_HOVER, "#000000", 0.14) if self.pressed else (ACCENT_HOVER if hover else ACCENT)
            return fill, "", "#ffffff"
        if self.kind == "destructive":
            fill = blend(DESTRUCTIVE_HOVER, "#000000", 0.14) if self.pressed else (DESTRUCTIVE_HOVER if hover else BAD_SOLID)
            return fill, "", "#ffffff"
        if self.kind == "tinted":
            fill = blend(WASH_HOVER, ACCENT, 0.12) if self.pressed else (WASH_HOVER if hover else WASH)
            return fill, "", ACCENT_TEXT
        if self.kind == "question":
            if self.review in ("wrong", "unanswered"):
                return BAD_WASH, "", BAD
            if self.review == "correct":
                return GOOD_WASH, "", GOOD
            if self.selected:
                return ROW_SELECTED, "", ACCENT_TEXT
            return (HOVER_SECONDARY if hover else SLOT, "", INK)
        if self.kind == "row" and self.selected:
            return ROW_SELECTED, "", ACCENT_TEXT
        if self.selected and self.dot:
            return DOT_SELECTED_BG, LINE, INK
        if self.selected:
            return WASH, WASH_LINE, ACCENT_TEXT
        if self.kind == "secondary":
            return (HOVER_SECONDARY if hover else WHITE), LINE, INK
        return (HOVER_GHOST if hover or self.pressed else self.cget("bg")), "", INK

    def line_text(self, text, face, max_width):
        if face.measure(text) <= max_width:
            return text
        while text and face.measure(text + "…") > max_width:
            text = text[:-1]
        return text + "…"

    def paint(self, event=None, *, transition_from=None):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 4:
            self.animation.cancel()
            self.delete("all")
            self.face_images = ()
            self._paint_key = None
            return
        base, border, foreground = self.palette()
        if self.focused and not self.disabled:
            border = ACCENT
        ring = 0
        if self.kind == "question" and (self.current or self.focused):
            state_color = BAD if self.review in ("wrong", "unanswered") else ACCENT_TEXT
            border = INK if self.focused else state_color
            ring = max(1, px(self, 1.5))
        radius = min(w, h) // 2 if self.kind in ("question", "tinted") else px(self, 8)
        background = self.cget("bg")
        paint_key = (
            w, h, base, border, foreground, ring, radius, background,
            self.title, self.subtext, self.icon, self.dot, self.dot_size,
            self.selected, self.pressed, self.current, self.review,
            self.disabled, self.chevron, DARK_MODE,
        )
        if transition_from is None and paint_key == self._paint_key and self.animation.job is None:
            return
        self._paint_key = paint_key
        self.animation.cancel()
        self.delete("all")
        self.face_images = ()
        colors = [base]
        if transition_from and transition_from != base and animations_enabled():
            colors = [blend(transition_from, base, i / 6) for i in range(7)]
        faces = self.face_images = tuple(
            ImageTk.PhotoImage(button_face(w, h, radius, color, border, background, ring), master=self)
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
            trailing = (margin + px(self, 14)) if self.chevron else margin
            room = max(px(self, 20), w - margin - trailing)
            self.create_text(margin, h / 2 - px(self, 8), anchor="w", fill=INK,
                             font=self.typeface, text=self.line_text(self.title, self.typeface, room))
            self.create_text(margin, h / 2 + px(self, 11), anchor="w", fill=MUTED,
                             font=self.small, text=self.line_text(self.subtext, self.small, room))
        elif not (self.icon or self.dot_size):
            self.create_text(w / 2, h / 2, text=self.title, fill=foreground, font=self.typeface)
            if self.kind == "question":
                self._paint_question_indicator(w, h)
        if self.pressed:
            for item in self.find_all()[1:]:
                self.move(item, 0, px(self, 1))

    def _paint_question_indicator(self, w, h):
        wrong = self.review in ("wrong", "unanswered")
        if wrong or self.review == "correct" or self.selected:
            dot_r = max(2.5, px(self, 3.2))
            cx, cy = w - dot_r - px(self, 2), dot_r + px(self, 2)
            badge_fill = BAD_SOLID if wrong else (GOOD_SOLID if self.review == "correct" else ACCENT)
            self.create_oval(cx - dot_r - 1, cy - dot_r - 1, cx + dot_r + 1, cy + dot_r + 1,
                             fill=self.cget("bg"), outline="", tags="question-indicator")
            self.create_oval(cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r,
                             fill=badge_fill, outline="", tags="question-indicator")

    def paint_symbol(self, surface, w, h, foreground):
        if self.kind == "row":
            if self.chevron:
                size = px(self, 13)
                draw_icon(surface, "chevron", w - px(self, 11) - size, (h - size) / 2, size,
                          ACCENT_TEXT if self.selected else WEAK)
        elif self.icon:
            size = px(self, 17)
            self.icon_photo = ImageTk.PhotoImage(icon_image(self.icon, size, foreground), master=self)
            surface.create_image(w / 2, h / 2, image=self.icon_photo)
        elif self.dot_size:
            radius = px(self, self.dot_size) / 2 * (0.84 if self.pressed else 1)
            dot_color = self.dot or foreground
            if self.selected:
                ring = radius + px(self, 3.5)
                ring_color = blend(dot_color, self.cget("bg"), 0.35) if self.dot else DOT_SELECTED_RING
                surface.create_oval(w / 2 - ring, h / 2 - ring, w / 2 + ring, h / 2 + ring,
                                    outline=ring_color, width=max(1, px(self, 1.4)))
            surface.create_oval(w / 2 - radius, h / 2 - radius, w / 2 + radius, h / 2 + radius,
                                outline="", fill=dot_color)


@lru_cache(maxsize=128)
def icon_image(name, size, color):
    raster = Raster(size, size)
    draw_icon(raster, name, 0, 0, size, color)
    return raster.render()


def raster_icon(canvas, name, size, color):
    w, h = canvas.winfo_width(), canvas.winfo_height()
    if min(w, h) < 4:
        return
    canvas.delete("all")
    canvas.icon_photo = ImageTk.PhotoImage(icon_image(name, size, color), master=canvas)
    canvas.create_image(w / 2, h / 2, image=canvas.icon_photo)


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


class AlertDialog(tk.Toplevel):
    """In-app centered modal confirmation/alert sheet replacing native messagebox."""

    def __init__(self, parent, title, message, *, confirm_text="好", cancel_text=None, destructive=False):
        from ink import TRANSPARENT_COLOR

        root = parent.winfo_toplevel()
        keyed = sys.platform == "win32"
        outer = TRANSPARENT_COLOR if keyed else BG
        super().__init__(root, bg=outer)
        self.withdraw()
        self.overrideredirect(True)
        self.transient(root)
        self.attributes("-topmost", root.attributes("-topmost"))
        if keyed:
            self.attributes("-transparentcolor", outer)
        self.result = False
        self.root = root
        card = Card(self, outer=outer, fill=WHITE, radius=16, padding=20, inset_x=22,
                    elevation="floating", keyed=keyed, matte=WHITE)
        card.pack(fill="both", expand=True)
        body = card.body
        tk.Label(body, text=title, font=(CHINESE, 13, "bold"), bg=WHITE, fg=INK,
                 anchor="w", justify="left", wraplength=px(self, 320)).pack(fill="x")
        if message:
            tk.Label(body, text=message, font=(CHINESE, 10), bg=WHITE, fg=MUTED,
                     anchor="w", justify="left", wraplength=px(self, 320)).pack(
                fill="x", pady=(px(self, 7), px(self, 18)))
        else:
            tk.Frame(body, bg=WHITE, height=px(self, 14)).pack(fill="x")
        actions = tk.Frame(body, bg=WHITE)
        actions.pack(fill="x")
        confirm_kind = "destructive" if destructive else "primary"
        self.confirm_button = Button(actions, confirm_text, lambda: self.finish(True),
                                     kind=confirm_kind, bg=WHITE)
        self.confirm_button.pack(side="right")
        self.cancel_button = None
        if cancel_text:
            self.cancel_button = Button(actions, cancel_text, lambda: self.finish(False),
                                        kind="secondary", bg=WHITE)
            self.cancel_button.pack(side="right", padx=(0, px(self, 8)))
        self.bind("<Escape>", lambda e: self.finish(False))
        if not destructive:
            self.bind("<Return>", lambda e: self.finish(True))
        self.protocol("WM_DELETE_WINDOW", lambda: self.finish(False))
        self.update_idletasks()
        w, h = max(px(self, 340), self.winfo_reqwidth()), self.winfo_reqheight()
        rx, ry = root.winfo_rootx(), root.winfo_rooty()
        rw, rh = max(w, root.winfo_width()), max(h, root.winfo_height())
        x = max(0, rx + (rw - w) // 2)
        y = max(0, ry + (rh - h) // 2 - px(self, 12))
        self.geometry(f"{w}x{h}+{x}+{y}")
        show_floating(self, x, y)
        self.lift()
        self.grab_set()
        default_focus = self.cancel_button if (destructive and self.cancel_button) else self.confirm_button
        default_focus.focus_force()

    def finish(self, accepted):
        self.result = bool(accepted)
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        if self.root.winfo_exists() and self.root.winfo_viewable():
            self.root.focus_force()
        return "break"


def ask_confirm(parent, title, message, *, confirm_text="确定", cancel_text="取消", destructive=False):
    dialog = AlertDialog(parent, title, message, confirm_text=confirm_text,
                         cancel_text=cancel_text, destructive=destructive)
    parent.wait_window(dialog)
    return dialog.result


def show_alert(parent, title, message, *, button_text="好"):
    dialog = AlertDialog(parent, title, message, confirm_text=button_text)
    parent.wait_window(dialog)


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
        bg_tip = "#3a3a3c" if DARK_MODE else "#1d1d1f"
        message = tk.Label(self.window, bg=bg_tip, fg="#f5f5f7", text=self.text,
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
    """An inset, rounded vertical thumb that fades in on scroll/hover and auto-hides."""

    def __init__(self, parent, command, *, wheel=None, interrupt=None, bg=None):
        super().__init__(parent, bg=bg or parent.cget("bg"), width=px(parent, 10), bd=0,
                         highlightthickness=0, takefocus=False)
        self.command = command
        self.interrupt = interrupt
        self.first, self.last = 0.0, 1.0
        self.initialized = False
        self.active = False
        self.opacity = 0.0
        self.hide_job = None
        self.fade_animation = Animation(self)
        self.grab_offset = None
        self._last_height = 0
        self._paint_key = None
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", lambda event: self.hover(True))
        self.bind("<Leave>", lambda event: self.hover(False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<MouseWheel>", wheel or self.wheel)
        self.bind("<Destroy>", self._dispose, add="+")

    def _dispose(self, event):
        if event.widget is self and self.hide_job is not None:
            self.after_cancel(self.hide_job)
            self.hide_job = None

    def _cancel_hide(self):
        if self.hide_job is not None:
            self.after_cancel(self.hide_job)
            self.hide_job = None

    def _schedule_hide(self):
        self._cancel_hide()
        if not self.active and self.grab_offset is None and self.winfo_exists():
            self.hide_job = self.after(950, self.conceal)

    def reveal(self):
        self._cancel_hide()
        if self.last - self.first >= 0.9999:
            return
        start = self.opacity
        if start >= 0.99 or not animations_enabled():
            self.fade_animation.cancel()
            self.opacity = 1.0
            self.paint()
        else:
            self.fade_animation.play(
                110,
                lambda t: (setattr(self, "opacity", start + (1.0 - start) * t), self.paint()),
            )
        self._schedule_hide()

    def conceal(self):
        self.hide_job = None
        if self.active or self.grab_offset is not None:
            return
        start = self.opacity
        if start <= 0.01 or not animations_enabled():
            self.opacity = 0.0
            self.paint()
            return
        self.fade_animation.play(
            220,
            lambda t: (setattr(self, "opacity", start * (1.0 - t)), self.paint()),
        )

    def _on_configure(self, event):
        self._last_height = event.height
        self.paint(event)

    def set(self, first, last):
        new_first, new_last = float(first), float(last)
        old_span = self.last - self.first
        new_span = new_last - new_first
        pos_changed = abs(new_first - self.first) > 1e-4
        span_changed = abs(new_span - old_span) > 1e-4
        self.first, self.last = new_first, new_last
        if not self.initialized:
            self.initialized = True
            self._last_height = self.winfo_height()
            self.paint()
            return
        # 仅窗口缩放引起内容折行范围变化时（无主动滚动且当前不可见），静默更新不误触淡入动画
        if not pos_changed and span_changed and self.opacity <= 0.01 and not self.active and self.grab_offset is None:
            return
        if (pos_changed or span_changed) and new_span < 0.9999:
            self.reveal()
        else:
            self.paint()

    def hover(self, active):
        self.active = active
        if active:
            self.reveal()
        else:
            self._schedule_hide()
            self.paint()

    def thumb(self):
        inset = px(self, 4)
        span = max(1, self.winfo_height() - 2 * inset)
        size = min(span, max(px(self, 26), span * (self.last - self.first)))
        travel = span - size
        first = inset + travel * self.first / max(1e-8, 1 - (self.last - self.first))
        return first, size, inset, travel

    def paint(self, event=None):
        w, h = self.winfo_width(), self.winfo_height()
        bg = self.cget("bg")
        if self.opacity <= 0.01 or self.last - self.first >= 0.9999 or h <= px(self, 8):
            if self._paint_key != ("empty", bg):
                self.delete("all")
                self._paint_key = ("empty", bg)
            return
        paint_key = (w, h, round(self.first, 4), round(self.last, 4),
                     round(self.opacity, 3), self.active, self.grab_offset is not None, DARK_MODE, bg)
        if paint_key == self._paint_key:
            return
        self._paint_key = paint_key
        self.delete("all")
        x = w / 2
        radius = px(self, 6) / 2
        y, size, _, _ = self.thumb()
        target_color = MUTED if (self.active or self.grab_offset is not None) else SCROLL_THUMB
        color = blend(bg, target_color, self.opacity)
        rounded(self, x - radius, y, x + radius, y + size, radius, fill=color, outline="")

    def press(self, event):
        if self.interrupt is not None:
            self.interrupt()
        self.reveal()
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
        self._schedule_hide()
        self.paint()

    def wheel(self, event):
        if event.delta:
            step = max(1, abs(event.delta) // 120)
            self.command("scroll", step if event.delta < 0 else -step, "units")
        return "break"


set_theme()

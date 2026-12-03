import argparse
import ctypes
import logging
import sqlite3
import sys
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import font, messagebox

from core import HOME, LETTERS, VERSION, WORD, Attempt, Records, Stroke, find_word, load_bank
from ink import PEN_COLORS, TRANSPARENT_COLOR, InkOverlay, make_transparent
from offline import TranslationWorker
from option_rows import OptionRows
from records_view import RecordsView
from ui import (ACCENT, BAR, BG, CHINESE, ENGLISH, GOOD, BAD, INK, LINE, MUTED,
                SLOT, WASH, WHITE, Button, Card, Scrollbar, Tooltip, draw_icon, light_caption, px,
                raster_icon, rounded)


ROOT = Path(__file__).resolve().parent
SELECT_PROMPT = "选中原文或题目文字后点击翻译"
LOGGER = logging.getLogger(__name__)


def records_busy(error):
    code = (getattr(error, "sqlite_errorcode", 0) or 0) & 0xff
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def paper_label(article):
    year, month, _ = article["id"].split("-", 2)
    return f"{year} 年 {int(month)} 月第 {article['set']} 套"


@dataclass(frozen=True)
class Segment:
    key: str
    start: str
    end: str
    english: str
    chinese: str


class StudyText(tk.Text):
    def __init__(self, parent, *, size=13, padding=20, **kwargs):
        typeface = font.Font(root=parent, family=ENGLISH, size=size)
        super().__init__(parent, bg=WHITE, fg=INK, relief="flat", bd=0,
                         height=1, width=1, wrap="word", font=(ENGLISH, size),
                         padx=px(parent, padding), pady=0, selectbackground="#cde8db",
                         spacing2=round(typeface.metrics("linespace") * 0.72),
                         selectforeground=INK, exportselection=False, **kwargs)
        self.segments = []
        self.ink_starts = {}
        self.tag_configure("title", font=(ENGLISH, size + 7, "bold"), spacing2=px(self, 3), spacing3=px(self, 9))
        self.tag_configure("label", font=(CHINESE, 10), foreground=MUTED, spacing3=px(self, 4))
        self.tag_configure("stem", font=(ENGLISH, size, "bold"))
        self.tag_configure("paragraph", spacing3=px(self, 6))
        self.tag_configure("correct", font=(CHINESE, 10), foreground=GOOD)
        self.tag_configure("incorrect", font=(CHINESE, 10), foreground=BAD)
        self.tag_configure("explanation", font=(CHINESE, 10), foreground=INK)
        self.tag_configure("evidence", background="#ffebad")
        self.tag_configure("marker", background="#fff176")
        self.tag_raise("sel")
        self.configure(state="disabled")

    def reset(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.segments.clear()
        self.ink_starts.clear()

    def end(self):
        return self.index("end-1c")

    def write(self, value, *tags):
        self.insert("end", value, tags)

    def ink_block(self, key):
        self.ink_starts[key] = self.end()

    def segment(self, key, en, zh, *tags):
        start = self.end()
        self.write(en, *tags)
        end = self.end()
        self.segments.append(Segment(key, start, end, en, zh))
        return start, end

    def selected(self):
        if not self.tag_ranges("sel"):
            return []
        return list(self.intersections("sel.first", "sel.last"))

    def intersections(self, lo, hi):
        # The option badges and explanatory text are outside the translatable runs.
        for segment in self.segments:
            start = lo if self.compare(lo, ">", segment.start) else segment.start
            end = hi if self.compare(hi, "<", segment.end) else segment.end
            if self.compare(start, "<", end):
                yield segment, self.index(start), self.index(end)

    def restore_markers(self, saved):
        for segment in self.segments:
            count = self.count(segment.start, segment.end, "chars")
            length = count[0] if count else 0
            for start, end in saved.get(segment.key, ()):
                if 0 <= start < end <= length:
                    self.tag_add("marker", f"{segment.start}+{start}c", f"{segment.start}+{end}c")

    def update_markers(self, ranges, action):
        change = self.tag_add if action == "add" else self.tag_remove
        for _, start, end in ranges:
            change("marker", start, end)
        updates = {segment.key: [] for segment, _, _ in ranges}
        tagged = self.tag_ranges("marker")
        for lo, hi in zip(tagged[::2], tagged[1::2]):
            for segment, start, end in self.intersections(lo, hi):
                if segment.key in updates:
                    first = self.count(segment.start, start, "chars")
                    last = self.count(segment.start, end, "chars")
                    updates[segment.key].append((first[0] if first else 0, last[0]))
        return updates


class Reader:
    def __init__(self, root, bank, db_path):
        self.root = root
        self.root.title(f"CET-4 仔细阅读 {VERSION}")
        scale = float(root.tk.call("tk", "scaling")) * 72 / 96
        width = min(round(1160 * scale), round(root.winfo_screenwidth() * 0.94))
        height = min(round(750 * scale), round(root.winfo_screenheight() * 0.87))
        self.root.minsize(min(width, round(880 * scale)), min(height, round(580 * scale)))
        self.root.geometry(f"{width}x{height}")
        self.study_width = width
        self.root.configure(bg=BG)
        self.bank = bank
        self.articles = {a["id"]: a for a in bank["articles"]}
        self.records = Records(db_path)
        self.attempt = None
        self.submission_pending = False
        self.current = 0
        self.filter_wrong = False
        self.selection = None
        self.token = 0
        self.translating = False
        self.translations = TranslationWorker(ROOT / "models")
        self.pen_active = False
        self.ink_tool = tk.StringVar(root, "pen")
        self.pen_color = tk.StringVar(root, "red")
        self.pen_width = tk.StringVar(root, "medium")
        self.eraser_size = tk.StringVar(root, "medium")
        self.eraser_mode = tk.StringVar(root, "partial")
        self.training_ink_history = {}
        self.exam_ink_history = {}
        self.ink_strokes = []
        self.record_selection = {}
        self.header = tk.Frame(root, bg=BAR, padx=px(root, 22), pady=px(root, 10))
        self.header.pack(fill="x")
        self.header.grid_columnconfigure((0, 2), weight=1, uniform="header")
        brand = tk.Frame(self.header, bg=BAR)
        brand.grid(row=0, column=0, sticky="w")
        icon = tk.Canvas(brand, width=px(brand, 28), height=px(brand, 28), bg=BAR,
                         highlightthickness=0, bd=0)
        icon.pack(side="left", padx=(0, px(brand, 8)))
        rounded(icon, 0, 0, px(icon, 28), px(icon, 28), px(icon, 8), fill=WASH, outline="")
        draw_icon(icon, "book", px(icon, 5), px(icon, 5), px(icon, 18), ACCENT)
        self.label(brand, "CET-4 Reader", size=12, bg=BAR, bold=True).pack(side="left")
        segments = Card(self.header, outer=BAR, fill=SLOT, radius=11, padding=3, shadow=False)
        segments.grid(row=0, column=1)
        self.nav_buttons = {}
        for label, view in (("题库", "home"), ("错题本", "mistakes"), ("单词本", "vocabulary")):
            button = Button(segments.body, label, lambda v=view: self.navigate(v), kind="segment")
            button.pack(side="left", padx=px(root, 1))
            self.nav_buttons[view] = button
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")
        self.host = tk.Frame(root, bg=BG)
        self.host.pack(fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", self.escape_pen, add="+")
        self.show_home()
        light_caption(root)
        self.clock_timer = self.root.after(160, self.tick)
        self.translation_timer = self.root.after(100, self.receive_translations)

    def button(self, parent, title, action, *, primary=False, kind="secondary"):
        return Button(parent, title, action, kind="primary" if primary else kind)

    def label(self, parent, text, *, size=11, bg=BG, fg=INK, bold=False, **kwargs):
        return tk.Label(parent, text=text, fg=fg, bg=bg,
                        font=(CHINESE, size, "bold" if bold else "normal"), **kwargs)

    def select_nav(self, view):
        for name, button in self.nav_buttons.items():
            button.set_visual("selected", name == view)

    def centered(self, maximum):
        container = tk.Frame(self.host, bg=BG)
        container.pack(fill="both", expand=True)
        body = tk.Frame(container, bg=BG, pady=px(container, 24))
        body.place(relx=0.5, y=0, anchor="n", relheight=1)
        container.bind("<Configure>", lambda event: body.place_configure(
            width=max(1, min(px(body, maximum), event.width - px(body, 48)))))
        return body

    def clear(self):
        self.token += 1
        self.selection = None
        self.translating = False
        self.pen_active = False
        self.record_deselect = None
        for child in self.host.winfo_children():
            child.destroy()

    def confirm_leave(self, action):
        if self.submission_pending:
            return messagebox.askyesno("错题记录待保存", f"可返回作答页重试保存。确定{action}并放弃本次错题记录吗？",
                                       parent=self.root, default="no")
        if self.attempt and self.attempt.ended is None:
            return messagebox.askyesno("结束当前作答", f"{action}会结束这次作答。确定{action}吗？",
                                       parent=self.root, default="no")
        return True

    def navigate(self, view):
        if not self.confirm_leave("离开"):
            return
        if self.pen_active:
            self.set_pen(False)
        try:
            {"home": self.show_home, "mistakes": self.show_mistakes,
             "vocabulary": self.show_vocabulary}[view]()
        except sqlite3.Error as error:
            LOGGER.exception("读取学习记录失败")
            detail = "学习记录正在被其他程序占用。" if records_busy(error) else "无法读取学习记录。"
            messagebox.showerror("读取学习记录失败", f"{detail}可稍后重试。", parent=self.root)
            return
        self.attempt = None
        self.submission_pending = False

    def close(self):
        if self.confirm_leave("退出"):
            if self.pen_active:
                self.set_pen(False)
            self.root.after_cancel(self.clock_timer)
            self.root.after_cancel(self.translation_timer)
            self.records.db.close()
            self.root.destroy()

    def show_home(self):
        self.clear()
        self.select_nav("home")
        surface = self.centered(920)
        self.label(surface, "四级仔细阅读", size=23, bold=True).pack(anchor="w")
        self.label(surface, "训练按篇正计时，考试按套倒计时 25 分钟。",
                   fg=MUTED).pack(anchor="w", pady=(px(surface, 5), px(surface, 18)))

        canvas = tk.Canvas(surface, bg=BG, bd=0, highlightthickness=0)
        scroll = Scrollbar(surface, canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        papers_view = tk.Frame(canvas, bg=BG)
        item = canvas.create_window(0, 0, window=papers_view, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        papers_view.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox(item)))

        def keep_focused_button_visible(event):
            top = event.widget.winfo_rooty() - papers_view.winfo_rooty()
            bottom = top + event.widget.winfo_height()
            visible_top = canvas.canvasy(0)
            height = canvas.winfo_height()
            total = papers_view.winfo_height()
            if top < visible_top:
                canvas.yview_moveto(top / total)
            elif bottom > visible_top + height:
                canvas.yview_moveto((bottom - height) / total)

        def bind_scrolling(widget):
            widget.bind("<MouseWheel>", scroll.wheel)
            if isinstance(widget, Button):
                widget.bind("<FocusIn>", keep_focused_button_visible, add="+")
            for child in widget.winfo_children():
                bind_scrolling(child)

        papers = {}
        for article in self.articles.values():
            session = article["id"].rsplit("-", 1)[0]
            papers.setdefault(session, []).append(article)
        for articles in papers.values():
            card = Card(papers_view, padding=16)
            card.pack(fill="x", pady=(0, px(surface, 13)))
            heading = tk.Frame(card.body, bg=WHITE)
            heading.pack(fill="x", pady=(0, px(heading, 6)))
            self.label(heading, paper_label(articles[0]), bg=WHITE, size=15, bold=True).pack(side="left")
            self.button(heading, "开始考试 · 10 题",
                        lambda items=articles: self.start("exam", items), primary=True).pack(side="right")
            for article in articles:
                tk.Frame(card.body, bg=LINE, height=1).pack(fill="x", pady=px(card, 4))
                row = tk.Frame(card.body, bg=WHITE)
                row.pack(fill="x")
                self.label(row, f"第 {article['part']} 篇", fg=MUTED, bg=WHITE).pack(side="left", padx=(0, px(row, 13)))
                self.button(row, "单篇训练", lambda item=article: self.start("training", [item])).pack(side="right")
                title = tk.Label(row, text=article["title"], anchor="w", justify="left", wraplength=px(row, 500),
                                 bg=WHITE, fg=INK, font=(ENGLISH, 12))
                title.pack(side="left", fill="x", expand=True, padx=(0, px(row, 12)))
                title.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
        bind_scrolling(canvas)

    def start(self, mode, articles):
        self.attempt = Attempt(mode, articles)
        self.submission_pending = False
        self.exam_ink_history.clear()
        self.current = 0
        self.filter_wrong = False
        self.show_study()
        self.update_clock()

    def show_study(self):
        self.clear()
        self.select_nav("home")
        bar = tk.Frame(self.host, bg=BG, padx=px(self.host, 22), pady=px(self.host, 9))
        bar.pack(fill="x")
        mode = "考试模式" if self.attempt.mode == "exam" else "训练模式"
        self.label(bar, mode, bold=True, size=12).pack(side="left", padx=(0, px(bar, 10)))
        clock_pill = Card(bar, fill=SLOT, radius=18, padding=3, inset_x=11, shadow=False)
        clock_pill.pack(side="left", padx=(0, px(bar, 6)))
        self.clock = tk.Label(clock_pill.body, bg=SLOT, fg=INK, font=("Consolas", 14, "bold"), width=7)
        self.clock.pack()
        self.article_buttons = []
        for index, article in enumerate(self.attempt.articles):
            if len(self.attempt.articles) > 1:
                button = self.button(bar, f"第 {article['part']} 篇", lambda i=index: self.switch_article(i))
                button.set_visual("selected", index == self.current)
                button.pack(side="left", padx=px(bar, 2))
                self.article_buttons.append(button)
        self.score_label = self.label(bar, "", fg=MUTED)
        self.score_label.pack(side="left", padx=px(bar, 10))
        self.submit_button = self.button(bar, "交卷", self.manual_submit, primary=True)
        self.submit_button.pack(side="right")
        self.wrong_button = self.button(bar, "只看错题", self.toggle_wrong)
        self.pen_button = self.button(bar, "批注", lambda: self.set_pen(not self.pen_active))
        if sys.platform == "win32":
            self.pen_button.pack(side="right", padx=(0, px(bar, 6)))

        self.pane_frame = tk.Frame(self.host, bg=BG, padx=px(self.host, 18))
        self.pane_frame.pack(fill="both", expand=True)
        panes = tk.PanedWindow(self.pane_frame, sashwidth=px(self.pane_frame, 10), background=BG, borderwidth=0,
                               orient="horizontal", showhandle=False, opaqueresize=True)
        panes.pack(fill="both", expand=True)
        self.article = self.make_pane(panes, "原文", 13, round(self.study_width * 0.53), "article")
        self.question_view = self.make_pane(panes, "题目与选项", 12, round(self.study_width * 0.42), "questions")
        self.make_ink_dock()

        self.aid_area = tk.Frame(self.host, bg=BG, padx=px(self.host, 18), pady=px(self.host, 6))
        aid = Card(self.aid_area, padding=8, radius=12)
        aid.pack(fill="x")
        actions = tk.Frame(aid.body, bg=WHITE)
        actions.pack(fill="x")
        self.translate_button = self.button(actions, "翻译", self.request_translation)
        self.translate_button.pack(side="left")
        self.aid_status = self.label(actions, SELECT_PROMPT, fg=MUTED, bg=WHITE, size=10)
        self.aid_status.pack(side="left", padx=px(actions, 6))
        self.aid_toggle = self.button(actions, "收起", self.toggle_aid, kind="ghost")
        self.aid_frame = tk.Frame(aid.body, bg=WHITE)
        tk.Frame(self.aid_frame, bg=LINE, height=1).pack(fill="x", pady=(px(aid, 5), 0))
        result_body = tk.Frame(self.aid_frame, bg=WHITE)
        result_body.pack(fill="x")
        self.aid_result = tk.Text(result_body, height=3, bg=WHITE, fg=INK, wrap="word",
                                  relief="flat", font=(CHINESE, 11), padx=px(aid, 8), pady=px(aid, 4),
                                  highlightthickness=0, bd=0,
                                  state="disabled")
        result_scroll = Scrollbar(result_body, self.aid_result.yview)
        self.aid_result.configure(yscrollcommand=result_scroll.set)
        result_scroll.pack(side="right", fill="y")
        self.aid_result.pack(side="left", fill="x", expand=True)
        self.refresh_controls()
        self.show_article()
        self.show_questions()
        self.load_strokes()

    def make_ink_dock(self):
        outer = TRANSPARENT_COLOR if sys.platform == "win32" else BG
        self.pen_bar = Card(self.pane_frame, outer=outer, radius=32, padding=5, inset_x=14,
                            keyed=sys.platform == "win32")
        if sys.platform == "win32":
            make_transparent(self.pen_bar, passthrough=False)
        self.dock_offset = self.dock_grab = None
        self.ink_buttons = []
        body = self.pen_bar.body
        grip = tk.Canvas(body, width=px(body, 26), height=px(body, 31), bg=WHITE,
                         bd=0, highlightthickness=0, cursor="fleur")
        grip.pack(side="left", padx=(px(body, 3), 0))
        grip.bind("<Configure>", lambda event: raster_icon(grip, "grip", px(grip, 17), MUTED))
        Tooltip(grip, "拖动工具条 · 中键拖动可滚动当前栏")
        grip.bind("<ButtonPress-1>", self.grab_dock, add="+")
        grip.bind("<B1-Motion>", self.drag_dock)
        grip.bind("<ButtonRelease-1>", lambda event: setattr(self, "dock_grab", None))
        self.ink_choice(body, self.ink_tool, "pen", "画笔", icon="pen")
        self.ink_choice(body, self.ink_tool, "eraser", "橡皮", icon="eraser")
        self.mode_divider = self.dock_divider(body)
        self.pen_options = tk.Frame(body, bg=WHITE)
        for color, title in (("red", "红笔"), ("black", "黑笔")):
            self.ink_choice(self.pen_options, self.pen_color, color, title, dot=PEN_COLORS[color], dot_size=12)
        self.dock_divider(self.pen_options)
        for key, title, size in (("small", "细", 5), ("medium", "中", 8), ("large", "粗", 13)):
            self.ink_choice(self.pen_options, self.pen_width, key, title, dot_size=size)
        self.eraser_options = tk.Frame(body, bg=WHITE)
        self.ink_choice(self.eraser_options, self.eraser_mode, "partial", "局部擦除")
        self.ink_choice(self.eraser_options, self.eraser_mode, "whole", "整笔擦除")
        self.dock_divider(self.eraser_options)
        for key, title, size in (("small", "小橡皮 · 18 px", 6), ("medium", "中橡皮 · 42 px", 10),
                                 ("large", "大橡皮 · 96 px", 16)):
            self.ink_choice(self.eraser_options, self.eraser_size, key, title, dot_size=size)
        self.dock_divider(body)
        self.undo_button = Button(body, command=self.undo_stroke, kind="ghost", icon="undo", tooltip="撤销上一步")
        self.undo_button.pack(side="left", padx=(0, px(body, 3)))
        self.pane_frame.bind("<Configure>", lambda event: self.position_dock())

    def dock_divider(self, parent):
        divider = tk.Frame(parent, bg=LINE, width=1, height=px(parent, 18))
        divider.pack(side="left", padx=px(parent, 3))
        return divider

    def ink_choice(self, parent, variable, value, name, **visual):
        def choose():
            variable.set(value)
            self.update_ink_tools()
        button = Button(parent, "" if visual else name, choose, kind="ghost",
                        tooltip=name if visual else None, **visual)
        button.pack(side="left", padx=px(parent, 1))
        self.ink_buttons.append((button, variable, value))

    def grab_dock(self, event):
        self.dock_grab = (event.x_root - self.pen_bar.winfo_rootx() - self.pen_bar.winfo_width() / 2,
                          event.y_root - self.pen_bar.winfo_rooty())

    def drag_dock(self, event):
        if self.dock_grab is not None:
            self.dock_offset = (event.x_root - self.pane_frame.winfo_rootx() - self.dock_grab[0],
                                event.y_root - self.pane_frame.winfo_rooty() - self.dock_grab[1])
            self.position_dock()

    def position_dock(self):
        if not self.pen_active:
            return
        width, height = self.pane_frame.winfo_width(), self.pane_frame.winfo_height()
        half = self.pen_bar.winfo_reqwidth() / 2
        x, y = self.dock_offset or (width / 2, px(self.pane_frame, 7))
        x = round(max(half, min(width - half, x)))
        y = round(max(0, min(height - self.pen_bar.winfo_reqheight(), y)))
        self.pen_bar.place(x=x, y=y, anchor="n", bordermode="outside")
        self.pen_bar.lift()

    def make_pane(self, parent, title, size, initial_width, pane_key):
        pane = Card(parent, padding=7)
        self.label(pane.body, title, bg=WHITE, fg=MUTED, bold=True, size=10).pack(
            anchor="w", padx=px(pane, 13), pady=(px(pane, 6), px(pane, 10)))
        body = tk.Frame(pane.body, bg=WHITE)
        body.pack(fill="both", expand=True)
        text = StudyText(body, size=size)
        scrollbar = Scrollbar(body, text.yview)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        parent.add(pane, minsize=px(pane, 255), width=initial_width, stretch="always")
        text.ink = None
        if sys.platform == "win32":
            text.ink = InkOverlay(
                text, lambda: (self.pen_color.get(), self.pen_width.get()),
                lambda color, width, points: self.save_stroke(pane_key, color, width, points),
                self.erase_strokes,
            )
        text.options = OptionRows(text, self.record_answer, lambda: self.attempt.ended is None and not self.pen_active
                                  ) if pane_key == "questions" else None

        def scrolled(first, last):
            scrollbar.set(first, last)
            if text.ink is not None:
                text.ink.viewport_changed()
            if text.options is not None:
                text.options.invalidate()

        text.configure(yscrollcommand=scrolled)
        if text.options is not None:
            text.bind("<Configure>", lambda event: text.options.invalidate(), add="+")
        text.bind("<ButtonRelease-1>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<KeyRelease>", lambda event: self.select_widget(event.widget), add="+")
        text.marker_menu = tk.Menu(text, tearoff=False, font=(CHINESE, 10))
        text.bind("<Button-3>", self.selection_menu)
        return text

    def set_pen(self, enabled):
        self.pen_active = enabled
        self.pen_button.configure(text="退出批注" if enabled else "批注")
        self.pen_button.set_visual("selected", enabled)
        if enabled:
            self.selection = None
        else:
            self.pen_bar.place_forget()
        for text in (self.article, self.question_view):
            if enabled:
                text.tag_remove("sel", "1.0", "end")
        self.question_view.options.set_hover(None)
        self.update_ink_tools()
        self.refresh_translate_button()

    def update_ink_tools(self):
        tool = self.ink_tool.get() if self.pen_active else None
        self.pen_options.pack_forget()
        self.eraser_options.pack_forget()
        if tool is not None:
            options = self.pen_options if tool == "pen" else self.eraser_options
            options.pack(side="left", after=self.mode_divider)
            self.position_dock()
        for button, variable, value in self.ink_buttons:
            button.set_visual("selected", variable.get() == value)
        for text in (self.article, self.question_view):
            if text.ink is not None:
                text.ink.set_tool(tool, self.eraser_size.get(), self.eraser_mode.get() == "whole")

    def escape_pen(self, event):
        if self.pen_active:
            self.set_pen(False)
            return "break"
        if self.record_deselect is not None and self.record_deselect():
            return "break"
        return None

    def load_strokes(self):
        article = self.current_article()["id"]
        if self.attempt.mode == "training":
            self.ink_strokes = self.records.strokes(article)
            self.ink_history = self.training_ink_history.setdefault(article, [])
        else:
            self.ink_strokes = self.attempt.ink.setdefault(article, [])
            self.ink_history = self.exam_ink_history.setdefault(article, [])
        self.show_strokes()

    def show_strokes(self):
        for text, pane in ((self.article, "article"), (self.question_view, "questions")):
            if text.ink is not None:
                text.ink.set_strokes([stroke for stroke in self.ink_strokes if stroke.pane == pane])
        self.undo_button.state(["!disabled" if self.ink_strokes or self.ink_history else "disabled"])

    def annotation_save_failed(self, error):
        LOGGER.exception("批注保存失败")
        detail = "学习记录正在被其他程序占用。" if records_busy(error) else "无法写入学习记录。"
        messagebox.showerror("批注保存失败", f"{detail}本次更改未保存，可重试。", parent=self.root)

    def save_stroke(self, pane, color, width, points):
        article = self.current_article()["id"]
        if self.attempt.mode == "training":
            try:
                stroke = self.records.save_stroke(article, pane, color, width, points)
            except sqlite3.Error as error:
                self.annotation_save_failed(error)
                return
        else:
            stroke_id = self.ink_strokes[-1].id + 1 if self.ink_strokes else 1
            stroke = Stroke(stroke_id, pane, color, width, [points])
        self.ink_strokes.append(stroke)
        self.ink_history.append(([], [stroke]))
        self.show_strokes()

    def erase_strokes(self, changes):
        before = [stroke for stroke in self.ink_strokes if stroke.id in changes]
        after = [stroke for stroke in changes.values() if stroke is not None]
        try:
            self.replace_strokes(before, after)
        except sqlite3.Error as error:
            self.annotation_save_failed(error)
            return
        self.ink_history.append((before, after))
        self.show_strokes()

    def replace_strokes(self, removed, added):
        if self.attempt.mode == "training":
            self.records.replace_strokes(self.current_article()["id"], removed, added)
        removed_ids = {stroke.id for stroke in removed}
        kept = [stroke for stroke in self.ink_strokes if stroke.id not in removed_ids]
        self.ink_strokes[:] = sorted(kept + added, key=lambda stroke: stroke.id)

    def undo_stroke(self):
        try:
            if self.ink_history:
                before, after = self.ink_history[-1]
                self.replace_strokes(after, before)
                self.ink_history.pop()
            elif self.ink_strokes:
                self.replace_strokes(self.ink_strokes[-1:], [])
        except sqlite3.Error as error:
            self.annotation_save_failed(error)
            return
        self.show_strokes()

    def select_widget(self, widget):
        if widget.tag_ranges("sel"):
            other = self.question_view if widget is self.article else self.article
            other.tag_remove("sel", "1.0", "end")
            self.selection = widget

    def selection_menu(self, event):
        if self.pen_active:
            return "break"
        widget = event.widget
        ranges = widget.selected()
        index = widget.index(f"@{event.x},{event.y}")
        over_marker = "marker" in widget.tag_names(index)
        if over_marker and "sel" not in widget.tag_names(index):
            start, end = widget.tag_prevrange("marker", f"{index}+1c")
            ranges = list(widget.intersections(start, end))
            options = [("取消荧光标记", "remove")]
        elif ranges:
            options = [("荧光标记", "add")]
            if any("marker" in widget.tag_names(start) or widget.tag_nextrange("marker", start, end)
                   for _, start, end in ranges):
                options.append(("取消荧光标记", "remove"))
        else:
            return "break"
        menu = widget.marker_menu
        menu.delete(0, "end")
        for label, action in options:
            menu.add_command(label=label, command=lambda action=action: self.change_markers(widget, ranges, action))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def marker_location(self, widget):
        return self.current_article()["id"], "article" if widget is self.article else "questions"

    def restore_markers(self, widget):
        article, pane = self.marker_location(widget)
        if self.attempt.mode == "training":
            saved = self.records.highlights(article, pane)
        else:
            saved = self.attempt.marks.get((article, pane), {})
        widget.restore_markers(saved)

    def change_markers(self, widget, ranges, action):
        article, pane = self.marker_location(widget)
        previous = widget.tag_ranges("marker")
        updates = widget.update_markers(ranges, action)
        if self.attempt.mode == "training":
            try:
                self.records.save_highlights(article, pane, updates)
            except sqlite3.Error as error:
                widget.tag_remove("marker", "1.0", "end")
                if previous:
                    widget.tag_add("marker", *previous)
                self.annotation_save_failed(error)
                return
        else:
            self.attempt.marks.setdefault((article, pane), {}).update(updates)
        widget.tag_remove("sel", "1.0", "end")

    def current_article(self):
        return self.attempt.articles[self.current]

    def switch_article(self, index):
        if index == self.current:
            return
        if self.pen_active:
            self.set_pen(False)
        self.current = index
        for position, button in enumerate(self.article_buttons):
            button.set_visual("selected", position == index)
        self.token += 1
        self.selection = None
        self.translating = False
        self.refresh_translate_button()
        self.set_aid(SELECT_PROMPT, "")
        self.show_article()
        self.show_questions()
        self.load_strokes()

    def show_article(self):
        data = self.current_article()
        text = self.article
        text.reset()
        text.ink_block("heading")
        text.write(f"2026 年 6 月  /  第 {data['set']} 套  /  第 {data['part']} 篇\n", "label")
        text.ink_block("title")
        text.segment("title", data["title"], data["title_zh"], "title")
        text.write("\n\n", "title")
        self.sentence_ranges = []
        for paragraph in data["paragraphs"]:
            start = text.end()
            for index, sentence in enumerate(paragraph):
                if index:
                    text.write(" ")
                key = f"sentence:{len(self.sentence_ranges) + 1}"
                text.ink_block(key)
                self.sentence_ranges.append(text.segment(key, sentence["en"], sentence["zh"]))
            text.write("\n\n")
            text.tag_add("paragraph", start, text.end())
        self.restore_markers(text)
        text.configure(state="disabled")
        text.yview_moveto(0)
        if text.ink is not None:
            text.ink.layout(text.ink_starts)

    def show_questions(self, retain_scroll=False):
        data = self.current_article()
        text = self.question_view
        scroll = text.yview()[0] if retain_scroll else 0
        text.options.clear()
        for window in text.window_names():
            self.root.nametowidget(window).destroy()
        text.reset()
        text.ink_block("heading")
        text.write(f"第 {data['part']} 篇 · 5 道题\n\n", "label")
        shown = 0
        for question in data["questions"]:
            number = question["no"]
            key = (data["id"], number)
            chosen = self.attempt.answers.get(key, "")
            if self.filter_wrong and chosen == question["answer"]:
                continue
            shown += 1
            text.ink_block(f"{number}:stem")
            text.write(f"{number}.  ", "stem")
            text.segment(f"{number}:stem", question["stem"], question["stem_zh"], "stem")
            text.write("\n\n")
            for letter in LETTERS:
                index = text.end()
                text.ink_block(f"{number}:{letter}")
                text.options.add(index, key, letter, chosen == letter)
                text.write("  ")
                text.segment(f"{number}:{letter}", question["options"][letter], question["options_zh"][letter])
                text.write("\n")
                text.options.complete(index)
            text.write("\n")
            if self.attempt.ended is not None or key in self.attempt.revealed:
                text.ink_block(f"{number}:explanation")
                self.write_explanation(text, question, chosen)
            elif self.attempt.mode == "training":
                text.ink_block(f"{number}:reveal")
                button = self.button(text, "查看答案与解析", lambda k=key: self.reveal(k), kind="ghost")
                if text.ink is not None:
                    text.ink.bind_pointer(button)
                text.window_create("end", window=button)
                text.write("\n")
            text.ink_block(f"{number}:tail")
            text.write("\n")
        if not shown:
            text.write("这一篇全部答对。", "explanation")
        self.restore_markers(text)
        text.configure(state="disabled")
        text.yview_moveto(scroll)
        if text.ink is not None:
            text.ink.layout(text.ink_starts)
        text.options.invalidate()

    def write_explanation(self, text, question, chosen):
        correct = question["answer"]
        status = "答对" if chosen == correct else ("答错" if chosen else "未作答")
        tag = "correct" if chosen == correct else "incorrect"
        text.write(f"{status}  ·  你的答案 {chosen or '—'}  ·  参考答案 {correct}\n", tag)
        text.write(question["explanation"] + "\n", "explanation")
        button = self.button(text, "定位原文", lambda indices=question["evidence"]: self.highlight(indices), kind="ghost")
        if text.ink is not None:
            text.ink.bind_pointer(button)
        text.window_create("end", window=button)
        text.write("\n")

    def highlight(self, indices):
        self.article.tag_remove("evidence", "1.0", "end")
        for index in indices:
            start, end = self.sentence_ranges[index - 1]
            self.article.tag_add("evidence", start, end)
        self.article.see(self.sentence_ranges[indices[0] - 1][0])

    def record_answer(self, key, letter):
        if self.attempt.due():
            self.submit()
            return
        self.attempt.answer(*key, letter)
        if key in self.attempt.revealed:
            self.show_questions(retain_scroll=True)
        self.update_clock()

    def reveal(self, key):
        if self.attempt.mode == "training" and self.attempt.ended is None:
            self.attempt.revealed.add(key)
            self.show_questions(retain_scroll=True)

    def manual_submit(self):
        if self.submission_pending or (self.attempt.ended is None and messagebox.askyesno(
                "提交作答", "现在交卷并查看成绩？", parent=self.root)):
            self.submit()

    def submit(self):
        newly_ended = self.attempt.submit()
        if not newly_ended and not self.submission_pending:
            return
        if self.pen_active:
            self.set_pen(False)
        self.submission_pending = True
        error = None
        try:
            self.records.record_mistakes(self.attempt.results())
        except sqlite3.Error as exc:
            error = exc
            LOGGER.exception("错题保存失败")
        else:
            self.submission_pending = False
        self.refresh_controls()
        if newly_ended:
            self.show_questions(retain_scroll=True)
        self.update_clock()
        if error is not None:
            detail = "学习记录正在被其他程序占用。" if records_busy(error) else "无法写入学习记录。"
            messagebox.showerror("错题保存失败", f"{detail}本次作答仍在当前页面，可点击「重试保存」。",
                                 parent=self.root)

    def toggle_wrong(self):
        if self.pen_active:
            self.set_pen(False)
        self.filter_wrong = not self.filter_wrong
        self.wrong_button.configure(text="查看全部" if self.filter_wrong else "只看错题")
        self.show_questions()

    def refresh_controls(self):
        if self.attempt.aids_open and not self.aid_area.winfo_manager():
            self.aid_area.pack(fill="x")
        if self.attempt.ended is not None:
            if self.submission_pending:
                self.submit_button.configure(text="重试保存")
            else:
                self.submit_button.pack_forget()
            if not self.wrong_button.winfo_manager():
                self.wrong_button.pack(side="right")

    def tick(self):
        if self.attempt:
            if self.attempt.due():
                self.submit()
            self.update_clock()
        self.clock_timer = self.root.after(160, self.tick)

    def update_clock(self):
        seconds = self.attempt.seconds()
        minutes, second = divmod(seconds, 60)
        self.clock.configure(text=f"{minutes:02d}:{second:02d}")
        results = self.attempt.results()
        if self.attempt.ended is None:
            answered = sum(bool(chosen) for _, _, chosen in results)
            self.score_label.configure(text=f"已答 {answered}/{len(results)}")
            return
        count = sum(q["answer"] == chosen for _, q, chosen in results)
        suffix = f" · 作答时看过 {len(self.attempt.revealed)} 题解析" if self.attempt.revealed else ""
        if self.submission_pending:
            suffix += " · 错题待保存"
        self.score_label.configure(text=f"已交卷 · 正确 {count}/{len(results)}{suffix}")

    def set_aid(self, status, result):
        self.aid_status.configure(text=status)
        self.aid_result.configure(state="normal")
        self.aid_result.delete("1.0", "end")
        self.aid_result.insert("1.0", result)
        self.aid_result.configure(state="disabled")
        self.aid_result.yview_moveto(0)
        if result:
            self.aid_toggle.pack(side="right")
            self.set_aid_expanded(True)
        else:
            self.aid_toggle.pack_forget()
            self.set_aid_expanded(False)

    def set_aid_expanded(self, expanded):
        if expanded:
            self.aid_frame.pack(fill="x")
        else:
            self.aid_frame.pack_forget()
        self.aid_toggle.configure(text="收起" if expanded else "展开")

    def toggle_aid(self):
        self.set_aid_expanded(not self.aid_frame.winfo_manager())

    def request_translation(self):
        if not self.attempt or not self.attempt.aids_open or self.pen_active or self.translating:
            return
        widget = self.selection
        ranges = widget.selected() if widget is not None else []
        if not ranges:
            self.set_aid(SELECT_PROMPT, "")
            return
        self.token += 1
        pieces = []
        previous_end = None
        for _, start, end in ranges:
            if previous_end is not None:
                gap = widget.get(previous_end, start)
                pieces.append(gap if gap.isspace() else "\n")
            pieces.append(widget.get(start, end))
            previous_end = end
        content = "".join(pieces).strip()
        segments = [segment for segment, _, _ in ranges]
        saved = None
        if WORD.fullmatch(content):
            word, meaning = find_word(self.bank["dictionary"], content)
            article = self.current_article()
            origin = f"{paper_label(article)}第 {article['part']} 篇"
            if self.attempt.mode == "training":
                saved = (word, content, segments[0].english, origin)
            if meaning:
                self.set_aid("本地词库" + self.save_word(saved, meaning), f"{content}  {meaning}")
                return
        elif all(segment.chinese and start == segment.start and end == segment.end
                 for segment, start, end in ranges):
            self.set_aid("题库译文", "\n".join(segment.chinese for segment in segments))
            return
        if not any(char.isascii() and char.isalpha() for char in content):
            self.set_aid(SELECT_PROMPT, "")
            return
        self.translating = True
        self.refresh_translate_button()
        self.set_aid("正在用 Argos 离线翻译…", "")
        self.translations.submit(self.token, content, saved)

    def save_word(self, saved, meaning):
        if saved is None:
            return ""
        word, surface, context, origin = saved
        try:
            self.records.remember(word, surface, meaning, context, origin)
        except sqlite3.Error:
            LOGGER.exception("单词本保存失败")
            return " · 单词本保存失败"
        return " · 已加入单词本"

    def receive_translations(self):
        while not self.translations.results.empty():
            token, result, saved = self.translations.results.get_nowait()
            suffix = self.save_word(saved, result) if result else ""
            if token == self.token and self.attempt:
                self.translating = False
                self.refresh_translate_button()
                if result:
                    self.set_aid(f"Argos 离线译文{suffix}", f"{saved[1]}  {result}" if saved else result)
                else:
                    self.set_aid(f"Argos 离线翻译失败{suffix}", "可重试，或选中完整句子查看题库译文。")
        self.translation_timer = self.root.after(100, self.receive_translations)

    def refresh_translate_button(self):
        self.translate_button.state(["disabled" if self.pen_active or self.translating else "!disabled"])

    def show_records(self, view, title, label, unit, rows, empty_title, empty_hint, no_records):
        self.clear()
        self.select_nav(view)
        surface = self.centered(950)
        heading = tk.Frame(surface, bg=BG)
        heading.pack(fill="x", pady=(0, px(surface, 15)))
        self.label(heading, title, size=21, bold=True).pack(side="left")
        self.label(heading, f"{len(rows)} {unit}", size=10, fg=MUTED).pack(side="right")
        records_view = RecordsView(
            surface, rows=rows, label=label, empty_title=empty_title if rows else f"暂无{unit[1:]}",
            empty_hint=empty_hint if rows else no_records, selected=self.record_selection.get(view),
            select=lambda key: self.record_selection.__setitem__(view, key),
        )
        records_view.pack(fill="both", expand=True)
        self.record_deselect = records_view.deselect

    def show_vocabulary(self):
        rows = {
            key: (surface, meaning or "待补充", origin,
                  [(surface + "\n", "title"), ((meaning or "暂未收录独立释义") + "\n", "muted"),
                   ("原文语境\n", "heading"), (context, "english")])
            for key, surface, meaning, context, origin in self.records.vocabulary()
        }
        self.show_records("vocabulary", "单词本", "单词", "个单词", rows, "选择一个单词",
                          "查看释义和这个词出现的原文。", "在训练中选中英文单词，点击「翻译」即可收录。")

    def show_mistakes(self):
        rows = {}
        for article_id, number, choice, count in self.records.mistakes():
            article = self.articles.get(article_id)
            if article is None:
                continue
            question = next((item for item in article["questions"] if item["no"] == number), None)
            if question is None:
                continue
            source = f"{paper_label(article)} · 第 {article['part']} 篇 · 第 {number} 题"
            sentences = [s for paragraph in article["paragraphs"] for s in paragraph]
            parts = [(question["stem"] + "\n", "title"), (question["stem_zh"] + "\n", "muted"),
                     (f"  你的答案  {choice or '未作答'}  ", "given"), ("    ", ""),
                     (f"  参考答案  {question['answer']}  ", "answer"), ("\n", "answer-gap")]
            for letter in LETTERS:
                parts.extend([(f"{letter}.  {question['options'][letter]}\n", "english"),
                              (question["options_zh"][letter] + "\n", "option-zh")])
            parts.extend([("答案解析\n", "heading"), (question["explanation"] + "\n", ""),
                          ("原文依据\n", "heading")])
            for index in question["evidence"]:
                sentence = sentences[index - 1]
                parts.extend([(sentence["en"] + "\n", "english"), (sentence["zh"] + "\n", "muted")])
            rows[(article_id, number)] = (question["stem"], source, f"{source}  ·  记录 {count} 次", parts)
        self.show_records("mistakes", "错题本", "题目", "道错题", rows, "选择一道错题",
                          "查看作答、解析和原文依据。", "交卷后，错题和未作答的题目会出现在这里。")


def run():
    parser = argparse.ArgumentParser(description="CET-4 仔细阅读桌面版")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--data-dir", type=Path, default=HOME)
    args = parser.parse_args()
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.report_callback_exception = lambda exc, value, trace: LOGGER.error(
        "界面操作失败", exc_info=(exc, value, trace))
    try:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=args.data_dir / "app.log", encoding="utf-8", level=logging.ERROR)
        Reader(root, load_bank(ROOT / "bank.json"), args.data_dir / "study.sqlite3")
    except (OSError, ValueError, sqlite3.Error) as error:
        LOGGER.exception("启动失败")
        root.withdraw()
        if records_busy(error):
            detail = "学习记录正在被其他程序占用。请关闭正在使用记录的程序后重试。"
        else:
            detail = "无法读取题库或打开学习记录。请检查程序文件和记录目录。"
        messagebox.showerror("无法启动 CET-4 Reader", f"{detail}\n\n记录目录：{args.data_dir}", parent=root)
        root.destroy()
        return 1
    root.mainloop()


if __name__ == "__main__":
    raise SystemExit(run())

import argparse
import ctypes
import logging
import sys
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import messagebox, ttk

from core import HOME, LETTERS, VERSION, WORD, Attempt, Records, Stroke, find_word, load_bank
from ink import InkOverlay
from offline import TranslationWorker


BG = "#edf3f6"
WHITE = "#ffffff"
INK = "#14293c"
MUTED = "#4b6274"
NAVY = "#16334b"
ACCENT = "#117668"
LINE = "#c9dae3"
GOOD = "#136651"
BAD = "#a32732"
CHINESE = "Microsoft YaHei UI"
ENGLISH = "Georgia"
ROOT = Path(__file__).resolve().parent
SELECT_PROMPT = "在原文或题目中选中文字后点击「翻译」。"


@dataclass(frozen=True)
class Segment:
    key: str
    start: str
    end: str
    english: str
    chinese: str


class StudyText(tk.Text):
    def __init__(self, parent, *, size=13, padding=20, **kwargs):
        super().__init__(parent, bg=WHITE, fg=INK, relief="flat", bd=0,
                         height=1, width=1, wrap="word", font=(ENGLISH, size),
                         padx=padding, pady=14, selectbackground="#a8ded6",
                         selectforeground=INK, exportselection=False, **kwargs)
        self.segments = []
        self.ink_starts = {}
        self.tag_configure("title", font=(ENGLISH, size + 6, "bold"), spacing3=12)
        self.tag_configure("label", font=(CHINESE, 10), foreground=MUTED, spacing3=5)
        self.tag_configure("stem", font=(ENGLISH, size, "bold"))
        self.tag_configure("paragraph", spacing1=2, spacing3=9)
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
        # Embedded radio buttons and explanatory text never belong to a source segment.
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
        self.configure_style()
        self.header = tk.Frame(root, bg=NAVY, padx=22, pady=10)
        self.header.pack(fill="x")
        tk.Label(self.header, text="CET-4  仔细阅读", bg=NAVY, fg=WHITE,
                 font=(CHINESE, 16, "bold")).pack(side="left", padx=(0, 35))
        self.nav_buttons = []
        for label, view in (("题库", "home"), ("错题本", "mistakes"), ("单词本", "vocabulary")):
            button = ttk.Button(self.header, text=label, style="Nav.TButton",
                                command=lambda v=view: self.navigate(v))
            button.pack(side="left", padx=(0, 6))
            self.nav_buttons.append(button)
        self.host = tk.Frame(root, bg=BG)
        self.host.pack(fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", self.escape_pen, add="+")
        self.show_home()
        self.clock_timer = self.root.after(160, self.tick)
        self.translation_timer = self.root.after(100, self.receive_translations)

    def configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TButton", font=(CHINESE, 10), padding=(11, 6),
                        background=WHITE, foreground=INK, bordercolor=LINE)
        style.map("TButton", background=[("active", "#dbeeea")])
        style.configure("Accent.TButton", background=ACCENT, foreground=WHITE,
                        bordercolor=ACCENT)
        style.map("Accent.TButton", background=[("active", "#0c6256")])
        style.configure("Nav.TButton", background="#24465f", foreground=WHITE,
                        bordercolor="#24465f", padding=(12, 5))
        style.map("Nav.TButton", background=[("active", "#335e7a")])
        style.configure("Option.TRadiobutton", background=WHITE, foreground=INK,
                        font=("Segoe UI", 10, "bold"), padding=0)
        style.map("Option.TRadiobutton", background=[("active", WHITE)])
        style.configure("TCheckbutton", font=(CHINESE, 10), background=BG, foreground=INK)
        style.configure("Treeview", font=(CHINESE, 11), rowheight=self.root.winfo_pixels("23p"), background=WHITE,
                        fieldbackground=WHITE, foreground=INK)
        style.configure("Treeview.Heading", font=(CHINESE, 10, "bold"), foreground=INK)

    def button(self, parent, title, action, *, primary=False):
        return ttk.Button(parent, text=title, command=action,
                          style="Accent.TButton" if primary else "TButton")

    def label(self, parent, text, *, size=11, bg=BG, fg=INK, bold=False, **kwargs):
        return tk.Label(parent, text=text, fg=fg, bg=bg,
                        font=(CHINESE, size, "bold" if bold else "normal"), **kwargs)

    def clear(self):
        self.token += 1
        self.selection = None
        self.translating = False
        self.pen_active = False
        for child in self.host.winfo_children():
            child.destroy()

    def navigate(self, view):
        if self.attempt and self.attempt.ended is None:
            if not messagebox.askyesno("结束当前作答", "离开会结束这次作答。确定离开吗？",
                                       parent=self.root, default="no"):
                return
        if self.pen_active:
            self.set_pen(False)
        self.attempt = None
        {"home": self.show_home, "mistakes": self.show_mistakes,
         "vocabulary": self.show_vocabulary}[view]()

    def close(self):
        if not self.attempt or self.attempt.ended is not None or messagebox.askyesno(
                "退出", "退出会结束这次作答。确定退出吗？", parent=self.root, default="no"):
            if self.pen_active:
                self.set_pen(False)
            self.root.after_cancel(self.clock_timer)
            self.root.after_cancel(self.translation_timer)
            self.records.db.close()
            self.root.destroy()

    def show_home(self):
        self.clear()
        surface = tk.Frame(self.host, bg=BG, padx=28, pady=21)
        surface.pack(fill="both", expand=True)
        self.label(surface, "2026 年 6 月 · 四级仔细阅读", size=23, bold=True).pack(anchor="w")
        self.label(surface, "训练按篇正计时，考试按套倒计时 25 分钟。",
                   fg=MUTED).pack(anchor="w", pady=(5, 18))
        for set_no in sorted({a["set"] for a in self.articles.values()}):
            articles = [a for a in self.articles.values() if a["set"] == set_no]
            card = tk.Frame(surface, bg=WHITE, padx=18, pady=13, highlightbackground=LINE,
                            highlightthickness=1)
            card.pack(fill="x", pady=(0, 13))
            heading = tk.Frame(card, bg=WHITE)
            heading.pack(fill="x", pady=(0, 8))
            self.label(heading, f"第 {set_no} 套", bg=WHITE, size=15, bold=True).pack(side="left")
            self.button(heading, "开始考试 · 10 题",
                        lambda items=articles: self.start("exam", items), primary=True).pack(side="right")
            for article in articles:
                row = tk.Frame(card, bg=WHITE)
                row.pack(fill="x", pady=3)
                self.label(row, f"第 {article['part']} 篇", fg=MUTED, bg=WHITE).pack(side="left", padx=(0, 14))
                self.button(row, "单篇训练", lambda item=article: self.start("training", [item])).pack(side="right")
                tk.Label(row, text=article["title"], anchor="w", justify="left", wraplength=650,
                         bg=WHITE, fg=INK, font=(ENGLISH, 12)).pack(side="left", padx=(0, 12))

    def start(self, mode, articles):
        self.attempt = Attempt(mode, articles)
        self.exam_ink_history.clear()
        self.current = 0
        self.filter_wrong = False
        self.show_study()
        self.update_clock()

    def show_study(self):
        self.clear()
        bar = tk.Frame(self.host, bg=BG, padx=19, pady=10)
        bar.pack(fill="x")
        mode = "考试模式" if self.attempt.mode == "exam" else "训练模式"
        self.label(bar, mode, bold=True, size=13).pack(side="left", padx=(0, 14))
        self.clock = tk.Label(bar, bg=BG, fg=ACCENT, font=("Consolas", 19, "bold"), width=7)
        self.clock.pack(side="left")
        for index, article in enumerate(self.attempt.articles):
            self.button(bar, f"第 {article['part']} 篇",
                        lambda i=index: self.switch_article(i)).pack(side="left", padx=(6, 0))
        self.score_label = self.label(bar, "", fg=MUTED)
        self.score_label.pack(side="left", padx=12)
        self.submit_button = self.button(bar, "交卷", self.manual_submit, primary=True)
        self.submit_button.pack(side="right")
        self.wrong_button = self.button(bar, "只看错题", self.toggle_wrong)
        self.pen_button = self.button(bar, "画笔", lambda: self.set_pen(not self.pen_active))
        if sys.platform == "win32":
            self.pen_button.pack(side="right", padx=(0, 6))

        self.pen_bar = tk.Frame(self.host, bg=BG, padx=19, pady=3)
        self.ink_choices(self.pen_bar, self.ink_tool, (("画笔", "pen"), ("橡皮", "eraser")), self.update_ink_tools)
        self.pen_options = tk.Frame(self.pen_bar, bg=BG)
        self.ink_choices(self.pen_options, self.pen_color, (("红笔", "red"), ("黑笔", "black")))
        self.ink_choices(self.pen_options, self.pen_width, (("细", "small"), ("中", "medium"), ("粗", "large")))
        self.eraser_options = tk.Frame(self.pen_bar, bg=BG)
        self.ink_choices(self.eraser_options, self.eraser_mode,
                         (("局部擦除", "partial"), ("整笔擦除", "whole")), self.update_ink_tools)
        self.ink_choices(self.eraser_options, self.eraser_size,
                         (("小", "small"), ("中", "medium"), ("大", "large")), self.update_ink_tools)
        self.undo_button = self.button(self.pen_bar, "撤销", self.undo_stroke)
        self.undo_button.pack(side="left", padx=(10, 0))
        self.label(self.pen_bar, "中键拖动当前栏", fg=MUTED).pack(side="left", padx=12)

        self.pane_frame = tk.Frame(self.host, bg=BG, padx=18, pady=2)
        self.pane_frame.pack(fill="both", expand=True)
        panes = tk.PanedWindow(self.pane_frame, sashwidth=8, background=BG, borderwidth=0,
                               orient="horizontal", showhandle=False, opaqueresize=True)
        panes.pack(fill="both", expand=True)
        self.article = self.make_pane(panes, "原文", 13, round(self.study_width * 0.53), "article")
        self.question_view = self.make_pane(panes, "题目与选项", 12, round(self.study_width * 0.42), "questions")

        self.aid_area = tk.Frame(self.host, bg=BG, padx=18, pady=8)
        actions = tk.Frame(self.aid_area, bg=BG)
        actions.pack(fill="x", pady=(0, 4))
        self.translate_button = self.button(actions, "翻译", self.request_translation)
        self.translate_button.pack(side="left")
        self.aid_status = self.label(actions, SELECT_PROMPT, fg=MUTED)
        self.aid_status.pack(side="left", padx=5)
        result_frame = tk.Frame(self.aid_area, bg=WHITE)
        result_frame.pack(fill="x")
        self.aid_result = tk.Text(result_frame, height=3, bg=WHITE, fg=INK, wrap="word",
                                  relief="flat", font=(CHINESE, 11), padx=10, pady=6,
                                  highlightthickness=1, highlightbackground=LINE,
                                  state="disabled")
        result_scroll = ttk.Scrollbar(result_frame, command=self.aid_result.yview)
        self.aid_result.configure(yscrollcommand=result_scroll.set)
        result_scroll.pack(side="right", fill="y")
        self.aid_result.pack(side="left", fill="x", expand=True)
        self.refresh_controls()
        self.show_article()
        self.show_questions()
        self.load_strokes()

    def ink_choices(self, parent, variable, choices, command=None):
        group = tk.Frame(parent, bg=BG)
        group.pack(side="left", padx=(0, 10))
        for label, value in choices:
            ttk.Radiobutton(group, text=label, value=value, variable=variable,
                            command=command).pack(side="left", padx=(0, 4))

    def make_pane(self, parent, title, size, initial_width, pane_key):
        pane = tk.Frame(parent, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
        self.label(pane, title, bg=WHITE, fg=MUTED, bold=True).pack(anchor="w", padx=17, pady=(9, 0))
        body = tk.Frame(pane, bg=WHITE)
        body.pack(fill="both", expand=True)
        text = StudyText(body, size=size)
        scrollbar = ttk.Scrollbar(body, command=text.yview)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        parent.add(pane, minsize=300, width=initial_width, stretch="always")
        text.ink = None
        if sys.platform == "win32":
            text.ink = InkOverlay(
                text, ROOT / "assets" / "pen.cur", lambda: (self.pen_color.get(), self.pen_width.get()),
                lambda color, width, points: self.save_stroke(pane_key, color, width, points),
                self.erase_strokes,
            )

        def scrolled(first, last):
            scrollbar.set(first, last)
            if text.ink is not None:
                text.ink.viewport_changed()

        text.configure(yscrollcommand=scrolled)
        text.bind("<ButtonRelease-1>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<KeyRelease>", lambda event: self.select_widget(event.widget), add="+")
        text.marker_menu = tk.Menu(text, tearoff=False, font=(CHINESE, 10))
        text.bind("<Button-3>", self.selection_menu)
        return text

    def set_pen(self, enabled):
        self.pen_active = enabled
        self.pen_button.configure(text="关闭画笔" if enabled else "画笔")
        if enabled:
            self.pen_bar.pack(fill="x", before=self.pane_frame)
            self.selection = None
        else:
            self.pen_bar.pack_forget()
        for text in (self.article, self.question_view):
            if enabled:
                text.tag_remove("sel", "1.0", "end")
        self.update_ink_tools()
        self.refresh_translate_button()

    def update_ink_tools(self):
        tool = self.ink_tool.get() if self.pen_active else None
        self.pen_options.pack_forget()
        self.eraser_options.pack_forget()
        if tool is not None:
            options = self.pen_options if tool == "pen" else self.eraser_options
            options.pack(side="left", before=self.undo_button)
        for text in (self.article, self.question_view):
            if text.ink is not None:
                text.ink.set_tool(tool, self.eraser_size.get(), self.eraser_mode.get() == "whole")

    def escape_pen(self, event):
        if self.pen_active:
            self.set_pen(False)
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

    def save_stroke(self, pane, color, width, points):
        article = self.current_article()["id"]
        if self.attempt.mode == "training":
            stroke = self.records.save_stroke(article, pane, color, width, points)
        else:
            stroke_id = self.ink_strokes[-1].id + 1 if self.ink_strokes else 1
            stroke = Stroke(stroke_id, pane, color, width, [points])
        self.ink_strokes.append(stroke)
        self.ink_history.append(([], [stroke]))
        self.show_strokes()

    def erase_strokes(self, changes):
        before = [stroke for stroke in self.ink_strokes if stroke.id in changes]
        after = [stroke for stroke in changes.values() if stroke is not None]
        self.replace_strokes(before, after)
        self.ink_history.append((before, after))
        self.show_strokes()

    def replace_strokes(self, removed, added):
        if self.attempt.mode == "training":
            self.records.replace_strokes(self.current_article()["id"], removed, added)
        removed_ids = {stroke.id for stroke in removed}
        kept = [stroke for stroke in self.ink_strokes if stroke.id not in removed_ids]
        self.ink_strokes[:] = sorted(kept + added, key=lambda stroke: stroke.id)

    def undo_stroke(self):
        if self.ink_history:
            before, after = self.ink_history[-1]
            self.replace_strokes(after, before)
            self.ink_history.pop()
        elif self.ink_strokes:
            self.replace_strokes(self.ink_strokes[-1:], [])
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
        updates = widget.update_markers(ranges, action)
        if self.attempt.mode == "training":
            self.records.save_highlights(article, pane, updates)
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
            variable = tk.StringVar(text, chosen)
            for letter in LETTERS:
                text.ink_block(f"{number}:{letter}")
                option = ttk.Radiobutton(text, text=letter, value=letter, variable=variable,
                                         style="Option.TRadiobutton",
                                         command=lambda key=key, v=variable: self.record_answer(key, v.get()))
                option.answer_variable = variable
                if self.attempt.ended is not None:
                    option.state(["disabled"])
                if text.ink is not None:
                    text.ink.bind_pointer(option)
                text.window_create("end", window=option, padx=3)
                text.write("  ")
                text.segment(f"{number}:{letter}", question["options"][letter], question["options_zh"][letter])
                text.write("\n")
            text.write("\n")
            if self.attempt.ended is not None or key in self.attempt.revealed:
                text.ink_block(f"{number}:explanation")
                self.write_explanation(text, question, chosen)
            elif self.attempt.mode == "training":
                text.ink_block(f"{number}:reveal")
                button = self.button(text, "查看答案与解析", lambda k=key: self.reveal(k))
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

    def write_explanation(self, text, question, chosen):
        correct = question["answer"]
        status = "答对" if chosen == correct else ("答错" if chosen else "未作答")
        tag = "correct" if chosen == correct else "incorrect"
        text.write(f"{status}  ·  你的答案 {chosen or '—'}  ·  参考答案 {correct}\n", tag)
        text.write(question["explanation"] + "\n", "explanation")
        button = self.button(text, "定位原文", lambda indices=question["evidence"]: self.highlight(indices))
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
        if self.attempt.ended is None and messagebox.askyesno(
                "提交作答", "现在交卷并查看成绩？", parent=self.root):
            self.submit()

    def submit(self):
        if not self.attempt.submit():
            return
        if self.pen_active:
            self.set_pen(False)
        self.records.record_mistakes(self.attempt.results())
        self.refresh_controls()
        self.show_questions(retain_scroll=True)
        self.update_clock()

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
        self.score_label.configure(text=f"已交卷 · 正确 {count}/{len(results)}{suffix}")

    def set_aid(self, status, result):
        self.aid_status.configure(text=status)
        self.aid_result.configure(state="normal")
        self.aid_result.delete("1.0", "end")
        self.aid_result.insert("1.0", result)
        self.aid_result.configure(state="disabled")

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
            origin = f"2026 年 6 月第 {article['set']} 套第 {article['part']} 篇"
            if self.attempt.mode == "training":
                saved = (word, content, segments[0].english, origin)
                self.records.remember(word, content, meaning, segments[0].english, origin)
            if meaning:
                self.set_aid("本地词库" + (" · 已加入单词本" if saved else ""), f"{content}  {meaning}")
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

    def receive_translations(self):
        while not self.translations.results.empty():
            token, result, saved = self.translations.results.get_nowait()
            if result and saved:
                word, surface, context, origin = saved
                self.records.remember(word, surface, result, context, origin)
            if token == self.token and self.attempt:
                self.translating = False
                self.refresh_translate_button()
                suffix = " · 已加入单词本" if saved else ""
                if result:
                    self.set_aid(f"Argos 离线译文{suffix}", f"{saved[1]}  {result}" if saved else result)
                else:
                    self.set_aid(f"Argos 离线翻译失败{suffix}", "可重试，或选中完整句子查看题库译文。")
        self.translation_timer = self.root.after(100, self.receive_translations)

    def refresh_translate_button(self):
        self.translate_button.state(["disabled" if self.pen_active or self.translating else "!disabled"])

    def list_shell(self, title, headings):
        self.clear()
        container = tk.Frame(self.host, bg=BG, padx=24, pady=18)
        container.pack(fill="both", expand=True)
        self.label(container, title, size=20, bold=True).pack(anchor="w", pady=(0, 11))
        table = tk.Frame(container, bg=BG)
        table.pack(fill="both", expand=True)
        tree = ttk.Treeview(table, columns=list(range(len(headings))), show="headings",
                            height=8, selectmode="browse")
        for index, (name, width) in enumerate(headings):
            tree.heading(index, text=name)
            tree.column(index, width=width, minwidth=65, stretch=index == len(headings) - 1)
        scroll = ttk.Scrollbar(table, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        detail_frame = tk.Frame(container, bg=WHITE)
        detail_frame.pack(fill="both", expand=True, pady=(9, 0))
        detail = tk.Text(detail_frame, wrap="word", bg=WHITE, fg=INK, relief="flat",
                         font=(CHINESE, 11), height=10, padx=13, pady=10, state="disabled")
        scrollbar = ttk.Scrollbar(detail_frame, command=detail.yview)
        detail.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        detail.pack(side="left", fill="both", expand=True)
        return tree, detail

    def write_detail(self, widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def show_vocabulary(self):
        tree, detail = self.list_shell("单词本", (("单词", 155), ("释义", 440), ("出处", 265)))
        rows = self.records.vocabulary()
        if not rows:
            self.write_detail(detail, "在训练中选中英文单词，点击「翻译」即可收录。")
        for index, (_, surface, meaning, _, origin) in enumerate(rows):
            tree.insert("", "end", iid=str(index), values=(surface, meaning or "待补充", origin))

        def show(event):
            if tree.selection():
                _, surface, meaning, context, origin = rows[int(tree.selection()[0])]
                self.write_detail(detail, f"{surface}  {meaning or '暂未收录独立释义'}\n\n{context}\n\n{origin}")

        tree.bind("<<TreeviewSelect>>", show)

    def show_mistakes(self):
        tree, detail = self.list_shell("错题本", (("试卷", 180), ("题号", 75),
                                               ("记录次数", 100), ("题干", 500)))
        rows = [(self.articles[article_id], number, choice, count)
                for article_id, number, choice, count in self.records.mistakes()
                if article_id in self.articles]
        if not rows:
            self.write_detail(detail, "交卷后，错题和未作答的题目会出现在这里。")
        for index, (article, number, _, count) in enumerate(rows):
            q = next(q for q in article["questions"] if q["no"] == number)
            tree.insert("", "end", iid=str(index),
                        values=(f"第 {article['set']} 套 · 第 {article['part']} 篇", number, count, q["stem"]))

        def show(event):
            if not tree.selection():
                return
            article, number, choice, _ = rows[int(tree.selection()[0])]
            q = next(q for q in article["questions"] if q["no"] == number)
            sentences = [s for paragraph in article["paragraphs"] for s in paragraph]
            evidence = "\n\n".join(f"{sentences[i-1]['en']}\n{sentences[i-1]['zh']}" for i in q["evidence"])
            options = "\n".join(f"{l}. {q['options'][l]}\n    {q['options_zh'][l]}" for l in LETTERS)
            self.write_detail(detail, f"{q['stem']}\n{q['stem_zh']}\n\n{options}\n\n"
                              f"你的答案：{choice or '未作答'}    参考答案：{q['answer']}\n"
                              f"{q['explanation']}\n\n原文依据\n{evidence}")

        tree.bind("<<TreeviewSelect>>", show)


def run():
    parser = argparse.ArgumentParser(description="CET-4 仔细阅读桌面版")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--data-dir", type=Path, default=HOME)
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=args.data_dir / "app.log", encoding="utf-8", level=logging.ERROR)
    bank = load_bank(ROOT / "bank.json")
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.report_callback_exception = lambda exc, value, trace: logging.error(
        "界面操作失败", exc_info=(exc, value, trace))
    Reader(root, bank, args.data_dir / "study.sqlite3")
    root.mainloop()


if __name__ == "__main__":
    run()

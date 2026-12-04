import argparse
import ctypes
import logging
import re
import sqlite3
import sys
import tkinter as tk
from collections import deque
from dataclasses import replace
from pathlib import Path
from tkinter import messagebox

from core import (EXAM_NOTICE_SECONDS, EXAM_SECONDS, FONT_FAMILIES, FONT_SIZES, HOME, LETTERS, TIMERS,
                  VERSION, WORD,
                  Attempt, Preferences, Records, Stroke, find_word, format_duration, load_bank)
from ink import PEN_COLORS, TRANSPARENT_COLOR, InkOverlay, make_transparent
from offline import TranslationWorker
from option_rows import OptionRows
from records_view import RecordsView
from study_text import StudyText
from ui import (ACCENT, BAD, BAD_WASH, BAR, BG, CHINESE, ENGLISH, INK, LINE, MUTED, NUMBER_FONT,
                SLOT, WASH, WHITE, Animation, Button, Card, Scrollbar, SegmentedControl, SplitPane, Tooltip,
                blend, draw_icon, hide_floating, light_caption, px, raster_icon, rounded, show_floating)


ROOT = Path(__file__).resolve().parent
LOGGER = logging.getLogger(__name__)
ARTICLE_SIZES = {"small": 12.5, "medium": 13.5, "large": 15}
PART_OF_SPEECH = re.compile(r"^((?:adj|adv|conj|det|interj|n|num|prep|pron|v|vi|vt)\.)\s*(.+)$", re.S)


def records_busy(error):
    code = (getattr(error, "sqlite_errorcode", 0) or 0) & 0xff
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def paper_label(article):
    year, month, _ = article["id"].split("-", 2)
    return f"{year} 年 {int(month)} 月 · 第 {article['set']} 套"


def best_label(result):
    correct, total, elapsed = result
    timing = "未计时" if elapsed is None else f"用时 {format_duration(elapsed)}"
    return f"已做 · 最佳 {correct}/{total} · {timing}"


class LookupPopover(tk.Toplevel):
    def __init__(self, root, surface, word, set_focus):
        super().__init__(root, bg=LINE)
        self.withdraw()
        self.overrideredirect(True)
        self.transient(root)
        self.attributes("-topmost", root.attributes("-topmost"))
        self.word, self.set_focus = word, set_focus
        self.focused_word = False
        panel = tk.Frame(self, bg=WHITE, padx=px(self, 13), pady=px(self, 11))
        panel.pack(fill="both", expand=True, padx=1, pady=1)
        top = tk.Frame(panel, bg=WHITE)
        top.pack(fill="x")
        tk.Label(top, text=surface, font=(ENGLISH, 15, "bold"), bg=WHITE, fg=INK).pack(side="left")
        self.star = Button(top, "☆", self.toggle_star, kind="ghost", tooltip="标记或取消重点")
        self.part = tk.Label(panel, font=(CHINESE, 9), bg=SLOT, fg=MUTED, padx=px(self, 6))
        self.meaning = tk.Label(panel, font=(CHINESE, 11), bg=WHITE, fg=INK, justify="left", anchor="w",
                                wraplength=px(self, 290))
        self.meaning.pack(fill="x", pady=(px(self, 5), 0))

    def show_result(self, result, saved, pending):
        message = result or ("正在离线查词…" if pending else "离线翻译失败，请重试。")
        match = PART_OF_SPEECH.match(message)
        if match and not pending:
            part, message = match.groups()
            self.part.configure(text=part)
            self.part.pack(anchor="w", before=self.meaning, pady=(px(self, 4), 0))
        else:
            self.part.pack_forget()
        self.meaning.configure(text=message + ("" if saved else "\n单词本保存失败"))

    def show_star(self, focused):
        if focused is None:
            self.star.pack_forget()
            return
        self.focused_word = focused
        self.star.configure(text="★" if focused else "☆")
        self.star.set_visual("selected", focused)
        self.star.pack(side="right", padx=(px(self, 12), 0))

    def toggle_star(self):
        if self.set_focus(self.word, not self.focused_word):
            self.show_star(not self.focused_word)

    def open_at(self, x, y, line_height):
        self.anchor = x, y, line_height
        self.update_idletasks()
        x, y = self.location()
        show_floating(self, x, y)
        self.lift()

    def location(self):
        x, y, line_height = self.anchor
        root = self.master
        edge = px(root, 6)
        left, top = root.winfo_rootx() + edge, root.winfo_rooty() + edge
        right, bottom = left + root.winfo_width() - 2 * edge, top + root.winfo_height() - 2 * edge
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(left, min(right - width, x))
        y = y + edge if y + height + edge <= bottom else y - height - line_height
        return max(0, x), max(0, min(bottom - height, max(top, y)))

    def reposition(self):
        self.update_idletasks()
        if not self.winfo_exists():
            return
        if self.animation.job is not None:
            self.animation.cancel()
            self.attributes("-alpha", 1)
        x, y = self.location()
        self.geometry(f"+{x}+{y}")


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
        self.preferences = self.records.preferences()
        self.attempt = None
        self.submission_pending = False
        self.current = 0
        self.filter_wrong = False
        self.selection = None
        self.token = 0
        self.translation_pane = None
        self.translation_pins = {}
        self.translation_parts = deque()
        self.translation_job = None
        self.translation_waiting = None
        self.lookup_window = None
        self.lookup_pane = None
        self.notice = self.notice_job = None
        self.notice_seen = False
        self.study_header = None
        self.vocabulary_quiz = False
        self.translations = TranslationWorker(ROOT / "models")
        self.pen_active = False
        self.pan_space = False
        self.ink_tool = tk.StringVar(root, "pen")
        self.pen_color = tk.StringVar(root, "red")
        self.pen_width = tk.StringVar(root, "medium")
        self.eraser_size = tk.StringVar(root, "medium")
        self.eraser_mode = tk.StringVar(root, "partial")
        self.training_ink_history = {}
        self.exam_ink_history = {}
        self.ink_strokes = []
        self.record_selection = {}
        self.header = tk.Frame(root, bg=BAR)
        self.header.pack(fill="x")
        self.library_header = tk.Frame(self.header, bg=BAR, padx=px(root, 22), pady=px(root, 9))
        self.library_header.pack(fill="x")
        self.library_header.grid_columnconfigure((0, 2), weight=1, uniform="header")
        brand = tk.Frame(self.library_header, bg=BAR)
        brand.grid(row=0, column=0, sticky="w")
        icon = tk.Canvas(brand, width=px(brand, 28), height=px(brand, 28), bg=BAR,
                         highlightthickness=0, bd=0)
        icon.pack(side="left", padx=(0, px(brand, 8)))
        rounded(icon, 0, 0, px(icon, 28), px(icon, 28), px(icon, 8), fill=WASH, outline="")
        draw_icon(icon, "book", px(icon, 5), px(icon, 5), px(icon, 18), ACCENT)
        self.label(brand, "CET-4 Reader", size=12, bg=BAR, bold=True).pack(side="left")
        self.navigation = SegmentedControl(self.library_header,
                                           {"home": "题库", "mistakes": "错题本", "vocabulary": "单词本"},
                                           self.navigate)
        self.navigation.grid(row=0, column=1)
        self.settings_button = self.button(self.library_header, "设置", lambda: self.navigate("settings"), kind="ghost")
        self.settings_button.grid(row=0, column=2, sticky="e")
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")
        self.host = tk.Frame(root, bg=BG)
        self.host.pack(fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", self.escape_pen, add="+")
        self.root.bind("<Control-z>", self.undo_shortcut, add="+")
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
        self.library_header.pack(fill="x")
        self.navigation.select(view)
        self.settings_button.set_visual("selected", view == "settings")

    def centered(self, maximum):
        container = tk.Frame(self.host, bg=BG)
        container.pack(fill="both", expand=True)
        body = tk.Frame(container, bg=BG, pady=px(container, 24))
        body.place(relx=0.5, y=0, anchor="n", relheight=1)
        container.bind("<Configure>", lambda event: body.place_configure(
            width=max(1, min(px(body, maximum), event.width - px(body, 48)))))
        return body

    def clear(self):
        self.clear_translation(immediate=True)
        self.hide_exam_notice()
        self.notice = None
        if self.study_header is not None:
            self.study_header.destroy()
            self.study_header = None
        self.selection = None
        self.pen_active = False
        self.record_deselect = None
        for child in self.host.winfo_children():
            child.destroy()

    def confirm_leave(self, action):
        if self.submission_pending:
            return messagebox.askyesno("成绩和错题记录待保存", f"可返回阅卷页重试保存。确定{action}并放弃本次记录吗？",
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
             "vocabulary": self.show_vocabulary, "settings": self.show_settings}[view]()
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
            self.clear_translation(immediate=True)
            self.hide_exam_notice()
            self.root.after_cancel(self.clock_timer)
            self.root.after_cancel(self.translation_timer)
            self.records.db.close()
            self.root.destroy()

    def show_home(self):
        best = self.records.best_results()
        self.clear()
        self.select_nav("home")
        surface = self.centered(920)
        self.label(surface, "四级仔细阅读", size=18, bold=True).pack(anchor="w")
        self.label(surface, f"训练按篇进行。考试每套限时 {EXAM_SECONDS // 60} 分钟，到时自动交卷。",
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
        for session, articles in papers.items():
            card = Card(papers_view, padding=16)
            card.pack(fill="x", pady=(0, px(surface, 13)))
            heading = tk.Frame(card.body, bg=WHITE)
            heading.pack(fill="x", pady=(0, px(heading, 6)))
            self.label(heading, paper_label(articles[0]), bg=WHITE, size=15, bold=True).pack(side="left")
            self.button(heading, "开始考试 · 10 题",
                        lambda items=articles: self.start("exam", items), primary=True).pack(side="right")
            exam_result = best.get(("exam", session))
            if exam_result is not None:
                self.label(card.body, best_label(exam_result), bg=WHITE, fg=ACCENT, size=10).pack(
                    anchor="w", pady=(0, px(card, 4)))
            for article in articles:
                tk.Frame(card.body, bg=LINE, height=1).pack(fill="x", pady=px(card, 4))
                row = tk.Frame(card.body, bg=WHITE)
                row.pack(fill="x")
                self.label(row, f"第 {article['part']} 篇", fg=MUTED, bg=WHITE).pack(side="left", padx=(0, px(row, 13)))
                self.button(row, "单篇训练", lambda item=article: self.start("training", [item])).pack(side="right")
                details = tk.Frame(row, bg=WHITE)
                details.pack(side="left", fill="x", expand=True, padx=(0, px(row, 12)))
                title = tk.Label(details, text=article["title"], anchor="w", justify="left", wraplength=px(row, 500),
                                 bg=WHITE, fg=INK, font=(ENGLISH, 12))
                title.pack(fill="x")
                details.bind("<Configure>", lambda event, label=title: label.configure(wraplength=event.width))
                training_result = best.get(("training", article["id"]))
                if training_result is not None:
                    self.label(details, best_label(training_result), bg=WHITE, fg=ACCENT, size=10).pack(anchor="w")
        bind_scrolling(canvas)

    def show_settings(self):
        self.clear()
        self.select_nav("settings")
        surface = self.centered(680)
        self.label(surface, "设置", size=18, bold=True).pack(anchor="w", pady=(0, px(surface, 16)))
        card = Card(surface, padding=18)
        card.pack(fill="x")
        timer = tk.StringVar(surface, self.preferences.timer)
        family = tk.StringVar(surface, self.preferences.family)
        size = tk.StringVar(surface, self.preferences.size)
        for title, variable, choices in (
                ("训练计时", timer, TIMERS.items()),
                ("英文字体", family, ((name, name) for name in FONT_FAMILIES)),
                ("字号", size, ((key, label) for key, (label, _) in FONT_SIZES.items()))):
            self.label(card.body, title, bg=WHITE, size=13, bold=True).pack(anchor="w")
            row = tk.Frame(card.body, bg=WHITE)
            row.pack(fill="x", pady=(px(card, 4), px(card, 13)))
            for key, label in choices:
                face = (key, 11) if variable is family else (CHINESE, 11)
                button = tk.Radiobutton(row, text=label, variable=variable, value=key, font=face, bg=BAR,
                                        activebackground=SLOT, fg=INK, selectcolor=WASH, highlightthickness=1,
                                        highlightbackground=WHITE, highlightcolor=ACCENT, indicatoron=False,
                                        padx=px(row, 11), pady=px(row, 4), bd=0, relief="flat", overrelief="flat")
                button.pack(side="left", padx=(0, px(row, 12)))
        actions = tk.Frame(card.body, bg=WHITE)
        actions.pack(fill="x")
        status = self.label(actions, "", bg=WHITE, fg=MUTED, size=10)
        status.pack(side="left")

        def save():
            preferences = replace(self.preferences, timer=timer.get(), family=family.get(), size=size.get())
            try:
                self.records.save_preferences(preferences)
            except sqlite3.Error:
                LOGGER.exception("设置保存失败")
                status.configure(text="设置未能保存，请重试。")
                return
            self.preferences = preferences
            status.configure(text="已保存")

        self.button(actions, "保存设置", save, primary=True).pack(side="right")

    def start(self, mode, articles):
        self.attempt = Attempt(mode, articles, timer=self.preferences.timer)
        self.submission_pending = False
        self.exam_ink_history.clear()
        self.current = 0
        self.filter_wrong = False
        self.notice_seen = False
        self.show_study()
        self.update_clock()

    def show_study(self):
        self.clear()
        self.library_header.pack_forget()
        self.study_header = toolbar = tk.Frame(self.header, bg=BAR, padx=px(self.header, 22), pady=px(self.header, 9))
        toolbar.pack(fill="x")
        toolbar.grid_columnconfigure((0, 2), weight=1, uniform="study")
        left = tk.Frame(toolbar, bg=BAR)
        left.grid(row=0, column=0, sticky="w")
        self.button(left, "‹ 题库", lambda: self.navigate("home"), kind="ghost").pack(side="left")
        self.label(left, paper_label(self.current_article()), bg=BAR, bold=True).pack(
            side="left", padx=(px(left, 7), 0))

        choices = {index: f"第 {article['part']} 篇" for index, article in enumerate(self.attempt.articles)}
        self.article_switcher = None
        if len(choices) > 1:
            self.article_switcher = SegmentedControl(toolbar, choices, self.switch_article)
            self.article_switcher.grid(row=0, column=1)
            self.article_switcher.select(self.current)
        else:
            self.label(toolbar, choices[0], bg=BAR, fg=MUTED).grid(row=0, column=1)

        actions = tk.Frame(toolbar, bg=BAR)
        actions.grid(row=0, column=2, sticky="e")
        self.submit_button = self.button(actions, "交卷", self.manual_submit, primary=True)
        self.submit_button.pack(side="right")
        self.wrong_button = self.button(actions, "只看错题", self.toggle_wrong)
        self.pen_button = self.button(actions, "批注", lambda: self.set_pen(not self.pen_active))
        if sys.platform == "win32":
            self.pen_button.pack(side="right", padx=(0, px(toolbar, 6)))
        self.clock_pill = Card(actions, outer=BAR, fill=SLOT, radius=12, padding=4, inset_x=8, shadow=False)
        if self.attempt.mode == "training" and self.attempt.timer == "live":
            self.clock_pill.pack(side="right", padx=(0, px(toolbar, 6)))
        self.clock = tk.Label(self.clock_pill.body, bg=SLOT, fg=INK, font=(NUMBER_FONT, 12, "bold"), width=6)
        self.clock.pack()

        status = tk.Frame(self.host, bg=BG, padx=px(self.host, 22), pady=px(self.host, 7))
        status.pack(fill="x")
        mode = "考试模式" if self.attempt.mode == "exam" else "训练模式"
        self.label(status, mode, bold=True).pack(side="left", padx=(0, px(status, 12)))
        self.score_label = self.label(status, "", fg=MUTED)
        self.score_label.pack(side="left")
        if self.attempt.mode == "exam":
            self.make_exam_notice(status)

        self.pane_frame = tk.Frame(self.host, bg=BG, padx=px(self.host, 17), pady=px(self.host, 7))
        self.pane_frame.pack(fill="both", expand=True)
        panes = SplitPane(self.pane_frame)
        panes.pack(fill="both", expand=True)
        article_size = -px(panes, ARTICLE_SIZES[self.preferences.size] * 96 / 72)
        self.article = self.make_pane(panes, "原文", article_size, round(self.study_width * 0.52), "article")
        self.question_view = self.make_pane(panes, "题目与选项", 12 + self.preferences.font_delta,
                                            round(self.study_width * 0.44), "questions")
        self.make_ink_dock()

        self.refresh_controls()
        self.show_article()
        self.show_questions()
        self.load_strokes()

    def make_exam_notice(self, status):
        self.notice = tk.Canvas(status, bg=BG, width=px(status, 155), height=px(status, 27),
                                bd=0, highlightthickness=0, takefocus=False)
        w, h = int(self.notice.cget("width")), int(self.notice.cget("height"))
        self.notice_fill = rounded(self.notice, 0, 0, w - 1, h - 1, px(status, 8), fill=BAD_WASH, outline="")
        draw_icon(self.notice, "warning", px(status, 9), (h - px(status, 15)) / 2, px(status, 15), BAD)
        self.notice.create_text(px(status, 30), h / 2, anchor="w", text="考试剩余 5 分钟",
                                font=(CHINESE, 10), fill=BAD)
        self.notice_animation = Animation(self.notice)

    def show_exam_notice(self):
        self.notice_seen = True
        self.notice.place(relx=1, rely=0.5, anchor="e")
        self.notice_animation.play(300, lambda t: self.notice.itemconfigure(self.notice_fill, fill=blend(BG, BAD_WASH, t)))
        self.notice_job = self.root.after(3000, self.hide_exam_notice)

    def hide_exam_notice(self):
        if self.notice_job is not None:
            self.root.after_cancel(self.notice_job)
            self.notice_job = None
        if self.notice is not None:
            self.notice_animation.cancel()
            self.notice.place_forget()

    def make_ink_dock(self):
        outer = TRANSPARENT_COLOR if sys.platform == "win32" else BG
        self.pen_bar = Card(self.pane_frame, outer=outer, radius=18, padding=5, inset_x=10,
                            keyed=sys.platform == "win32")
        self.dock_animation = Animation(self.pen_bar)
        self.dock_rise = 0
        if sys.platform == "win32":
            make_transparent(self.pen_bar, passthrough=False)
        self.dock_offset = self.dock_grab = None
        self.ink_buttons = []
        body = self.pen_bar.body
        grip = tk.Canvas(body, width=px(body, 26), height=px(body, 31), bg=WHITE,
                         bd=0, highlightthickness=0, cursor="fleur")
        grip.pack(side="left", padx=(px(body, 3), 0))
        grip.bind("<Configure>", lambda event: raster_icon(grip, "grip", px(grip, 17), MUTED))
        Tooltip(grip, "拖动工具条")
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
        self.ink_choice(self.eraser_options, self.eraser_mode, "partial", "局部擦除", icon="partial-erase")
        self.ink_choice(self.eraser_options, self.eraser_mode, "whole", "整笔擦除", icon="whole-erase")
        self.dock_divider(self.eraser_options)
        for key, title, size in (("small", "小橡皮 · 18 px", 6), ("medium", "中橡皮 · 42 px", 10),
                                 ("large", "大橡皮 · 96 px", 16)):
            self.ink_choice(self.eraser_options, self.eraser_size, key, title, dot_size=size)
        self.dock_divider(body)
        self.undo_button = Button(body, command=self.undo_stroke, kind="ghost", icon="undo", tooltip="撤销 (Ctrl+Z)")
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
        self.pen_bar.place(x=x, y=y + self.dock_rise, anchor="n", bordermode="outside")
        self.pen_bar.lift()

    def make_pane(self, parent, title, size, initial_width, pane_key):
        pane = Card(parent, padding=7, shadow=False)
        top = tk.Frame(pane.body, bg=WHITE, height=px(pane, 36))
        top.pack(fill="x", padx=px(pane, 19), pady=(px(pane, 8), px(pane, 3)))
        top.pack_propagate(False)
        title_mark = tk.Canvas(top, bg=WHITE, width=px(top, 4), height=px(top, 17),
                               bd=0, highlightthickness=0)
        rounded(title_mark, 0, 0, px(top, 4), px(top, 17), px(top, 2), fill=ACCENT, outline="")
        title_mark.pack(side="left", padx=(0, px(top, 8)))
        self.label(top, title, bg=WHITE, bold=True, size=11).pack(side="left")
        if pane_key == "article":
            self.quick_button = Button(top, "即时查词", self.toggle_quick_lookup, kind="ghost",
                                       selected=self.preferences.quick_lookup, tooltip="双击单词查看释义")
        else:
            self.question_jump = tk.Frame(top, bg=WHITE)
            self.question_jump.pack(side="right")
            self.question_jumps = {}
        body = tk.Frame(pane.body, bg=WHITE)
        body.pack(fill="both", expand=True)
        text = StudyText(body, family=self.preferences.family, size=size, translation_size=11 + self.preferences.font_delta)
        scrollbar = Scrollbar(body, text.scroll, wheel=text.wheel)
        # Keep the scroll thumb clickable without subtracting from the text column.
        text.pack(fill="both", expand=True)
        scrollbar.place(relx=1, y=0, relheight=1, anchor="ne")
        parent.add(pane, minsize=px(pane, 310), width=initial_width, stretch="always")
        text.ink = None
        if sys.platform == "win32":
            text.ink = InkOverlay(
                text, lambda: (self.pen_color.get(), self.pen_width.get()),
                lambda color, width, points: self.save_stroke(pane_key, color, width, points),
                self.erase_strokes, lambda: self.pan_space,
            )
        if pane_key == "questions":
            text.options = OptionRows(text, self.record_answer,
                                      lambda: self.attempt.ended is None and not self.pen_active, self.lookup_enabled)

        view = text.yview()

        def scrolled(first, last):
            nonlocal view
            new_view = float(first), float(last)
            if new_view != view and self.lookup_pane is text:
                self.clear_translation()
            view = new_view
            scrollbar.set(first, last)
            if text.ink is not None:
                text.ink.viewport_changed()
            if text.options is not None:
                text.options.invalidate()

        text.configure(yscrollcommand=scrolled)
        if text.options is not None:
            text.bind("<Configure>", lambda event: text.options.invalidate(), add="+")
        text.bind("<MouseWheel>", text.wheel, add="+")
        text.bind("<ButtonRelease-1>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<Double-Button-1>", self.quick_lookup_click)
        text.bind("<KeyPress-space>", lambda event: self.space_pan(True))
        text.bind("<KeyRelease-space>", lambda event: self.space_pan(False))
        text.bind("<FocusOut>", lambda event: setattr(self, "pan_space", False), add="+")
        text.bind("<KeyRelease>", lambda event: self.select_widget(event.widget), add="+")
        text.marker_menu = tk.Menu(text, tearoff=False, font=(CHINESE, 10))
        text.bind("<Button-3>", self.selection_menu)
        return text

    def set_pen(self, enabled):
        if enabled:
            self.question_view.options.commit_click()
        self.pen_active = enabled
        self.pen_button.configure(text="退出批注" if enabled else "批注")
        self.pen_button.set_visual("selected", enabled)
        self.pan_space = False
        if enabled:
            self.selection = None
            if self.lookup_window is not None:
                self.clear_translation(immediate=True)
            self.article.focus_set()
        for text in (self.article, self.question_view):
            if enabled:
                text.tag_remove("sel", "1.0", "end")
        self.question_view.options.set_hover(None)
        self.update_ink_tools()
        if enabled:
            self.animate_dock(1)
        else:
            self.animate_dock(0)

    def update_ink_tools(self):
        tool = self.ink_tool.get() if self.pen_active else None
        if tool is not None:
            self.pen_options.pack_forget()
            self.eraser_options.pack_forget()
            options = self.pen_options if tool == "pen" else self.eraser_options
            options.pack(side="left", after=self.mode_divider)
            self.position_dock()
        for button, variable, value in self.ink_buttons:
            button.set_visual("selected", variable.get() == value)
        for text in (self.article, self.question_view):
            if text.ink is not None:
                text.ink.set_tool(tool, self.eraser_size.get(), self.eraser_mode.get() == "whole")

    def animate_dock(self, opening):
        if sys.platform != "win32":
            if not opening:
                self.pen_bar.place_forget()
            return
        start, target = (0, 255) if opening else (255, 0)

        def frame(t):
            if opening:
                self.dock_rise = round(px(self.pen_bar, 6) * (1 - t))
                self.position_dock()
            make_transparent(self.pen_bar, passthrough=False, opacity=round(start + (target - start) * t))

        self.dock_animation.play(140 if opening else 100, frame, None if opening else self.pen_bar.place_forget)

    def space_pan(self, down):
        if self.pen_active:
            self.pan_space = down
            return "break"
        return None

    def undo_shortcut(self, event):
        if self.pen_active:
            self.undo_stroke()
            return "break"
        return None

    def escape_pen(self, event):
        if self.pen_active:
            self.set_pen(False)
            return "break"
        if self.record_deselect is not None and self.record_deselect():
            return "break"
        if self.translation_pane is not None or self.lookup_window is not None:
            if self.lookup_pane is not None:
                self.lookup_pane.focus_set()
            self.clear_translation()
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
        selected = widget.selected()
        ranges = selected
        index = widget.index(f"@{event.x},{event.y}")
        options = []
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
        allow_translation = bool(selected and self.attempt.aids_open)
        can_clear = self.translation_pane is widget
        if not (options or allow_translation or can_clear):
            return "break"
        menu = widget.marker_menu
        menu.delete(0, "end")
        if allow_translation:
            menu.add_command(label="翻译", command=lambda: self.request_translation(widget))
        if options and allow_translation:
            menu.add_separator()
        for label, action in options:
            menu.add_command(label=label, command=lambda action=action: self.change_markers(widget, ranges, action))
        if can_clear:
            if options or allow_translation:
                menu.add_separator()
            menu.add_command(label="收起译文", command=self.clear_translation)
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
        self.question_view.options.commit_click()
        self.current = index
        if self.article_switcher is not None:
            self.article_switcher.select(index)
        self.clear_translation()
        self.selection = None
        self.show_article()
        self.show_questions()
        self.load_strokes()

    def show_article(self):
        data = self.current_article()
        text = self.article
        text.reset()
        text.ink_block("heading")
        year, month, _ = data["id"].split("-", 2)
        text.write(f"{year} 年 {int(month)} 月 · 第 {data['set']} 套 · 第 {data['part']} 篇\n", "label")
        text.ink_block("title")
        text.segment("title", data["title"], data["title_zh"], "title")
        text.write("\n", "title")
        text.write("\n", "title-gap")
        self.sentence_ranges = []
        for paragraph in data["paragraphs"]:
            for index, sentence in enumerate(paragraph):
                if index:
                    text.write(" ")
                key = f"sentence:{len(self.sentence_ranges) + 1}"
                text.ink_block(key)
                segment = text.segment(key, sentence["en"], sentence["zh"])
                self.sentence_ranges.append((segment.start, segment.end))
            text.write("\n")
            text.write("\n", "paragraph-gap")
        self.restore_markers(text)
        text.configure(state="disabled")
        text.yview_moveto(0)
        if text.ink is not None:
            text.ink.layout(text.ink_starts)

    def show_questions(self, retain_scroll=False):
        data = self.current_article()
        text = self.question_view
        translations = ({pin: text.inline_result(pin) for pin in self.translation_pins}
                        if self.translation_pane is text else None)
        scroll = text.yview()[0] if retain_scroll else 0
        if self.lookup_pane is text:
            self.clear_translation(immediate=True)
        text.options.clear()
        for button in self.question_jumps.values():
            button.destroy()
        self.question_jumps.clear()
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
            stem_key = f"{number}:stem"
            text.ink_block(stem_key)
            jump = Button(self.question_jump, str(number), lambda mark=text.ink_starts[stem_key]: text.jump(mark),
                          kind="question", selected=bool(chosen), tooltip=f"跳转到第 {number} 题")
            jump.pack(side="left", padx=px(jump, 1))
            self.question_jumps[key] = jump
            text.write(f"{number}.  ", "stem")
            text.segment(f"{number}:stem", question["stem"], question["stem_zh"], "stem")
            text.write("\n\n")
            for letter in LETTERS:
                text.ink_block(f"{number}:{letter}")
                result = ""
                if self.attempt.ended is not None:
                    if letter == question["answer"]:
                        result = "correct"
                    elif letter == chosen:
                        result = "wrong"
                row = text.options.add(key, letter, chosen == letter, result)
                text.write("  ")
                text.segment(f"{number}:{letter}", question["options"][letter], question["options_zh"][letter])
                text.write("\n")
                text.options.complete(row)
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
        if translations is not None:
            self.restore_translation(translations)

    def write_explanation(self, text, question, chosen):
        correct = question["answer"]
        status = "答对" if chosen == correct else ("答错" if chosen else "未作答")
        tag = "correct" if chosen == correct else ("incorrect" if chosen else "unanswered")
        start = text.ink_starts[f"{question['no']}:explanation"]
        text.write(f"{status}  ·  你的答案 {chosen or '—'}  ·  参考答案 {correct}",
                   "explanation", "explanation-title", tag)
        text.write("\n", "explanation", "explanation-title")
        text.write(question["explanation"] + "\n", "explanation")
        button = self.button(text, "定位原文", lambda indices=question["evidence"]: self.highlight(indices), kind="ghost")
        if text.ink is not None:
            text.ink.bind_pointer(button)
        text.window_create("end", window=button)
        text.write("\n", "explanation")
        text.options.add_explanation(start, text.end())

    def highlight(self, indices):
        self.article.tag_remove("evidence", "1.0", "end")
        for index in indices:
            start, end = self.sentence_ranges[index - 1]
            self.article.tag_source("evidence", start, end)
        self.article.jump(self.sentence_ranges[indices[0] - 1][0])

    def record_answer(self, key, letter, when=None):
        if self.attempt.due(when):
            self.submit()
            return
        self.attempt.answer(*key, letter, now=when)
        if key in self.question_jumps:
            self.question_jumps[key].set_visual("selected", True)
        if key in self.attempt.revealed:
            self.show_questions(retain_scroll=True)
        self.update_clock()

    def reveal(self, key):
        if self.attempt.mode == "training" and self.attempt.ended is None:
            self.question_view.options.commit_click()
            self.attempt.revealed.add(key)
            self.show_questions(retain_scroll=True)

    def manual_submit(self):
        if self.submission_pending or (self.attempt.ended is None and messagebox.askyesno(
                "提交作答", "现在交卷并查看成绩？", parent=self.root)):
            self.submit()

    def submit(self):
        pending = self.question_view.options.take_click()
        if pending is not None:
            row, when = pending
            self.attempt.answer(*row.key, row.letter, now=when)
        newly_ended = self.attempt.submit()
        if not newly_ended and not self.submission_pending:
            return
        if self.pen_active:
            self.set_pen(False)
        self.hide_exam_notice()
        self.submission_pending = True
        error = None
        try:
            self.records.record_submission(self.attempt)
        except sqlite3.Error as exc:
            error = exc
            LOGGER.exception("成绩和错题保存失败")
        else:
            self.submission_pending = False
        self.refresh_controls()
        if newly_ended:
            self.show_questions(retain_scroll=True)
        self.update_clock()
        if error is not None:
            detail = "学习记录正在被其他程序占用。" if records_busy(error) else "无法写入学习记录。"
            messagebox.showerror("作答记录保存失败", f"{detail}本次作答仍在当前页面，可点击「重试保存」。",
                                 parent=self.root)

    def toggle_wrong(self):
        if self.pen_active:
            self.set_pen(False)
        self.filter_wrong = not self.filter_wrong
        self.wrong_button.configure(text="查看全部" if self.filter_wrong else "只看错题")
        self.show_questions()

    def refresh_controls(self):
        if self.attempt.aids_open and not self.quick_button.winfo_manager():
            self.quick_button.pack(side="right")
        if self.attempt.ended is not None:
            if self.submission_pending:
                self.submit_button.configure(text="重试保存")
            else:
                self.submit_button.pack_forget()
            if not self.wrong_button.winfo_manager():
                self.wrong_button.pack(side="right")

    def tick(self):
        if self.attempt:
            if self.attempt.mode == "exam" and self.attempt.ended is None:
                remaining = self.attempt.seconds()
                if remaining == 0:
                    self.submit()
                elif remaining <= EXAM_NOTICE_SECONDS and not self.notice_seen:
                    self.show_exam_notice()
            self.update_clock()
        self.clock_timer = self.root.after(160, self.tick)

    def update_clock(self):
        results = self.attempt.results()
        if self.attempt.ended is None:
            if self.clock_pill.winfo_manager():
                self.clock.configure(text=format_duration(self.attempt.elapsed()))
            answered = sum(bool(chosen) for _, _, chosen in results)
            self.score_label.configure(text=f"已答 {answered}/{len(results)}")
            return
        self.clock_pill.pack_forget()
        count = sum(q["answer"] == chosen for _, q, chosen in results)
        score = [f"已交卷 · 正确 {count}/{len(results)}"]
        if not self.attempt.timed_out:
            duration = self.attempt.duration
            score.append("未计时" if duration is None else f"总用时 {format_duration(duration)}")
        if self.attempt.revealed:
            score.append(f"作答时看过 {len(self.attempt.revealed)} 题解析")
        if self.submission_pending:
            score.append("记录待保存")
        self.score_label.configure(text=" · ".join(score))

    def clear_translation(self, *, immediate=False):
        self.token += 1
        if self.lookup_window is not None:
            window, self.lookup_window = self.lookup_window, None
            if immediate:
                window.destroy()
            else:
                hide_floating(window)
        self.lookup_pane = None
        if self.translation_job is not None:
            self.root.after_cancel(self.translation_job)
            self.translation_job = None
        if self.translation_pane is not None:
            self.translation_pane.clear_inline()
            self.translation_pane.unpin(self.translation_pins)
        self.translation_pane = None
        self.translation_pins.clear()
        self.translation_parts.clear()
        self.translation_waiting = None

    def restore_translation(self, results):
        pane = self.translation_pane
        segments = {part.key: part for part in pane.segments}
        if any(key not in segments for key, _ in self.translation_pins.values()):
            self.clear_translation()
            return
        replacements = {}
        for old_pin, (key, offset) in self.translation_pins.items():
            segment = segments[key]
            replacements[old_pin] = pane.pin(pane.source_index(segment.start, segment.end, offset, "indices"))
        self.translation_pins = {replacements[pin]: target for pin, target in self.translation_pins.items()}
        self.translation_parts = deque((replacements[pin], content, ready, saved)
                                       for pin, content, ready, saved in self.translation_parts)
        if self.translation_waiting is not None:
            self.translation_waiting = replacements[self.translation_waiting]
        for old_pin, result in results.items():
            if result:
                pane.insert_inline(replacements[old_pin], result)

    def lookup_enabled(self):
        return self.preferences.quick_lookup and self.attempt.aids_open and not self.pen_active

    def toggle_quick_lookup(self):
        preferences = replace(self.preferences, quick_lookup=not self.preferences.quick_lookup)
        try:
            self.records.save_preferences(preferences)
        except sqlite3.Error:
            LOGGER.exception("即时查词设置保存失败")
            messagebox.showerror("无法保存设置", "即时查词设置未能保存，请稍后重试。", parent=self.root)
            return
        self.preferences = preferences
        self.quick_button.set_visual("selected", preferences.quick_lookup)
        if not preferences.quick_lookup and self.lookup_window is not None:
            self.clear_translation()

    def quick_lookup_click(self, event):
        pane = event.widget
        if self.pen_active and pane.ink is not None:
            return pane.ink.press(event)
        if not self.lookup_enabled():
            return None
        found = pane.word_at(event.x, event.y)
        if found is None:
            return None
        segment, surface, first, _ = found
        if pane.options is not None:
            pane.options.take_click()
        self.clear_translation(immediate=True)
        pane.update_idletasks()
        self.lookup_pane = pane
        pane.focus_set()
        word, meaning = find_word(self.bank["dictionary"], surface)
        saved = None
        if self.attempt.mode == "training":
            article = self.current_article()
            origin = f"{paper_label(article)} · 第 {article['part']} 篇"
            saved = word, surface, segment.english, origin
        box = pane.bbox(first)
        x = event.x_root
        y = pane.winfo_rooty() + (box[1] + box[3] if box else event.y + px(pane, 11))
        window = self.lookup_window = LookupPopover(self.root, surface, word, self.toggle_word_focus)
        window.bind("<Escape>", self.escape_pen)
        self.show_lookup_result(meaning, self.save_word(saved, meaning), pending=not meaning)
        if not meaning:
            self.translations.submit(self.token, surface, saved)
        window.open_at(x, y, px(pane, 27))
        return "break"

    def show_lookup_result(self, result, saved, *, pending=False):
        window = self.lookup_window
        window.show_result(result, saved, pending)
        if result:
            try:
                window.show_star(self.records.word_focus(window.word))
            except sqlite3.Error:
                LOGGER.exception("读取重点词状态失败")

    def toggle_word_focus(self, word, focused):
        try:
            self.records.set_word_focus(word, focused)
        except sqlite3.Error:
            LOGGER.exception("重点词保存失败")
            messagebox.showerror("无法保存重点词", "请稍后再试。", parent=self.root)
            return False
        return True

    def request_translation(self, widget=None):
        if not self.attempt or not self.attempt.aids_open or self.pen_active:
            return
        widget = widget if widget is not None else self.selection
        if widget is None or not widget.selected():
            return
        self.clear_translation()
        parts = widget.selected()
        for segment, start, end in parts:
            content = widget.source_text(start, end).strip()
            if not any(char.isascii() and char.isalpha() for char in content):
                continue
            whole = widget.compare(start, "==", segment.start) and widget.compare(end, "==", segment.end)
            ready = segment.chinese if whole else ""
            saved = None
            if len(parts) == 1 and WORD.fullmatch(content):
                word, meaning = find_word(self.bank["dictionary"], content)
                ready = meaning or ready
                if self.attempt.mode == "training":
                    article = self.current_article()
                    origin = f"{paper_label(article)} · 第 {article['part']} 篇"
                    saved = (word, content, segment.english, origin)
            pin = widget.translation_pin(end, segment, whole)
            self.translation_pins[pin] = (segment.key, widget.source_length(segment.start, pin, "indices"))
            self.translation_parts.append((pin, content, ready, saved))
        if self.translation_parts:
            self.translation_pane = widget
            self.advance_translation()

    def advance_translation(self):
        self.translation_job = None
        pin, content, ready, saved = self.translation_parts.popleft()
        if ready:
            self.show_translation(pin, ready, self.save_word(saved, ready))
            return
        self.translation_pane.insert_inline(pin, "正在离线翻译…")
        self.translation_waiting = pin
        self.translations.submit(self.token, content, saved)

    def save_word(self, saved, meaning):
        if saved is None or not meaning:
            return True
        word, surface, context, origin = saved
        try:
            self.records.remember(word, surface, meaning, context, origin)
        except sqlite3.Error:
            LOGGER.exception("单词本保存失败")
            return False
        return True

    def show_translation(self, pin, result, saved):
        message = result or "离线翻译失败，请重试。"
        if not saved:
            message += "（单词本保存失败）"
        self.translation_pane.insert_inline(pin, message)
        if self.translation_parts:
            self.translation_job = self.root.after(65, self.advance_translation)

    def receive_translations(self):
        while not self.translations.results.empty():
            token, result, saved = self.translations.results.get_nowait()
            stored = self.save_word(saved, result)
            if token == self.token:
                if self.lookup_window is not None:
                    self.show_lookup_result(result, stored)
                    self.lookup_window.reposition()
                elif self.translation_waiting is not None:
                    pin, self.translation_waiting = self.translation_waiting, None
                    self.show_translation(pin, result, stored)
        self.translation_timer = self.root.after(100, self.receive_translations)

    def show_records(self, view, title, label, unit, rows, empty_title, empty_hint, no_records, **details):
        self.clear()
        self.select_nav(view)
        surface = self.centered(950)
        heading = tk.Frame(surface, bg=BG)
        heading.pack(fill="x", pady=(0, px(surface, 15)))
        self.label(heading, title, size=18, bold=True).pack(side="left")
        self.label(heading, f"{len(rows)} {unit}", size=10, fg=MUTED).pack(side="right")
        records_view = RecordsView(
            surface, rows=rows, label=label, empty_title=empty_title if rows else f"暂无{unit[1:]}",
            empty_hint=empty_hint if rows else no_records, selected=self.record_selection.get(view),
            select=lambda key: self.record_selection.__setitem__(view, key), **details,
        )
        records_view.pack(fill="both", expand=True)
        self.record_deselect = records_view.deselect

    def show_vocabulary(self):
        rows = {
            key: (surface, meaning or "待补充", origin,
                  [(surface + "\n", "title"), ((meaning or "暂未收录独立释义") + "\n", "definition"),
                   ("原文语境\n", "heading"), (context, "english")])
            for key, surface, meaning, context, origin in self.records.vocabulary()
        }
        self.show_records("vocabulary", "单词本", "单词", "个单词", rows, "选择一个单词",
                          "查看释义和这个词出现的原文。", "训练中查过释义的单词会自动收录。",
                          focused=self.records.focused_words(), set_focus=self.toggle_word_focus,
                          quiz=self.vocabulary_quiz, set_quiz=lambda value: setattr(self, "vocabulary_quiz", value))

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

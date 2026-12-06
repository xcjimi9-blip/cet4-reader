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

from core import (EXAM_NOTICE_SECONDS, EXAM_SECONDS, FONT_FAMILIES, FONT_RANGES, HOME, LETTERS, TIMERS,
                  VERSION, WORD,
                  Attempt, Preferences, Records, Stroke, find_word, format_duration, load_bank)
from ink import TRANSPARENT_COLOR, InkOverlay, make_transparent, pen_display_color
from offline import TranslationWorker
from option_rows import OptionRows
from records_view import RecordsView
from study_text import StudyText
import ui
from ui import (Animation, Button, Card, ContextMenu, Scrollbar, SegmentedControl, Slider, SplitPane,
                Switch, Tooltip, apply_app_icon, apply_window_theme, ask_confirm, blend, draw_icon,
                ensure_app_icon, hide_floating, px, raster_icon, rounded, rubberband, show_alert,
                show_floating, tk_points)


ROOT = Path(__file__).resolve().parent
ICON_PATH = ROOT / "assets" / "app.ico"
LOGGER = logging.getLogger(__name__)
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
        keyed = sys.platform == "win32"
        outer = TRANSPARENT_COLOR if keyed else ui.BG
        super().__init__(root, bg=outer)
        self.withdraw()
        self.overrideredirect(True)
        self.transient(root)
        self.attributes("-topmost", root.attributes("-topmost"))
        if keyed:
            self.attributes("-transparentcolor", outer)
        self.word, self.set_focus = word, set_focus
        self.focused_word = False
        card = Card(self, outer=outer, fill=ui.WHITE, radius=12, padding=11, inset_x=13,
                    elevation="floating", keyed=keyed, matte=ui.WHITE)
        card.pack(fill="both", expand=True)
        panel = card.body
        top = tk.Frame(panel, bg=ui.WHITE)
        top.pack(fill="x")
        tk.Label(top, text=surface, font=(ui.ENGLISH, 15, "bold"), bg=ui.WHITE, fg=ui.INK).pack(side="left")
        self.star = Button(top, "☆", self.toggle_star, kind="ghost", tooltip="标记或取消重点", bg=ui.WHITE)
        self.part = tk.Label(panel, font=(ui.CHINESE, 9), bg=ui.SLOT, fg=ui.MUTED, padx=px(self, 6))
        self.meaning = tk.Label(panel, font=(ui.CHINESE, 11), bg=ui.WHITE, fg=ui.INK, justify="left", anchor="w",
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
        self.root.title("CET-4 仔细阅读")
        apply_app_icon(root, ICON_PATH if ICON_PATH.exists() else None)
        scale = float(root.tk.call("tk", "scaling")) * 72 / 96
        width = min(round(1160 * scale), round(root.winfo_screenwidth() * 0.94))
        height = min(round(750 * scale), round(root.winfo_screenheight() * 0.87))
        self.root.minsize(min(width, round(880 * scale)), min(height, round(580 * scale)))
        self.root.geometry(f"{width}x{height}")
        self.study_width = width
        self.root.configure(bg=ui.BG)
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
        self.context_menu = None
        self.blank_press = None
        self.reading_background = set()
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
        self.header = tk.Frame(root, bg=ui.BAR)
        self.header.pack(fill="x")
        self.library_header = tk.Frame(self.header, bg=ui.BAR, padx=px(root, 22), pady=px(root, 9))
        self.library_header.pack(fill="x")
        self.library_header.grid_columnconfigure((0, 2), weight=1, uniform="header")
        brand = tk.Frame(self.library_header, bg=ui.BAR)
        brand.grid(row=0, column=0, sticky="w")
        icon = tk.Canvas(brand, width=px(brand, 28), height=px(brand, 28), bg=ui.BAR,
                         highlightthickness=0, bd=0)
        icon.pack(side="left", padx=(0, px(brand, 8)))
        rounded(icon, 0, 0, px(icon, 28), px(icon, 28), px(icon, 8), fill=ui.WASH, outline="")
        draw_icon(icon, "book", px(icon, 5), px(icon, 5), px(icon, 18), ui.ACCENT_TEXT)
        self.label(brand, "CET-4 Reader", size=12, bg=ui.BAR, bold=True).pack(side="left")
        self.navigation = SegmentedControl(self.library_header,
                                           {"home": "题库", "mistakes": "错题本", "vocabulary": "单词本"},
                                           self.navigate, bg=ui.BAR)
        self.navigation.grid(row=0, column=1)
        self.settings_button = self.button(self.library_header, "设置", lambda: self.navigate("settings"),
                                           kind="ghost", bg=ui.BAR)
        self.settings_button.grid(row=0, column=2, sticky="e")
        tk.Frame(root, bg=ui.LINE, height=1).pack(fill="x")
        self.host = tk.Frame(root, bg=ui.BG)
        self.host.pack(fill="both", expand=True)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", self.escape_pen, add="+")
        self.root.bind("<Control-z>", self.undo_shortcut, add="+")
        self.root.bind("<ButtonPress-1>", self.begin_blank_click, add="+")
        self.root.bind("<B1-Motion>", self.cancel_blank_drag, add="+")
        self.root.bind("<ButtonRelease-1>", self.end_blank_click, add="+")
        self.show_home()
        apply_window_theme(root)
        self.clock_timer = self.root.after(160, self.tick)
        self.translation_timer = self.root.after(100, self.receive_translations)

    def button(self, parent, title, action, *, primary=False, kind="secondary", bg=None):
        return Button(parent, title, action, kind="primary" if primary else kind, bg=bg)

    def label(self, parent, text, *, size=11, bg=None, fg=None, bold=False, **kwargs):
        return tk.Label(parent, text=text, fg=ui.INK if fg is None else fg,
                        bg=ui.BG if bg is None else bg,
                        font=(ui.CHINESE, size, "bold" if bold else "normal"), **kwargs)

    def select_nav(self, view):
        self.library_header.pack(fill="x")
        self.navigation.select(view)
        self.settings_button.set_visual("selected", view == "settings")

    def centered(self, maximum):
        container = tk.Frame(self.host, bg=ui.BG)
        container.pack(fill="both", expand=True)
        body = tk.Frame(container, bg=ui.BG, pady=px(container, 24))
        body.place(relx=0.5, y=0, anchor="n", relheight=1)
        last_width = [None]

        def fit_width(event):
            target = max(1, min(px(body, maximum), event.width - px(body, 48)))
            if target != last_width[0]:
                last_width[0] = target
                body.place_configure(width=target)

        container.bind("<Configure>", fit_width)
        return body

    def clear(self):
        self.close_context_menu()
        self.clear_translation(immediate=True)
        self.hide_exam_notice()
        self.notice = None
        if self.study_header is not None:
            self.study_header.destroy()
            self.study_header = None
        self.selection = None
        self.blank_press = None
        self.reading_background.clear()
        self.pen_active = False
        self.record_deselect = None
        for child in self.host.winfo_children():
            child.destroy()

    def confirm_leave(self, action):
        if self.submission_pending:
            return ask_confirm(
                self.root,
                "成绩和错题记录待保存",
                f"可返回阅卷页重试保存。确定{action}并放弃本次记录吗？",
                confirm_text=f"{action}并放弃",
                cancel_text="返回",
                destructive=True,
            )
        if self.attempt and self.attempt.ended is None:
            return ask_confirm(
                self.root,
                "结束当前作答",
                f"{action}会结束这次作答，未交卷的进度不会计入成绩。",
                confirm_text=f"结束并{action}",
                cancel_text="继续作答",
                destructive=True,
            )
        return True

    def navigate(self, view):
        if not self.confirm_leave("离开"):
            if self.attempt is None:
                self.navigation.select(view)
            return
        if self.pen_active:
            self.set_pen(False)
        try:
            {"home": self.show_home, "mistakes": self.show_mistakes,
             "vocabulary": self.show_vocabulary, "settings": self.show_settings}[view]()
        except sqlite3.Error as error:
            LOGGER.exception("读取学习记录失败")
            detail = "学习记录正在被其他程序占用。" if records_busy(error) else "无法读取学习记录。"
            show_alert(self.root, "读取学习记录失败", f"{detail}可稍后重试。")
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
                   fg=ui.MUTED).pack(anchor="w", pady=(px(surface, 5), px(surface, 18)))

        canvas = tk.Canvas(surface, bg=ui.BG, bd=0, highlightthickness=0)
        scroll = Scrollbar(surface, canvas.yview, bg=ui.BG)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        papers_view = tk.Frame(canvas, bg=ui.BG)
        item = canvas.create_window(0, 0, window=papers_view, anchor="nw")
        home_width = [None]
        home_size = [None]

        def fit_home_width(event):
            if event.width != home_width[0]:
                home_width[0] = event.width
                canvas.itemconfigure(item, width=event.width)

        def fit_home_scroll(event):
            size = (event.width, event.height)
            if size != home_size[0]:
                home_size[0] = size
                canvas.configure(scrollregion=canvas.bbox(item))

        canvas.bind("<Configure>", fit_home_width)
        papers_view.bind("<Configure>", fit_home_scroll)

        def keep_focused_button_visible(event):
            top = event.widget.winfo_rooty() - papers_view.winfo_rooty()
            bottom = top + event.widget.winfo_height()
            visible_top = canvas.canvasy(0)
            height = canvas.winfo_height()
            total = max(1, papers_view.winfo_height())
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
        # Highlight at most one primary exam button on screen; others use soft tinted pills.
        featured_session = next((s for s in papers if ("exam", s) not in best), next(iter(papers), None))
        for session, articles in papers.items():
            card = Card(papers_view, padding=16)
            card.pack(fill="x", pady=(0, px(surface, 13)))
            heading = tk.Frame(card.body, bg=ui.WHITE)
            heading.pack(fill="x", pady=(0, px(heading, 6)))
            self.label(heading, paper_label(articles[0]), bg=ui.WHITE, size=15, bold=True).pack(side="left")
            is_featured = session == featured_session
            self.button(heading, "开始考试 · 10 题",
                        lambda items=articles: self.start("exam", items),
                        primary=is_featured, kind="primary" if is_featured else "tinted",
                        bg=ui.WHITE).pack(side="right")
            exam_result = best.get(("exam", session))
            if exam_result is not None:
                self.label(card.body, best_label(exam_result), bg=ui.WHITE, fg=ui.ACCENT_TEXT, size=10).pack(
                    anchor="w", pady=(0, px(card, 4)))
            for article in articles:
                tk.Frame(card.body, bg=ui.LINE, height=1).pack(fill="x", pady=px(card, 5))
                row = tk.Frame(card.body, bg=ui.WHITE)
                row.pack(fill="x")
                self.label(row, f"第 {article['part']} 篇", fg=ui.MUTED, bg=ui.WHITE).pack(
                    side="left", padx=(0, px(row, 13)))
                self.button(row, "单篇训练", lambda item=article: self.start("training", [item]),
                            bg=ui.WHITE).pack(side="right")
                details = tk.Frame(row, bg=ui.WHITE)
                details.pack(side="left", fill="x", expand=True, padx=(0, px(row, 12)))
                title = tk.Label(details, text=article["title"], anchor="w", justify="left", wraplength=px(row, 500),
                                 bg=ui.WHITE, fg=ui.INK, font=(ui.ENGLISH, 12))
                title.pack(fill="x")
                title._wrap_w = None

                def fit_title(event, label=title):
                    if event.width > 1 and event.width != label._wrap_w:
                        label._wrap_w = event.width
                        label.configure(wraplength=event.width)

                details.bind("<Configure>", fit_title)
                training_result = best.get(("training", article["id"]))
                if training_result is not None:
                    self.label(details, best_label(training_result), bg=ui.WHITE, fg=ui.ACCENT_TEXT, size=10).pack(
                        anchor="w")
        bind_scrolling(canvas)

    def show_settings(self):
        self.clear()
        self.select_nav("settings")
        surface = self.centered(680)
        head_row = tk.Frame(surface, bg=ui.BG)
        head_row.pack(fill="x", pady=(0, px(surface, 16)))
        self.label(head_row, "设置", size=18, bold=True).pack(side="left")
        status = self.label(head_row, "", fg=ui.MUTED, size=10)
        status.pack(side="right")

        card = Card(surface, padding=20)
        card.pack(fill="x")
        timer = tk.StringVar(surface, self.preferences.timer)
        family = tk.StringVar(surface, self.preferences.family)
        sizes, previews = [], []
        ready = False

        def persist():
            if not ready:
                return
            preferences = replace(self.preferences, timer=timer.get(), family=family.get(),
                                  font_sizes=tuple(slider.get() for slider in sizes))
            try:
                self.records.save_preferences(preferences)
            except sqlite3.Error:
                LOGGER.exception("设置保存失败")
                status.configure(text="设置未能保存，请重试。", fg=ui.BAD)
                return
            self.preferences = preferences
            status.configure(text="已自动保存", fg=ui.MUTED)

        self.label(card.body, "训练计时", bg=ui.WHITE, size=13, bold=True).pack(anchor="w")
        timer_row = tk.Frame(card.body, bg=ui.WHITE)
        timer_row.pack(fill="x", pady=(px(card, 6), px(card, 16)))
        self.timer_control = SegmentedControl(
            timer_row, TIMERS, lambda key: (timer.set(key), persist()), bg=ui.WHITE
        )
        self.timer_control.select(timer.get())
        self.timer_control.pack(anchor="w")

        self.label(card.body, "英文字体", bg=ui.WHITE, size=13, bold=True).pack(anchor="w")
        family_row = tk.Frame(card.body, bg=ui.WHITE)
        family_row.pack(fill="x", pady=(px(card, 6), px(card, 16)))
        self.family_control = SegmentedControl(
            family_row,
            {name: name for name in FONT_FAMILIES},
            lambda key: (family.set(key), preview(), persist()),
            item_fonts={name: (name, 10) for name in FONT_FAMILIES},
            bg=ui.WHITE,
        )
        self.family_control.select(family.get())
        self.family_control.pack(anchor="w")

        self.label(card.body, "字号", bg=ui.WHITE, size=13, bold=True).pack(anchor="w")
        fonts = tk.Frame(card.body, bg=ui.WHITE)
        fonts.pack(fill="x", pady=(px(card, 6), px(card, 4)))
        fonts.columnconfigure(0, weight=1)
        fonts.columnconfigure(1, weight=1)
        samples = ("The benefits of reading", "Which option is correct?", "这是一段行内译文。")

        def preview(*args):
            for index, (slider, label, example) in enumerate(previews):
                points = slider.get()
                label.configure(text=f"{points:g} pt")
                example.configure(font=(ui.CHINESE if index == 2 else family.get(),
                                        tk_points(example, points, pixels=index == 0)))

        for index, ((_, title, low, high), points, sample) in enumerate(
                zip(FONT_RANGES, self.preferences.reading_sizes, samples)):
            control = tk.Frame(fonts, bg=ui.WHITE)
            control.grid(row=index, column=0, sticky="ew", padx=(0, px(fonts, 20)), pady=(0, px(fonts, 8)))
            title_row = tk.Frame(control, bg=ui.WHITE)
            title_row.pack(fill="x")
            self.label(title_row, title, size=10, bg=ui.WHITE).pack(side="left")
            value_label = self.label(title_row, "", size=10, bg=ui.WHITE, fg=ui.MUTED)
            value_label.pack(side="right")
            slider = Slider(
                control, low, high, points,
                command=lambda _val: (preview(), persist()),
                step=0.5, bg=ui.WHITE,
            )
            slider.pack(fill="x", pady=(px(fonts, 2), 0))
            example = self.label(fonts, sample, bg=ui.WASH if index == 2 else ui.WHITE,
                                 fg=ui.INLINE_GREEN if index == 2 else ui.INK, justify="left", anchor="w")
            example.grid(row=index, column=1, sticky="ew", pady=(0, px(fonts, 8)))
            example._wrap_w = None

            def fit_example(event):
                w = max(1, event.width)
                if w != event.widget._wrap_w:
                    event.widget._wrap_w = w
                    event.widget.configure(wraplength=w)

            example.bind("<Configure>", fit_example)
            sizes.append(slider)
            previews.append((slider, value_label, example))

        preview()
        ready = True

        footer = tk.Frame(surface, bg=ui.BG)
        footer.pack(fill="x", pady=(px(surface, 12), 0))
        self.label(footer, f"CET-4 仔细阅读 · 版本 {VERSION}", size=9, fg=ui.WEAK).pack(side="right")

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
        self.study_header = toolbar = tk.Frame(self.header, bg=ui.BAR, padx=px(self.header, 20), pady=px(self.header, 8))
        toolbar.pack(fill="x")
        toolbar.grid_columnconfigure(0, weight=1)
        toolbar.grid_columnconfigure(2, weight=1)
        left = tk.Frame(toolbar, bg=ui.BAR)
        left.grid(row=0, column=0, sticky="w")
        self.button(left, "‹ 题库", lambda: self.navigate("home"), kind="ghost", bg=ui.BAR).pack(side="left")
        self.label(left, paper_label(self.current_article()), bg=ui.BAR, bold=True).pack(
            side="left", padx=(px(left, 6), 0))
        self.label(left, "·", bg=ui.BAR, fg=ui.WEAK).pack(side="left", padx=px(left, 6))
        self.score_label = self.label(left, "", bg=ui.BAR, fg=ui.MUTED, size=10)
        self.score_label.pack(side="left")

        choices = {index: f"第 {article['part']} 篇" for index, article in enumerate(self.attempt.articles)}
        self.article_switcher = None
        if len(choices) > 1:
            self.article_switcher = SegmentedControl(toolbar, choices, self.switch_article, bg=ui.BAR)
            self.article_switcher.grid(row=0, column=1, padx=px(toolbar, 8))
            self.article_switcher.select(self.current)
        else:
            self.label(toolbar, choices[0], bg=ui.BAR, fg=ui.MUTED).grid(row=0, column=1, padx=px(toolbar, 8))

        actions = tk.Frame(toolbar, bg=ui.BAR)
        actions.grid(row=0, column=2, sticky="e")
        self.submit_button = self.button(actions, "交卷", self.manual_submit, primary=True, bg=ui.BAR)
        self.submit_button.pack(side="right")
        self.wrong_button = self.button(actions, "只看错题", self.toggle_wrong, bg=ui.BAR)
        self.pen_button = self.button(actions, "批注", lambda: self.set_pen(not self.pen_active), bg=ui.BAR)
        if sys.platform == "win32":
            self.pen_button.pack(side="right", padx=(0, px(toolbar, 6)))
        self.clock_pill = Card(actions, outer=ui.BAR, fill=ui.SLOT, radius=12, padding=4, inset_x=8, shadow=False)
        if self.attempt.mode == "training" and self.attempt.timer == "live":
            self.clock_pill.pack(side="right", padx=(0, px(toolbar, 6)))
        self.clock = tk.Label(self.clock_pill.body, bg=ui.SLOT, fg=ui.INK, font=(ui.NUMBER_FONT, 12, "bold"), width=6)
        self.clock.pack()
        if self.attempt.mode == "exam":
            self.make_exam_notice(actions)

        self.reading_background.update((self.host, self.header, toolbar, left, actions))
        self.pane_frame = self.make_reading_viewport()
        self.pane_tabs = tk.Frame(self.pane_frame, bg=ui.BG)
        self.pane_switcher = SegmentedControl(
            self.pane_tabs, {"article": "原文", "questions": "题目"}, self.show_reading_pane, bg=ui.BG
        )
        self.pane_switcher.select("article")
        self.pane_switcher.pack(anchor="center")
        self.panes = SplitPane(self.pane_frame)
        self.panes.pack(fill="both", expand=True)
        self.reading_background.update((self.panes, self.pane_tabs, self.panes.divider))
        article_points, question_points, _ = self.preferences.reading_sizes
        self.article = self.make_pane(self.panes, "原文", article_points, "article")
        self.question_view = self.make_pane(self.panes, "题目与选项", question_points, "questions")
        self.reading_panes = {"article": self.article, "questions": self.question_view}
        self.narrow = False
        self.visible_pane = "article"
        self.pane_positions = {}
        self.split_fraction = 0.52
        self.question_target = self.current_question = None
        self.evidence_return = None
        self.question_view.manual_scroll = self.release_question_target
        self.make_ink_dock()

        self.refresh_controls()
        self.show_article()
        self.show_questions()
        self.set_pane_layout()
        self.load_strokes()

    def make_reading_viewport(self):
        viewport = tk.Frame(self.host, bg=ui.BG)
        viewport.pack(fill="both", expand=True)
        frame = tk.Frame(viewport, bg=ui.BG, padx=px(viewport, 17), pady=px(viewport, 9))
        frame.place(x=0, y=0)
        self.reading_background.update((viewport, frame))
        applied = pending = queued = None

        def cancel(event=None):
            nonlocal pending, queued
            if pending is not None:
                viewport.after_cancel(pending)
                pending = None
            queued = None

        def apply_size(size):
            nonlocal applied
            if size != applied:
                applied = size
                frame.place_configure(width=size[0], height=size[1])

        def flush():
            nonlocal pending, queued
            pending = None
            if queued is not None:
                target, queued = queued, None
                apply_size(target)

        def resize(event):
            nonlocal pending, queued
            size = event.width, event.height
            if size == applied:
                queued = None
                return
            if applied is None:
                apply_size(size)
            elif pending is None:
                # 首帧立即跟随，随后按 20ms 节流合并，既跟手又避免压垮 Tk 重排
                apply_size(size)
                pending = viewport.after(20, flush)
            else:
                queued = size

        viewport.bind("<Configure>", resize)
        viewport.bind("<Destroy>", cancel)
        return frame

    def pane_width(self, side):
        fraction = self.split_fraction if side == "article" else 1 - self.split_fraction
        width = self.panes.winfo_width()
        return round((width if width > 1 else self.study_width) * fraction)

    def remember_panes(self, sides):
        for side in sides:
            text = self.reading_panes[side]
            if text.winfo_viewable():
                self.pane_positions[side] = text.scroll_position()
                text.scroll_animation.cancel()

    def mount_reading_panes(self, sides):
        for card in self.panes.panes():
            self.panes.forget(card)
        for side in sides:
            self.panes.add(self.reading_panes[side].card, minsize=px(self.panes, 310),
                           width=self.pane_width(side), stretch="always")
        self.panes.update_idletasks()
        if len(sides) == 2 and self.panes.winfo_width() > self.panes.gutter + 2:
            self.panes.sash_place(0, round((self.panes.winfo_width() - self.panes.gutter) * self.split_fraction), 0)
        self.panes.position()
        self.panes.schedule_position()
        for side in sides:
            if side in self.pane_positions:
                self.reading_panes[side].restore_position(self.pane_positions[side])

    def set_pane_layout(self, event=None):
        width = self.study_width if event is None else event.width
        if event is not None and width == getattr(self, "_last_pane_width", None):
            return
        self._last_pane_width = width
        article, question, _ = self.preferences.reading_sizes
        narrow = width < px(self.pane_frame, max(920, 660 + 18 * max(article, question)))
        if self.narrow == narrow:
            return
        if narrow and self.panes.winfo_width() > 1 and len(self.panes.panes()) == 2:
            x, _ = self.panes.sash_coord(0)
            self.split_fraction = x / max(1, self.panes.winfo_width() - self.panes.gutter)
        self.remember_panes((self.visible_pane,) if self.narrow else tuple(self.reading_panes))
        self.narrow = narrow
        if narrow:
            self.pane_tabs.pack(before=self.panes, fill="x", pady=(0, px(self.pane_tabs, 6)))
            self.mount_reading_panes((self.visible_pane,))
        else:
            self.pane_tabs.pack_forget()
            self.mount_reading_panes(tuple(self.reading_panes))
        self.position_dock()

    def show_reading_pane(self, side):
        if side != self.visible_pane:
            if self.narrow:
                self.close_context_menu()
                if self.lookup_window is not None:
                    self.clear_translation(immediate=True)
                self.remember_panes((self.visible_pane,))
                self.visible_pane = side
                self.mount_reading_panes((side,))
            self.visible_pane = side
        self.pane_switcher.select(side)

    def make_exam_notice(self, parent):
        self.notice = tk.Canvas(parent, bg=ui.BAR, width=px(parent, 148), height=px(parent, 28),
                                bd=0, highlightthickness=0, takefocus=False)
        w, h = int(self.notice.cget("width")), int(self.notice.cget("height"))
        self.notice_fill = rounded(self.notice, 0, 0, w - 1, h - 1, px(parent, 8), fill=ui.BAD_WASH, outline="")
        draw_icon(self.notice, "warning", px(parent, 9), (h - px(parent, 15)) / 2, px(parent, 15), ui.BAD)
        self.notice.create_text(px(parent, 29), h / 2, anchor="w", text="考试剩余 5 分钟",
                                font=(ui.CHINESE, 10), fill=ui.BAD)
        self.notice_animation = Animation(self.notice)

    def show_exam_notice(self):
        self.notice_seen = True
        self.notice.pack(side="right", padx=(0, px(self.study_header, 8)))
        self.notice_animation.play(300, lambda t: self.notice.itemconfigure(
            self.notice_fill, fill=blend(ui.BAR, ui.BAD_WASH, t)))
        self.notice_job = self.root.after(3000, self.hide_exam_notice)

    def hide_exam_notice(self):
        if self.notice_job is not None:
            self.root.after_cancel(self.notice_job)
            self.notice_job = None
        if self.notice is not None:
            self.notice_animation.cancel()
            self.notice.pack_forget()

    def make_ink_dock(self):
        outer = TRANSPARENT_COLOR if sys.platform == "win32" else ui.BG
        self.pen_bar = Card(self.pane_frame, outer=outer, fill=ui.WHITE, radius=18, padding=5, inset_x=10,
                            elevation="floating", keyed=sys.platform == "win32", matte=ui.WHITE)
        self.dock_animation = Animation(self.pen_bar)
        self.dock_snap_animation = Animation(self.pen_bar)
        self.dock_rise = px(self.pen_bar, 12)
        self.dock_opacity = 0
        if sys.platform == "win32":
            make_transparent(self.pen_bar, passthrough=False)
        self.dock_offset = self.dock_grab = None
        self._dock_place_key = None
        self.ink_buttons = []
        body = self.pen_bar.body
        grip = tk.Canvas(body, width=px(body, 26), height=px(body, 31), bg=ui.WHITE,
                         bd=0, highlightthickness=0, cursor="fleur")
        grip.pack(side="left", padx=(px(body, 3), 0))
        grip.bind("<Configure>", lambda event: raster_icon(grip, "grip", px(grip, 17), ui.MUTED))
        Tooltip(grip, "拖动工具条")
        grip.bind("<ButtonPress-1>", self.grab_dock, add="+")
        grip.bind("<B1-Motion>", self.drag_dock)
        grip.bind("<ButtonRelease-1>", self.release_dock)
        self.ink_choice(body, self.ink_tool, "pen", "画笔", icon="pen")
        self.ink_choice(body, self.ink_tool, "eraser", "橡皮", icon="eraser")
        self.mode_divider = self.dock_divider(body)
        self.pen_options = tk.Frame(body, bg=ui.WHITE)
        for color, title in (("red", "红笔"), ("black", "黑笔")):
            self.ink_choice(self.pen_options, self.pen_color, color, title,
                            dot=pen_display_color(color), dot_size=12)
        self.dock_divider(self.pen_options)
        for key, title, size in (("small", "细", 5), ("medium", "中", 8), ("large", "粗", 13)):
            self.ink_choice(self.pen_options, self.pen_width, key, title, dot_size=size)
        self.eraser_options = tk.Frame(body, bg=ui.WHITE)
        self.ink_choice(self.eraser_options, self.eraser_mode, "partial", "局部擦除", icon="partial-erase")
        self.ink_choice(self.eraser_options, self.eraser_mode, "whole", "整笔擦除", icon="whole-erase")
        self.dock_divider(self.eraser_options)
        for key, title, size in (("small", "小橡皮 · 18 px", 6), ("medium", "中橡皮 · 42 px", 10),
                                 ("large", "大橡皮 · 96 px", 16)):
            self.ink_choice(self.eraser_options, self.eraser_size, key, title, dot_size=size)
        self.dock_divider(body)
        self.undo_button = Button(body, command=self.undo_stroke, kind="ghost",
                                  icon="undo", tooltip="撤销 (Ctrl+Z)", bg=ui.WHITE)
        self.undo_button.pack(side="left", padx=(0, px(body, 3)))
        self.pen_bar.update_idletasks()
        self.pane_frame.bind("<Configure>", self.set_pane_layout, add="+")
        self.pane_frame.bind("<Configure>", lambda event: self.position_dock(), add="+")

    def dock_divider(self, parent):
        divider = tk.Frame(parent, bg=ui.LINE, width=1, height=px(parent, 18))
        divider.pack(side="left", padx=px(parent, 3))
        return divider

    def ink_choice(self, parent, variable, value, name, **visual):
        def choose():
            variable.set(value)
            self.update_ink_tools()
        button = Button(parent, "" if visual else name, choose, kind="ghost",
                        tooltip=name if visual else None, bg=ui.WHITE, **visual)
        button.pack(side="left", padx=px(parent, 1))
        self.ink_buttons.append((button, variable, value))

    def dock_bounds(self):
        width, height = self.pane_frame.winfo_width(), self.pane_frame.winfo_height()
        req_w = self.pen_bar.winfo_reqwidth()
        req_h = self.pen_bar.winfo_reqheight()
        half = req_w / 2
        min_x = half
        max_x = max(half, width - half)
        min_y = 0.0
        max_y = max(0.0, float(height - req_h))
        return width, height, min_x, max_x, min_y, max_y

    def grab_dock(self, event):
        self.dock_snap_animation.cancel()
        self.dock_grab = (event.x_root - self.pen_bar.winfo_rootx() - self.pen_bar.winfo_width() / 2,
                          event.y_root - self.pen_bar.winfo_rooty())

    def drag_dock(self, event):
        if self.dock_grab is not None:
            raw_x = event.x_root - self.pane_frame.winfo_rootx() - self.dock_grab[0]
            raw_y = event.y_root - self.pane_frame.winfo_rooty() - self.dock_grab[1]
            width, height, min_x, max_x, min_y, max_y = self.dock_bounds()
            if raw_x < min_x:
                x = min_x + rubberband(raw_x - min_x, max(60, width * 0.25))
            elif raw_x > max_x:
                x = max_x + rubberband(raw_x - max_x, max(60, width * 0.25))
            else:
                x = raw_x
            if raw_y < min_y:
                y = min_y + rubberband(raw_y - min_y, max(60, height * 0.25))
            elif raw_y > max_y:
                y = max_y + rubberband(raw_y - max_y, max(60, height * 0.25))
            else:
                y = raw_y
            self.dock_offset = (x, y)
            self.position_dock(clamp=False)

    def release_dock(self, event=None):
        self.dock_grab = None
        if self.dock_offset is None:
            return
        _, _, min_x, max_x, min_y, max_y = self.dock_bounds()
        sx, sy = self.dock_offset
        tx = max(min_x, min(max_x, sx))
        ty = max(min_y, min(max_y, sy))
        if abs(tx - sx) > 0.5 or abs(ty - sy) > 0.5:
            def step(pos, _):
                self.dock_offset = (sx + (tx - sx) * pos, sy + (ty - sy) * pos)
                self.position_dock(clamp=False)

            self.dock_snap_animation.play_spring(
                0.0, 1.0, step, damping=0.86, response=0.26,
                done=lambda: (setattr(self, "dock_offset", (tx, ty)), self.position_dock()),
            )
        else:
            self.dock_offset = (tx, ty)
            self.position_dock()

    def position_dock(self, *, clamp=True):
        if not self.pen_active and not self.pen_bar.winfo_manager():
            return
        width, height, min_x, max_x, min_y, max_y = self.dock_bounds()
        req_h = self.pen_bar.winfo_reqheight()
        default_y = max(px(self.pane_frame, 8), height - req_h - px(self.pane_frame, 14))
        x, y = self.dock_offset or (width / 2, default_y)
        if clamp:
            x = max(min_x, min(max_x, x))
            y = max(min_y, min(max_y, y))
        px_x, px_y = round(x), round(y + self.dock_rise)
        key = (px_x, px_y, bool(self.pen_bar.winfo_manager()))
        if key == self._dock_place_key:
            return
        self._dock_place_key = key
        self.pen_bar.place(x=px_x, y=px_y, anchor="n", bordermode="outside")
        self.pen_bar.lift()

    def make_pane(self, parent, title, size, pane_key):
        pane = Card(parent, padding=7, shadow=False)
        top = tk.Frame(pane.body, bg=ui.WHITE, height=px(pane, 36))
        top.pack(fill="x", padx=px(pane, 20), pady=(px(pane, 7), px(pane, 3)))
        top.pack_propagate(False)
        # Clean Apple typography hierarchy without decorative green vertical bar.
        self.label(top, title, bg=ui.WHITE, fg=ui.MUTED, bold=True, size=10).pack(side="left")
        if pane_key == "article":
            self.quick_button = Switch(top, "即时查词", self.toggle_quick_lookup,
                                       selected=self.preferences.quick_lookup,
                                       tooltip="双击单词查看释义", bg=ui.WHITE)
            self.evidence_bar = tk.Frame(pane.body, bg=ui.WASH, padx=px(pane, 12), pady=px(pane, 2))
            self.evidence_label = self.label(self.evidence_bar, "", size=10, bg=ui.WASH, fg=ui.INLINE_GREEN)
            self.evidence_label.pack(side="left")
            self.return_to_question = self.button(self.evidence_bar, "返回本题", self.back_to_question,
                                                  kind="ghost", bg=ui.WASH)
            self.return_to_question.pack(side="right")
        else:
            self.question_jump = tk.Frame(top, bg=ui.WHITE)
            self.question_jump.pack(side="right")
            self.question_jumps = {}
        body = tk.Frame(pane.body, bg=ui.WHITE)
        body.pack(fill="both", expand=True)
        self.reading_background.update((pane, pane.body, pane.background, top, body))
        if pane_key == "article":
            self.article_body = body
        text = StudyText(body, family=self.preferences.family, size=size,
                         translation_size=self.preferences.reading_sizes[2], article=pane_key == "article")
        text.card = pane
        scrollbar = Scrollbar(body, text.scroll, wheel=text.wheel, interrupt=text.interrupt_scroll, bg=ui.WHITE)
        text.pack(fill="both", expand=True)
        scrollbar.place(relx=1, y=0, relheight=1, anchor="ne")
        initial_fraction = 0.52 if pane_key == "article" else 0.44
        parent.add(pane, minsize=px(pane, 310), width=round(self.study_width * initial_fraction), stretch="always")
        text.ink = None
        if sys.platform == "win32":
            text.ink = InkOverlay(
                text, lambda: (self.pen_color.get(), self.pen_width.get()),
                lambda color, width, points: self.save_stroke(pane_key, color, width, points),
                self.erase_strokes, lambda: self.pan_space,
            )
        if pane_key == "questions":
            text.options = OptionRows(text, self.record_answer,
                                      lambda: self.attempt.ended is None and not self.pen_active,
                                      self.lookup_enabled, self.focus_question)

        text._last_yview = text.yview()

        def scrolled(first, last):
            new_view = float(first), float(last)
            if abs(new_view[0] - text._last_yview[0]) > 1e-4 and self.lookup_pane is text:
                self.clear_translation()
            text._last_yview = new_view
            scrollbar.set(first, last)
            if text.ink is not None:
                text.ink.viewport_changed()
            if text.options is not None:
                text.options.invalidate()
                self.update_current_question()

        text.configure(yscrollcommand=scrolled)
        if text.options is not None:
            text.bind("<Configure>", lambda event: text.options.invalidate(), add="+")
        text.bind("<MouseWheel>", text.wheel, add="+")
        text.bind("<FocusIn>", lambda event: self.show_reading_pane(pane_key), add="+")
        text.bind("<ButtonRelease-1>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<Double-Button-1>", self.quick_lookup_click)
        text.bind("<KeyPress-space>", lambda event: self.space_pan(True))
        text.bind("<KeyRelease-space>", lambda event: self.space_pan(False))
        text.bind("<FocusOut>", lambda event: setattr(self, "pan_space", False), add="+")
        text.bind("<KeyRelease>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<ButtonPress-3>", self.begin_marker_drag)
        text.bind("<B3-Motion>", self.move_marker_drag)
        text.bind("<ButtonRelease-3>", self.finish_marker_drag)
        text.bind("<Escape>", lambda event: text.cancel_right_selection())
        text.bind("<Shift-F10>", lambda event: self.selection_menu(event, from_keyboard=True))
        text.bind("<Menu>", lambda event: self.selection_menu(event, from_keyboard=True))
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
            self.reading_panes[self.visible_pane].focus_set()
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
            self.pen_bar.update_idletasks()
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
                self._dock_place_key = None
            return
        max_rise = px(self.pen_bar, 12)
        start_progress = self.dock_opacity / 255.0
        target_progress = 1.0 if opening else 0.0

        def frame(pos, _):
            clamped = max(0.0, min(1.0, pos))
            self.dock_rise = round(max_rise * (1.0 - pos))
            self.dock_opacity = round(255 * clamped)
            self.position_dock()
            make_transparent(self.pen_bar, passthrough=False, opacity=self.dock_opacity)

        def finish():
            if not opening:
                self.pen_bar.place_forget()
                self._dock_place_key = None

        self.dock_animation.play_spring(
            start_progress, target_progress, frame,
            damping=0.88 if opening else 1.0,
            response=0.26 if opening else 0.20,
            done=finish,
        )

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
        show_alert(self.root, "批注保存失败", f"{detail}本次更改未保存，可重试。")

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

    def is_reading_blank(self, event):
        widget = event.widget
        if widget in self.reading_background:
            return True
        if isinstance(widget, StudyText):
            if widget.options is not None and widget.options.row_at(event) is not None:
                return False
            return widget.blank_at(event.x, event.y)
        return False

    def begin_blank_click(self, event):
        self.blank_press = None
        if (not self.pen_active and (self.lookup_window is not None or self.translation_pane is not None)
                and self.is_reading_blank(event)):
            self.blank_press = event.widget, event.x_root, event.y_root, self.token

    def cancel_blank_drag(self, event):
        if self.blank_press is not None:
            _, x, y, _ = self.blank_press
            if abs(x - event.x_root) + abs(y - event.y_root) > px(self.root, 4):
                self.blank_press = None

    def end_blank_click(self, event):
        self.cancel_blank_drag(event)
        press, self.blank_press = self.blank_press, None
        if press is not None:
            widget, _, _, token = press
            if (widget is event.widget and token == self.token and self.is_reading_blank(event)
                    and not (isinstance(widget, StudyText) and widget.tag_ranges("sel"))):
                self.clear_translation()

    def close_context_menu(self):
        menu, self.context_menu = self.context_menu, None
        if menu is not None and menu.winfo_exists():
            menu.dismiss(restore_focus=False)

    def begin_marker_drag(self, event):
        if not self.pen_active:
            event.widget.begin_right_selection(event)
        return "break"

    def move_marker_drag(self, event):
        if not self.pen_active:
            event.widget.extend_right_selection(event)
        return "break"

    def finish_marker_drag(self, event):
        widget = event.widget
        if widget.right_selection is None:
            return "break"
        if self.pen_active:
            widget.cancel_right_selection()
        elif widget.finish_right_selection(event):
            self.select_widget(widget)
            ranges = widget.selected()
            if ranges:
                self.change_markers(widget, ranges, "add")
            else:
                widget.tag_remove("sel", "1.0", "end")
        else:
            return self.selection_menu(event)
        return "break"

    def selection_menu(self, event, *, from_keyboard=False):
        if self.pen_active:
            return "break"
        widget = event.widget
        selected = widget.selected()
        ranges = selected
        if from_keyboard:
            index = widget.index("sel.first" if selected else "insert")
            bounds = widget.bbox(index)
            x, y = (bounds[0], bounds[1] + bounds[3]) if bounds else (px(widget, 20), px(widget, 5))
            x_root, y_root = widget.winfo_rootx() + x, widget.winfo_rooty() + y
        else:
            index = widget.index(f"@{event.x},{event.y}")
            x_root, y_root = event.x_root, event.y_root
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
        groups = (
            (("翻译", lambda: self.request_translation(widget)),) if allow_translation else (),
            tuple((label, lambda action=action: self.change_markers(widget, ranges, action))
                  for label, action in options),
            (("收起译文", self.clear_translation),) if can_clear else (),
        )
        self.close_context_menu()
        self.context_menu = ContextMenu(widget, groups, x_root, y_root, from_keyboard=from_keyboard)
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
        self.pane_positions.clear()
        self.question_target = None
        self.clear_evidence()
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
        text.write("\n", "title-gap")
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
            review = ""
            if self.attempt.ended is not None:
                review = "correct" if chosen == question["answer"] else ("wrong" if chosen else "unanswered")
            jump = Button(self.question_jump, str(number), lambda question_key=key: self.jump_question(question_key),
                          kind="question", selected=bool(chosen), review=review,
                          tooltip=f"跳转到第 {number} 题", bg=ui.WHITE)
            jump.bind("<Down>", lambda event, question_key=key: self.focus_question_options(question_key))
            jump.pack(side="left", padx=px(jump, 1.5))
            self.question_jumps[key] = jump
            jump.set_visual("current", key == self.current_question)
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
                row = text.options.add(key, letter, chosen == letter, result, question["options"][letter])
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
                button = self.button(text, "查看答案与解析", lambda k=key: self.reveal(k),
                                     kind="ghost", bg=ui.WHITE)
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
        self.update_current_question()

    def release_question_target(self):
        self.question_target = None

    def update_current_question(self):
        text = self.question_view
        if not self.question_jumps:
            self.current_question = None
            return
        target = self.question_target
        if target not in self.question_jumps:
            top = text.index(f"@0,{int(text.cget('pady')) + px(text, 18)}")
            target = next(iter(self.question_jumps))
            for key in self.question_jumps:
                if text.compare(text.ink_starts[f"{key[1]}:stem"], "<=", top):
                    target = key
                else:
                    break
        self.set_current_question(target)

    def set_current_question(self, key):
        previous = self.question_jumps.get(self.current_question)
        self.current_question = key
        current = self.question_jumps.get(key)
        if previous is not None and previous is not current:
            previous.set_visual("current", False)
        if current is not None:
            current.set_visual("current", True)

    def focus_question(self, key):
        self.question_target = key
        self.set_current_question(key)

    def jump_question(self, key):
        self.show_reading_pane("questions")
        self.focus_question(key)
        self.question_view.jump(self.question_view.ink_starts[f"{key[1]}:stem"])

    def focus_question_options(self, key):
        self.show_reading_pane("questions")
        rows = self.question_view.options
        first = next((row for row in rows.rows.values() if row.key == key), None)
        if first is not None:
            rows.focus_row(first)
        return "break"

    def write_explanation(self, text, question, chosen):
        correct = question["answer"]
        status = "答对" if chosen == correct else ("答错" if chosen else "未作答")
        tag = "correct" if chosen == correct else ("incorrect" if chosen else "unanswered")
        start = text.ink_starts[f"{question['no']}:explanation"]
        text.write(f"{status}  ·  你的答案 {chosen or '—'}  ·  参考答案 {correct}",
                   "explanation", "explanation-title", tag)
        text.write("\n", "explanation", "explanation-title")
        text.write(question["explanation"] + "\n", "explanation")
        # Match explanation block background so the button leaves no white cutout.
        button = Button(text, "定位原文", lambda: self.highlight(question["evidence"], question["no"]),
                        kind="tinted", bg=ui.EXPLANATION)
        if text.ink is not None:
            text.ink.bind_pointer(button)
        pos = text.end()
        text.window_create("end", window=button)
        text.tag_add("explanation-button-row", pos, text.end())
        text.write("\n", "explanation-button-row")
        text.options.add_explanation(start, text.end())

    def highlight(self, indices, number=None):
        if number is not None:
            key = (self.current_article()["id"], number)
            self.evidence_return = self.question_view.scroll_position(), key
            self.evidence_label.configure(text=f"第 {number} 题依据")
            self.evidence_bar.pack(before=self.article_body, fill="x", padx=px(self.article, 13))
        self.show_reading_pane("article")
        self.article.tag_remove("evidence", "1.0", "end")
        for index in indices:
            start, end = self.sentence_ranges[index - 1]
            self.article.tag_source("evidence", start, end)
        self.article.jump(self.sentence_ranges[indices[0] - 1][0])
        self.article.focus_set()

    def clear_evidence(self):
        self.evidence_return = None
        self.evidence_bar.pack_forget()
        self.article.tag_remove("evidence", "1.0", "end")

    def back_to_question(self):
        if self.evidence_return is None:
            return
        position, key = self.evidence_return
        self.clear_evidence()
        self.show_reading_pane("questions")
        self.focus_question(key)
        self.question_view.restore_position(position)
        jump = self.question_jumps.get(key)
        (jump or self.question_view).focus_set()

    def record_answer(self, key, letter, when=None):
        if self.attempt.due(when):
            self.submit()
            return
        if letter:
            self.attempt.answer(*key, letter, now=when)
        elif self.attempt.ended is None:
            self.attempt.answers.pop(key, None)
        if key in self.question_jumps:
            self.question_jumps[key].set_visual("selected", bool(letter))
            if letter:
                self.focus_question(key)
        if key in self.attempt.revealed:
            self.show_questions(retain_scroll=True)
        self.update_clock()

    def reveal(self, key):
        if self.attempt.mode == "training" and self.attempt.ended is None:
            self.question_view.options.commit_click()
            self.attempt.revealed.add(key)
            self.show_questions(retain_scroll=True)

    def manual_submit(self):
        if self.submission_pending or (
            self.attempt.ended is None
            and ask_confirm(self.root, "提交作答", "现在交卷并查看成绩与解析？",
                            confirm_text="交卷", cancel_text="取消")
        ):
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
            show_alert(self.root, "作答记录保存失败", f"{detail}本次作答仍在当前页面，可点击「重试保存」。")

    def toggle_wrong(self):
        if self.pen_active:
            self.set_pen(False)
        self.filter_wrong = not self.filter_wrong
        self.question_target = None
        self.clear_evidence()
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
        mode_name = "考试模式" if self.attempt.mode == "exam" else "训练模式"
        if self.attempt.ended is None:
            if self.clock_pill.winfo_manager():
                self.clock.configure(text=format_duration(self.attempt.elapsed()))
            answered = sum(bool(chosen) for _, _, chosen in results)
            self.score_label.configure(text=f"{mode_name} · 已答 {answered}/{len(results)}")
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
            show_alert(self.root, "无法保存设置", "即时查词设置未能保存，请稍后重试。")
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
            pane.options.rollback_lookup_click(event)
        self.clear_translation(immediate=True)
        pane.update_idletasks()
        pane._last_yview = pane.yview()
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
            show_alert(self.root, "无法保存重点词", "请稍后再试。")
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
        heading = tk.Frame(surface, bg=ui.BG)
        heading.pack(fill="x", pady=(0, px(surface, 15)))
        self.label(heading, title, size=18, bold=True).pack(side="left")
        self.label(heading, f"{len(rows)} {unit}", size=10, fg=ui.MUTED).pack(side="right")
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
                parts.extend([(f"{letter}.  {question['options'][letter]}\n", "option-en"),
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
    ui.set_theme()
    root = tk.Tk()
    root.report_callback_exception = lambda exc, value, trace: LOGGER.error(
        "界面操作失败", exc_info=(exc, value, trace))
    try:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=args.data_dir / "app.log", encoding="utf-8", level=logging.ERROR)
        if not ICON_PATH.exists():
            try:
                ensure_app_icon(ICON_PATH)
            except OSError:
                pass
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

import argparse
import logging
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from core import (
    HOME, LETTERS, TRANSLATION_ERRORS, WORD, Attempt, Records, find_word,
    load_bank, translate_online,
)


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


class StudyText(tk.Text):
    def __init__(self, parent, *, size=13, padding=20, **kwargs):
        super().__init__(parent, bg=WHITE, fg=INK, relief="flat", bd=0,
                         height=1, width=1, wrap="word", font=(ENGLISH, size),
                         padx=padding, pady=14, selectbackground="#a8ded6",
                         selectforeground=INK, exportselection=False, **kwargs)
        self.segments = []
        self.tag_configure("title", font=(ENGLISH, size + 6, "bold"), spacing3=12)
        self.tag_configure("label", font=(CHINESE, 10), foreground=MUTED, spacing3=5)
        self.tag_configure("stem", font=(ENGLISH, size, "bold"))
        self.tag_configure("paragraph", spacing1=2, spacing3=9)
        self.tag_configure("correct", font=(CHINESE, 10), foreground=GOOD)
        self.tag_configure("incorrect", font=(CHINESE, 10), foreground=BAD)
        self.tag_configure("explanation", font=(CHINESE, 10), foreground=INK)
        self.tag_configure("evidence", background="#ffebad")
        self.configure(state="disabled")

    def reset(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.segments.clear()

    def end(self):
        return self.index("end-1c")

    def write(self, value, *tags):
        self.insert("end", value, tags)

    def segment(self, en, zh, *tags):
        start = self.end()
        self.write(en, *tags)
        end = self.end()
        self.segments.append((start, end, en, zh))
        return start, end

    def selected(self):
        if not self.tag_ranges("sel"):
            return "", []
        lo, hi = self.index("sel.first"), self.index("sel.last")
        segments = [item for item in self.segments
                    if self.compare(lo, "<", item[1]) and self.compare(hi, ">", item[0])]
        return self.get(lo, hi).strip(), segments


class Reader:
    def __init__(self, root, bank, db_path):
        self.root = root
        self.root.title("CET-4 仔细阅读")
        self.root.minsize(880, 580)
        self.root.geometry("1160x750")
        self.root.configure(bg=BG)
        self.bank = bank
        self.articles = {a["id"]: a for a in bank["articles"]}
        self.records = Records(db_path)
        self.attempt = None
        self.current = 0
        self.filter_wrong = False
        self.selection = None
        self.token = 0
        self.enabled_online = tk.BooleanVar(root, True)
        self.last_online_failure = float("-inf")
        self.results_queue = queue.Queue()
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
        self.show_home()
        self.root.after(160, self.tick)
        self.root.after(100, self.receive_translations)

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
        style.configure("Treeview", font=(CHINESE, 11), rowheight=31, background=WHITE,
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
        for child in self.host.winfo_children():
            child.destroy()

    def navigate(self, view):
        if self.attempt and self.attempt.ended is None:
            if not messagebox.askyesno("结束当前作答", "离开会结束这次作答。确定离开吗？",
                                       parent=self.root, default="no"):
                return
        self.attempt = None
        {"home": self.show_home, "mistakes": self.show_mistakes,
         "vocabulary": self.show_vocabulary}[view]()

    def close(self):
        if not self.attempt or self.attempt.ended is not None or messagebox.askyesno(
                "退出", "退出会结束这次作答。确定退出吗？", parent=self.root, default="no"):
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
        ttk.Checkbutton(surface, text="允许在线翻译选中的英文（发送给翻译服务）",
                        variable=self.enabled_online).pack(anchor="w", pady=(3, 0))

    def start(self, mode, articles):
        self.attempt = Attempt(mode, articles)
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

        frame = tk.Frame(self.host, bg=BG, padx=18, pady=2)
        frame.pack(fill="both", expand=True)
        panes = tk.PanedWindow(frame, sashwidth=8, background=BG, borderwidth=0,
                               orient="horizontal", showhandle=False, opaqueresize=True)
        panes.pack(fill="both", expand=True)
        self.article = self.make_pane(panes, "原文", 13, initial_width=585)
        self.question_view = self.make_pane(panes, "题目与选项", 12, initial_width=470)

        self.aid_area = tk.Frame(self.host, bg=BG, padx=18, pady=8)
        actions = tk.Frame(self.aid_area, bg=BG)
        actions.pack(fill="x", pady=(0, 4))
        self.button(actions, "翻译选中文字", lambda: self.request_translation(False)).pack(side="left")
        self.button(actions, "查单词", lambda: self.request_translation(True)).pack(side="left", padx=7)
        self.aid_status = self.label(actions, "选中文字后翻译，或双击单词再查词。", fg=MUTED)
        self.aid_status.pack(side="left", padx=5)
        self.aid_result = tk.Text(self.aid_area, height=3, bg=WHITE, fg=INK, wrap="word",
                                  relief="flat", font=(CHINESE, 11), padx=10, pady=6,
                                  highlightthickness=1, highlightbackground=LINE,
                                  state="disabled")
        self.aid_result.pack(fill="x", expand=True)
        self.refresh_controls()
        self.show_article()
        self.show_questions()

    def make_pane(self, parent, title, size, initial_width):
        pane = tk.Frame(parent, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
        self.label(pane, title, bg=WHITE, fg=MUTED, bold=True).pack(anchor="w", padx=17, pady=(9, 0))
        body = tk.Frame(pane, bg=WHITE)
        body.pack(fill="both", expand=True)
        text = StudyText(body, size=size)
        scrollbar = ttk.Scrollbar(body, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        parent.add(pane, minsize=300, width=initial_width, stretch="always")
        text.bind("<ButtonRelease-1>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<KeyRelease>", lambda event: self.select_widget(event.widget), add="+")
        text.bind("<Button-3>", self.selection_menu)
        return text

    def select_widget(self, widget):
        if widget.tag_ranges("sel"):
            other = self.question_view if widget is self.article else self.article
            other.tag_remove("sel", "1.0", "end")
            self.selection = widget

    def selection_menu(self, event):
        if self.attempt and self.attempt.aids_open and event.widget.tag_ranges("sel"):
            self.select_widget(event.widget)
            menu = tk.Menu(self.root, tearoff=False, font=(CHINESE, 10))
            menu.add_command(label="翻译选中文字", command=lambda: self.request_translation(False))
            menu.add_command(label="查单词", command=lambda: self.request_translation(True))
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
        return "break"

    def current_article(self):
        return self.attempt.articles[self.current]

    def switch_article(self, index):
        if index == self.current:
            return
        self.current = index
        self.token += 1
        self.selection = None
        self.set_aid("选中文字后翻译，或双击单词再查词。", "")
        self.show_article()
        self.show_questions()

    def show_article(self):
        data = self.current_article()
        text = self.article
        text.reset()
        text.write(f"2026 年 6 月  /  第 {data['set']} 套  /  第 {data['part']} 篇\n", "label")
        text.segment(data["title"], data["title_zh"], "title")
        text.write("\n\n", "title")
        self.sentence_ranges = []
        for paragraph in data["paragraphs"]:
            start = text.end()
            for index, sentence in enumerate(paragraph):
                if index:
                    text.write(" ")
                self.sentence_ranges.append(text.segment(sentence["en"], sentence["zh"]))
            text.write("\n\n")
            text.tag_add("paragraph", start, text.end())
        text.configure(state="disabled")
        text.yview_moveto(0)

    def show_questions(self, retain_scroll=False):
        data = self.current_article()
        text = self.question_view
        scroll = text.yview()[0] if retain_scroll else 0
        for widget in text.winfo_children():
            widget.destroy()
        text.reset()
        text.write(f"第 {data['part']} 篇 · 5 道题\n\n", "label")
        shown = 0
        for question in data["questions"]:
            number = question["no"]
            key = (data["id"], number)
            chosen = self.attempt.answers.get(key, "")
            if self.filter_wrong and chosen == question["answer"]:
                continue
            shown += 1
            text.write(f"{number}.  ", "stem")
            text.segment(question["stem"], question["stem_zh"], "stem")
            text.write("\n\n")
            variable = tk.StringVar(text, chosen)
            for letter in LETTERS:
                option = ttk.Radiobutton(text, text=letter, value=letter, variable=variable,
                                         style="Option.TRadiobutton",
                                         command=lambda key=key, v=variable: self.record_answer(key, v.get()))
                option.answer_variable = variable
                if self.attempt.ended is not None:
                    option.state(["disabled"])
                text.window_create("end", window=option, padx=3)
                text.write("  ")
                text.segment(question["options"][letter], question["options_zh"][letter])
                text.write("\n")
            text.write("\n")
            if self.attempt.ended is not None or key in self.attempt.revealed:
                self.write_explanation(text, question, chosen)
            elif self.attempt.mode == "training":
                button = self.button(text, "查看答案与解析", lambda k=key: self.reveal(k))
                text.window_create("end", window=button)
                text.write("\n")
            text.write("\n")
        if not shown:
            text.write("这一篇全部答对。", "explanation")
        text.configure(state="disabled")
        text.yview_moveto(scroll)

    def write_explanation(self, text, question, chosen):
        correct = question["answer"]
        status = "答对" if chosen == correct else ("答错" if chosen else "未作答")
        tag = "correct" if chosen == correct else "incorrect"
        text.write(f"{status}  ·  你的答案 {chosen or '—'}  ·  参考答案 {correct}\n", tag)
        text.write(question["explanation"] + "\n", "explanation")
        button = self.button(text, "定位原文", lambda indices=question["evidence"]: self.highlight(indices))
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
        self.records.record_mistakes(self.attempt.results())
        self.refresh_controls()
        self.show_questions(retain_scroll=True)
        self.update_clock()

    def toggle_wrong(self):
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
        self.root.after(160, self.tick)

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

    def request_translation(self, lookup):
        if not self.attempt or not self.attempt.aids_open:
            return
        content, segments = self.selection.selected() if self.selection else ("", [])
        if not content or not segments:
            self.set_aid("请先在原文、题干或选项里选中文字。", "")
            return
        self.token += 1
        token = self.token
        translations = list(dict.fromkeys(item[3] for item in segments))
        offline = "\n".join(item for item in translations if item)
        offline_label = "离线译文 · 显示所选位置的完整句子"
        saved = None
        if lookup:
            if not WORD.fullmatch(content):
                self.set_aid("查词时请选择一个英文单词。", "")
                return
            word, meaning = find_word(self.bank["dictionary"], content)
            article = self.current_article()
            origin = f"2026 年 6 月第 {article['set']} 套第 {article['part']} 篇"
            if self.attempt.mode == "training":
                saved = (word, content, segments[0][2], origin)
                self.records.remember(word, content, meaning, saved[2], origin)
            offline = f"{content}  {meaning}" if meaning else f"{content}  ·  词库未收录\n{offline}"
            offline_label = "离线查词" + (" · 已加入单词本" if saved else "")
        if not self.enabled_online.get() or time.monotonic() - self.last_online_failure < 60:
            self.set_aid(offline_label, offline)
            return
        self.set_aid("正在翻译选中的文字…", offline)
        threading.Thread(target=self.translate_worker, daemon=True,
                         args=(token, content, offline_label, offline, saved)).start()

    def translate_worker(self, token, content, offline_label, offline, saved):
        try:
            result = translate_online(content)
        except TRANSLATION_ERRORS:
            result = ""
        self.results_queue.put((token, result, offline_label, offline, saved))

    def receive_translations(self):
        while not self.results_queue.empty():
            token, result, label, offline, saved = self.results_queue.get_nowait()
            if token == self.token and self.attempt:
                if result:
                    self.last_online_failure = float("-inf")
                    self.apply_online(result, saved)
                else:
                    self.last_online_failure = time.monotonic()
                    self.set_aid(f"{label} · 在线服务暂不可用", offline)
        self.root.after(100, self.receive_translations)

    def apply_online(self, result, saved):
        if saved:
            self.records.remember(saved[0], saved[1], result, saved[2], saved[3])
        self.set_aid("在线译文 · 仅翻译选中文字" + (" · 已加入单词本" if saved else ""), result)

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
            self.write_detail(detail, "在训练中选中英文单词，点击「查单词」即可收录。")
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
    parser.add_argument("--data-dir", type=Path, default=HOME)
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=args.data_dir / "app.log", encoding="utf-8", level=logging.ERROR)
    bank = load_bank(ROOT / "bank.json")
    root = tk.Tk()
    root.report_callback_exception = lambda exc, value, trace: logging.error(
        "界面操作失败", exc_info=(exc, value, trace))
    Reader(root, bank, args.data_dir / "study.sqlite3")
    root.mainloop()


if __name__ == "__main__":
    run()

"""Master-detail presentation for mistakes and vocabulary."""
import tkinter as tk

import ui
from ui import Button, Card, Scrollbar, Switch, Tooltip, draw_icon, px, raster_icon, rounded


PAGE_SIZE = 24


def bind_search_icon(canvas, name, size, normal_color, hover_color=None):
    last_drawn = None
    hovered = False

    def paint(event):
        nonlocal last_drawn, hovered
        if event.type == tk.EventType.Configure:
            width, height = event.width, event.height
        else:
            hovered = event.type == tk.EventType.Enter
            width, height = canvas.winfo_width(), canvas.winfo_height()
        color = (hover_color if hovered else normal_color)()
        key = width, height, color
        if min(width, height) >= 4 and key != last_drawn:
            raster_icon(canvas, name, size, color)
            last_drawn = key

    canvas.bind("<Configure>", paint)
    if hover_color is not None:
        canvas.bind("<Enter>", paint)
        canvas.bind("<Leave>", paint)


class RecordsView(tk.Frame):
    def __init__(self, parent, *, rows, label, empty_title, empty_hint, selected, select,
                 focused=None, set_focus=None, quiz=False, set_quiz=None):
        super().__init__(parent, bg=ui.BG)
        self.rows = rows
        self.keys = list(rows)
        self.buttons = {}
        self.selected = None
        self.page = 0
        self.page_count = max(1, (len(self.keys) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.english_rows = label == "单词"
        self.persist = select
        self.focused = focused if focused is not None else set()
        self.set_focus = set_focus
        self.quiz, self.set_quiz = quiz, set_quiz
        self.revealed = None
        self.search_value = tk.StringVar(self)
        self.search_values = {
            key: (" ".join((str(key), name, origin)), " ".join((subtext, *(value for value, _ in parts))))
            for key, (name, subtext, origin, parts) in rows.items()
        }
        self.stacked = False
        self.last_width = None
        self.columnconfigure(0, weight=1, uniform="records")
        self.columnconfigure(1, weight=2, uniform="records")
        self.rowconfigure(0, weight=1)
        self.list_card = Card(self, fill=ui.SIDEBAR, padding=9, shadow=False)
        self.detail = Card(self, padding=17, shadow=False)
        self.list_card.grid(row=0, column=0, sticky="nsew", padx=(0, px(self, 13)))
        self.detail.grid(row=0, column=1, sticky="nsew")
        self.bind("<Configure>", self.resize)
        self.build_list()
        self.build_detail(empty_title, empty_hint)
        self.search_value.trace_add("write", self.filter)
        self.show_page(self.keys.index(selected) // PAGE_SIZE if selected in self.rows else 0)
        self.show(selected)

    def resize(self, event):
        if event.widget is not self or event.width == self.last_width:
            return
        self.last_width = event.width
        stacked = event.width < px(self, 855)
        if stacked == self.stacked:
            return
        self.stacked = stacked
        if stacked:
            self.list_card.grid_configure(row=0, column=0, columnspan=2, padx=0, pady=(0, px(self, 12)))
            self.detail.grid_configure(row=1, column=0, columnspan=2)
        else:
            self.list_card.grid_configure(row=0, column=0, columnspan=1, padx=(0, px(self, 13)), pady=0)
            self.detail.grid_configure(row=0, column=1, columnspan=1)
        self.rowconfigure(1, weight=int(stacked))
        for row in self.buttons.values():
            row.configure(chevron=stacked)

    def build_list(self):
        parent = self.list_card.body
        search = Card(parent, outer=ui.SIDEBAR, fill=ui.SLOT, radius=10, padding=5, inset_x=9, shadow=False)
        search.pack(fill="x", padx=px(self, 3), pady=(px(self, 3), px(self, 8)))
        size = px(self, 16)
        icon = tk.Canvas(search.body, bg=ui.SLOT, width=size, height=size, bd=0, highlightthickness=0)
        bind_search_icon(icon, "search", size, lambda: ui.MUTED)
        icon.pack(side="left", padx=(0, px(self, 6)))

        entry_host = tk.Frame(search.body, bg=ui.SLOT)
        entry_host.pack(side="left", fill="x", expand=True)
        placeholder_text = "搜索单词、释义或来源" if self.english_rows else "搜索题目、解析或来源"
        self.search_entry = tk.Entry(entry_host, textvariable=self.search_value, width=1, bg=ui.SLOT, fg=ui.INK,
                                     insertbackground=ui.INK, font=(ui.CHINESE, 10), bd=0, highlightthickness=0,
                                     relief="flat")
        self.search_entry.pack(fill="x", expand=True, ipady=px(self, 2))
        self.placeholder = tk.Label(entry_host, text=placeholder_text, bg=ui.SLOT, fg=ui.WEAK,
                                    font=(ui.CHINESE, 10), anchor="w", cursor="xterm")
        self.placeholder.place(x=0, rely=0.5, anchor="w")
        self.placeholder.bind("<Button-1>", lambda e: self.search_entry.focus_set())

        self.clear_search_btn = tk.Canvas(search.body, bg=ui.SLOT, width=size, height=size,
                                          bd=0, highlightthickness=0, cursor="hand2")
        bind_search_icon(self.clear_search_btn, "clear", size, lambda: ui.WEAK, lambda: ui.MUTED)
        self.clear_search_btn.bind("<Button-1>", self.clear_search_click)
        Tooltip(self.clear_search_btn, "清除搜索")
        self.search_entry.bind("<Escape>", self.clear_search)

        self.pager = tk.Frame(parent, bg=ui.SIDEBAR)
        self.previous = Button(self.pager, "‹ 上一页", lambda: self.show_page(self.page - 1),
                               kind="ghost", bg=ui.SIDEBAR)
        self.next = Button(self.pager, "下一页 ›", lambda: self.show_page(self.page + 1),
                           kind="ghost", bg=ui.SIDEBAR)
        self.previous.pack(side="left")
        self.next.pack(side="right")
        self.page_label = tk.Label(self.pager, bg=ui.SIDEBAR, fg=ui.MUTED, font=(ui.CHINESE, 9))
        self.page_label.pack(fill="both", expand=True)
        self.list_canvas = canvas = tk.Canvas(parent, bg=ui.SIDEBAR, bd=0, highlightthickness=0,
                                              width=1, height=px(self, min(212, 59 * len(self.rows))))
        self.list_scroll = Scrollbar(parent, canvas.yview, bg=ui.SIDEBAR)
        self.list_scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=self.list_scroll.set, yscrollincrement=px(self, 24))
        self.menu = tk.Frame(canvas, bg=ui.SIDEBAR)
        item = canvas.create_window(0, 0, window=self.menu, anchor="nw")
        item_width = menu_size = None

        def resize_list(event):
            nonlocal item_width
            if event.width != item_width:
                canvas.itemconfigure(item, width=event.width)
                item_width = event.width

        def resize_menu(event):
            nonlocal menu_size
            size = event.width, event.height
            if size != menu_size:
                canvas.configure(scrollregion=canvas.bbox(item))
                menu_size = size

        canvas.bind("<Configure>", resize_list)
        self.menu.bind("<Configure>", resize_menu)
        canvas.bind("<MouseWheel>", self.list_scroll.wheel)
        self.menu.bind("<MouseWheel>", self.list_scroll.wheel)

    def _sync_search_chrome(self):
        has_text = bool(self.search_value.get())
        if has_text:
            self.placeholder.place_forget()
            if not self.clear_search_btn.winfo_manager():
                self.clear_search_btn.pack(side="right", padx=(px(self, 4), 0))
        else:
            self.clear_search_btn.pack_forget()
            self.placeholder.place(x=0, rely=0.5, anchor="w")

    def clear_search_click(self, event=None):
        self.search_value.set("")
        self.search_entry.focus_set()
        return "break"

    def clear_search(self, event):
        if self.search_value.get():
            self.search_value.set("")
            return "break"
        return None

    def filter(self, *args):
        self._sync_search_chrome()
        words = self.search_value.get().casefold().split()

        def matches(key):
            name, details = self.search_values[key]
            values = name if self.quiz else f"{name} {details}"
            return all(term in values.casefold() for term in words)

        self.keys = [key for key in self.rows if matches(key)]
        self.page_count = max(1, (len(self.keys) + PAGE_SIZE - 1) // PAGE_SIZE)
        if self.selected is not None and self.selected not in self.keys:
            self.show(None)
        self.show_page(0)

    def show_page(self, page):
        if not 0 <= page < self.page_count:
            return
        self.page = page
        for child in self.menu.winfo_children():
            child.destroy()
        self.buttons.clear()
        start = page * PAGE_SIZE
        for key in self.keys[start:start + PAGE_SIZE]:
            name, subtext, origin, _ = self.rows[key]
            if self.english_rows:
                subtext = origin if self.quiz else " · ".join(filter(None, (subtext, origin)))
            row = Button(self.menu, ("★  " if key in self.focused else "") + name, lambda k=key: self.show(k),
                         kind="row", selected=key == self.selected, subtext=subtext,
                         english=self.english_rows, tooltip=name, bg=ui.SIDEBAR, chevron=self.stacked)
            row.pack(fill="x", padx=px(self, 3), pady=(0, px(self, 2)))
            row.bind("<MouseWheel>", self.list_scroll.wheel)
            row.bind("<FocusIn>", lambda event, child=row: self.scroll_to_row(self.list_canvas, child), add="+")
            self.buttons[key] = row
        if not self.keys and self.search_value.get().strip():
            tk.Label(self.menu, text="未找到匹配记录", font=(ui.CHINESE, 10),
                     bg=ui.SIDEBAR, fg=ui.MUTED).pack(pady=px(self, 16))
        self.list_canvas.yview_moveto(0)
        if self.page_count > 1:
            self.pager.pack(side="bottom", fill="x", pady=(px(self, 4), 0), before=self.list_scroll)
            self.page_label.configure(text=f"{page + 1} / {self.page_count}")
            self.previous.state(["!disabled" if page > 0 else "disabled"])
            self.next.state(["!disabled" if page + 1 < self.page_count else "disabled"])
        else:
            self.pager.pack_forget()

    def scroll_to_row(self, canvas, row):
        display_top = canvas.canvasy(0)
        display_bottom = display_top + canvas.winfo_height()
        y, height = row.winfo_y(), row.winfo_height()
        bbox = canvas.bbox("all")
        total = bbox[3] if bbox else 1
        if y < display_top:
            canvas.yview_moveto(y / max(1, total))
        elif y + height > display_bottom:
            canvas.yview_moveto((y + height - canvas.winfo_height() + 1) / max(1, total))

    def build_detail(self, empty_title, empty_hint):
        self.empty = tk.Frame(self.detail.body, bg=ui.WHITE)
        icon = tk.Canvas(self.empty, bg=ui.WHITE, width=px(self, 42), height=px(self, 42),
                         bd=0, highlightthickness=0)
        icon.pack(pady=(0, px(self, 8)))
        rounded(icon, 0, 0, px(self, 42), px(self, 42), px(self, 12), fill=ui.WASH, outline="")
        draw_icon(icon, "detail", px(self, 10), px(self, 10), px(self, 22), ui.ACCENT_TEXT)
        tk.Label(self.empty, text=empty_title, bg=ui.WHITE, fg=ui.INK, font=(ui.CHINESE, 13, "bold")).pack()
        tk.Label(self.empty, text=empty_hint, bg=ui.WHITE, fg=ui.MUTED, font=(ui.CHINESE, 10),
                 justify="center", wraplength=px(self, 240)).pack(pady=(px(self, 5), 0))
        if self.english_rows:
            self.quiz_button = Switch(self.detail.body, "遮挡释义自测", self.toggle_quiz,
                                      selected=self.quiz, bg=ui.WHITE)
            self.quiz_button.pack(anchor="e", pady=(0, px(self, 6)))
        self.record = tk.Frame(self.detail.body, bg=ui.WHITE)
        top = tk.Frame(self.record, bg=ui.WHITE)
        top.pack(fill="x", padx=px(self, 6))
        self.origin = tk.Label(top, bg=ui.WHITE, fg=ui.MUTED, font=(ui.CHINESE, 9))
        self.origin.pack(side="left")
        Button(top, "×", self.deselect, kind="ghost", tooltip="取消选择", bg=ui.WHITE).pack(side="right")
        if self.english_rows:
            self.star = Button(top, "☆", self.toggle_focus, kind="ghost",
                               tooltip="标记或取消重点", bg=ui.WHITE)
            self.star.pack(side="right")
            self.reveal_button = Button(self.record, "显示释义", self.reveal_definition,
                                        kind="tinted", bg=ui.WHITE)
        self.text = tk.Text(self.record, bg=ui.WHITE, fg=ui.INK, insertbackground=ui.INK,
                            font=(ui.CHINESE, 10), width=1, height=1,
                            bd=0, highlightthickness=0, padx=px(self, 7), pady=px(self, 4),
                            wrap="word", selectbackground=ui.SELECTION, selectforeground=ui.INK,
                            cursor="xterm", state="disabled")
        self.text.tag_configure("title", font=(ui.ENGLISH, 21, "bold"), spacing3=px(self, 4))
        self.text.tag_configure("muted", foreground=ui.MUTED, spacing3=px(self, 9))
        self.text.tag_configure("definition", font=(ui.CHINESE, 11), foreground=ui.INK, spacing3=px(self, 9))
        self.text.tag_configure("heading", font=(ui.CHINESE, 10, "bold"), spacing1=px(self, 12), spacing3=px(self, 5))
        self.text.tag_configure("english", font=(ui.ENGLISH, 12), spacing1=px(self, 4), spacing2=px(self, 5))
        self.text.tag_configure("option-en", font=(ui.ENGLISH, 12), spacing1=px(self, 6), spacing2=px(self, 4))
        self.text.tag_configure("answer", foreground=ui.GOOD, background=ui.WASH, font=(ui.CHINESE, 10, "bold"))
        self.text.tag_configure("given", foreground=ui.INK, background=ui.SLOT, font=(ui.CHINESE, 10))
        self.text.tag_configure("answer-gap", spacing3=px(self, 10))
        self.text.tag_configure("option-zh", foreground=ui.MUTED, font=(ui.CHINESE, 9),
                                spacing1=px(self, 1), spacing3=px(self, 9))
        scroll = Scrollbar(self.record, self.text.yview, bg=ui.WHITE)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=scroll.set)

    def show(self, key):
        if self.selected in self.buttons:
            self.buttons[self.selected].set_visual("selected", False)
        if self.selected != key:
            self.revealed = None
        self.selected = key if key in self.rows else None
        self.persist(self.selected)
        if self.selected is None:
            self.record.pack_forget()
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
            return
        if key in self.buttons:
            self.buttons[key].set_visual("selected", True)
        self.render_detail()
        self.empty.place_forget()
        self.record.pack(fill="both", expand=True)

    def render_detail(self):
        key = self.selected
        _, _, origin, parts = self.rows[key]
        self.origin.configure(text=origin)
        hidden = self.quiz and self.revealed != key
        if self.english_rows:
            self.star.configure(text="★" if key in self.focused else "☆")
            self.star.set_visual("selected", key in self.focused)
            self.reveal_button.pack_forget()
            if hidden:
                self.reveal_button.pack(anchor="w", before=self.text, padx=px(self, 6), pady=(px(self, 4), 0))
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for value, tag in parts:
            if not (hidden and tag == "definition"):
                self.text.insert("end", value, (tag,) if tag else ())
        self.text.configure(state="disabled")
        self.text.yview_moveto(0)

    def toggle_quiz(self):
        self.quiz = not self.quiz
        self.set_quiz(self.quiz)
        self.quiz_button.set_visual("selected", self.quiz)
        self.revealed = None
        self.filter()
        if self.selected is not None:
            self.render_detail()

    def reveal_definition(self):
        self.revealed = self.selected
        self.render_detail()

    def toggle_focus(self):
        key = self.selected
        if key is None:
            return
        target = key not in self.focused
        if self.set_focus(key, target):
            if target:
                self.focused.add(key)
            else:
                self.focused.discard(key)
            self.star.configure(text="★" if target else "☆")
            self.star.set_visual("selected", target)
            if key in self.buttons:
                name = self.rows[key][0]
                self.buttons[key].configure(text=("★  " if target else "") + name)

    def deselect(self):
        key = self.selected
        if key is None:
            return False
        self.show(None)
        if key in self.buttons:
            self.buttons[key].focus_set()
        return True

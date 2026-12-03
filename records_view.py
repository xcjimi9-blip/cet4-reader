"""Master-detail presentation for mistakes and vocabulary."""
import tkinter as tk

from ui import (ACCENT, BG, CHINESE, ENGLISH, GOOD, INK, LINE, MUTED, SLOT, WASH,
                WHITE, Button, Card, Scrollbar, draw_icon, px, rounded)


PAGE_SIZE = 24


class RecordsView(tk.Frame):
    def __init__(self, parent, *, rows, label, empty_title, empty_hint, selected, select):
        super().__init__(parent, bg=BG)
        self.rows = rows
        self.keys = list(rows)
        self.buttons = {}
        self.selected = None
        self.page = 0
        self.page_count = max(1, (len(self.keys) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.english_rows = label == "单词"
        self.persist = select
        self.stacked = False
        self.columnconfigure(0, weight=1, uniform="records")
        self.columnconfigure(1, weight=2, uniform="records")
        self.rowconfigure(0, weight=1)
        self.list_card = Card(self, padding=9)
        self.detail = Card(self, padding=13)
        self.list_card.grid(row=0, column=0, sticky="nsew", padx=(0, px(self, 13)))
        self.detail.grid(row=0, column=1, sticky="nsew")
        self.bind("<Configure>", self.resize)
        self.build_list(label)
        self.build_detail(empty_title, empty_hint)
        self.show_page(self.keys.index(selected) // PAGE_SIZE if selected in self.rows else 0)
        self.show(selected)

    def resize(self, event):
        stacked = event.width < px(self, 620)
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

    def build_list(self, label):
        parent = self.list_card.body
        tk.Label(parent, text=label, bg=WHITE, fg=MUTED, font=(CHINESE, 9)).pack(
            anchor="w", padx=px(self, 9), pady=(px(self, 5), px(self, 6)))
        if self.page_count > 1:
            pager = tk.Frame(parent, bg=WHITE)
            pager.pack(side="bottom", fill="x", pady=(px(self, 4), 0))
            self.previous = Button(pager, "上一页", lambda: self.show_page(self.page - 1), kind="ghost")
            self.next = Button(pager, "下一页", lambda: self.show_page(self.page + 1), kind="ghost")
            self.previous.pack(side="left")
            self.next.pack(side="right")
            self.page_label = tk.Label(pager, bg=WHITE, fg=MUTED, font=(CHINESE, 9))
            self.page_label.pack(fill="both", expand=True)
        self.list_canvas = canvas = tk.Canvas(parent, bg=WHITE, bd=0, highlightthickness=0,
                                              width=1, height=px(self, min(212, 59 * len(self.rows))))
        self.list_scroll = Scrollbar(parent, canvas.yview)
        self.list_scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=self.list_scroll.set, yscrollincrement=px(self, 24))
        self.menu = tk.Frame(canvas, bg=WHITE)
        item = canvas.create_window(0, 0, window=self.menu, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        self.menu.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox(item)))
        canvas.bind("<MouseWheel>", self.list_scroll.wheel)
        self.menu.bind("<MouseWheel>", self.list_scroll.wheel)

    def show_page(self, page):
        if not 0 <= page < self.page_count:
            return
        self.page = page
        for child in self.menu.winfo_children():
            child.destroy()
        self.buttons.clear()
        start = page * PAGE_SIZE
        for key in self.keys[start:start + PAGE_SIZE]:
            name, subtext, _, _ = self.rows[key]
            if self.buttons:
                tk.Frame(self.menu, bg=LINE, height=1).pack(fill="x", padx=px(self, 9))
            row = Button(self.menu, name, lambda k=key: self.show(k), kind="row",
                         selected=key == self.selected, subtext=subtext, english=self.english_rows, tooltip=name)
            row.pack(fill="x")
            row.bind("<MouseWheel>", self.list_scroll.wheel)
            row.bind("<FocusIn>", lambda event, child=row: self.scroll_to_row(self.list_canvas, child), add="+")
            self.buttons[key] = row
        self.list_canvas.yview_moveto(0)
        if self.page_count > 1:
            self.page_label.configure(text=f"{page + 1} / {self.page_count}")
            self.previous.state(["!disabled" if page > 0 else "disabled"])
            self.next.state(["!disabled" if page + 1 < self.page_count else "disabled"])

    def scroll_to_row(self, canvas, row):
        display_top = canvas.canvasy(0)
        display_bottom = display_top + canvas.winfo_height()
        y, height = row.winfo_y(), row.winfo_height()
        total = canvas.bbox("all")[3]
        if y < display_top:
            canvas.yview_moveto(y / max(1, total))
        elif y + height > display_bottom:
            canvas.yview_moveto((y + height - canvas.winfo_height() + 1) / max(1, total))

    def build_detail(self, empty_title, empty_hint):
        self.empty = tk.Frame(self.detail.body, bg=WHITE)
        icon = tk.Canvas(self.empty, bg=WHITE, width=px(self, 42), height=px(self, 42),
                         bd=0, highlightthickness=0)
        icon.pack(pady=(0, px(self, 8)))
        rounded(icon, 0, 0, px(self, 42), px(self, 42), px(self, 12), fill=WASH, outline="")
        draw_icon(icon, "detail", px(self, 10), px(self, 10), px(self, 22), ACCENT)
        tk.Label(self.empty, text=empty_title, bg=WHITE, fg=INK, font=(CHINESE, 13, "bold")).pack()
        tk.Label(self.empty, text=empty_hint, bg=WHITE, fg=MUTED, font=(CHINESE, 10),
                 justify="center", wraplength=px(self, 240)).pack(pady=(px(self, 5), 0))
        self.record = tk.Frame(self.detail.body, bg=WHITE)
        top = tk.Frame(self.record, bg=WHITE)
        top.pack(fill="x", padx=px(self, 6))
        self.origin = tk.Label(top, bg=WHITE, fg=MUTED, font=(CHINESE, 9))
        self.origin.pack(side="left")
        Button(top, "×", self.deselect, kind="ghost", tooltip="取消选择").pack(side="right")
        self.text = tk.Text(self.record, bg=WHITE, fg=INK, font=(CHINESE, 10), width=1, height=1,
                            bd=0, highlightthickness=0, padx=px(self, 7), pady=px(self, 4),
                            wrap="word", selectbackground=WASH, cursor="xterm", state="disabled")
        self.text.tag_configure("title", font=(ENGLISH, 21, "bold"), spacing3=px(self, 4))
        self.text.tag_configure("muted", foreground=MUTED, spacing3=px(self, 9))
        self.text.tag_configure("heading", font=(CHINESE, 10, "bold"), spacing1=px(self, 10), spacing3=px(self, 4))
        self.text.tag_configure("english", font=(ENGLISH, 12), spacing2=px(self, 5))
        self.text.tag_configure("answer", foreground=GOOD, background=WASH, font=(CHINESE, 10, "bold"))
        self.text.tag_configure("given", foreground=INK, background=SLOT, font=(CHINESE, 10))
        self.text.tag_configure("answer-gap", spacing3=px(self, 8))
        self.text.tag_configure("option-zh", foreground=MUTED, font=(CHINESE, 9), spacing3=px(self, 3))
        scroll = Scrollbar(self.record, self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=scroll.set)

    def show(self, key):
        if self.selected in self.buttons:
            self.buttons[self.selected].set_visual("selected", False)
        self.selected = key if key in self.rows else None
        self.persist(self.selected)
        if self.selected is None:
            self.record.pack_forget()
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
            return
        if key in self.buttons:
            self.buttons[key].set_visual("selected", True)
        _, _, origin, parts = self.rows[key]
        self.origin.configure(text=origin)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for value, tag in parts:
            self.text.insert("end", value, (tag,) if tag else ())
        self.text.configure(state="disabled")
        self.text.yview_moveto(0)
        self.empty.place_forget()
        self.record.pack(fill="both", expand=True)

    def deselect(self):
        key = self.selected
        if key is None:
            return False
        self.show(None)
        if key in self.buttons:
            self.buttons[key].focus_set()
        return True

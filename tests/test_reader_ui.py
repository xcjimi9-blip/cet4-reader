import ctypes
import math
import sqlite3
import sys
import tempfile
import time
import tkinter as tk
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import ROOT, Reader, run
from core import EXAM_NOTICE_SECONDS, EXAM_SECONDS, WORD, Preferences, find_word, load_bank
from records_view import PAGE_SIZE, RecordsView
from study_text import INLINE
from ui import Button, px


def inline_texts(pane):
    return [pane.get(*pane.tag_ranges(slot)).strip() for slot in
            sorted(pane.inline_slots, key=lambda tag: int(tag.rsplit("_", 1)[1]))]


@unittest.skipUnless(sys.platform == "win32", "Windows Tk overlay")
class ReaderUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctypes.windll.user32.SetProcessDPIAware()
        cls.bank = load_bank(ROOT / "bank.json")
        cls.articles = [article for article in cls.bank["articles"] if article["id"].startswith("2026-06-1-")]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = tk.Tk()
        self.callback_errors = []
        self.root.report_callback_exception = lambda kind, error, trace: self.callback_errors.append(error)
        self.reader = Reader(self.root, self.bank, Path(self.temp.name) / "study.sqlite3")
        self.addCleanup(self.close_reader)

    def close_reader(self):
        if self.reader.attempt is not None:
            self.reader.attempt.submit()
        self.reader.close()

    def tearDown(self):
        self.assertEqual(self.callback_errors, [])

    def event(self, widget, sequence, point, state=0):
        widget.event_generate(sequence, x=point[0], y=point[1], state=state)
        self.root.update()

    def drag(self, widget, start, *path):
        self.event(widget, "<ButtonPress-1>", start)
        for point in path:
            self.event(widget, "<Motion>", point, 0x100)
        self.event(widget, "<ButtonRelease-1>", path[-1] if path else start)

    def train(self):
        self.reader.start("training", self.articles[:1])
        self.root.update()

    def pen(self, tool="pen", size="small", whole=False):
        self.reader.ink_tool.set(tool)
        self.reader.eraser_size.set(size)
        self.reader.eraser_mode.set("whole" if whole else "partial")
        if not self.reader.pen_active:
            self.reader.set_pen(True)
        else:
            self.reader.update_ink_tools()
        self.root.update()

    def test_home_scrolls_and_starts_only_the_selected_paper(self):
        self.root.minsize(1, 1)
        self.root.geometry("900x480")
        self.root.update()

        surface = self.reader.host.winfo_children()[0].winfo_children()[0]
        canvas = next(child for child in surface.winfo_children() if type(child) is tk.Canvas)
        cards = canvas.winfo_children()[0].winfo_children()
        headings = [card.body.winfo_children()[0].winfo_children() for card in cards]
        self.assertEqual([label.cget("text") for label, _ in headings], [
            "2026 年 6 月 · 第 1 套", "2026 年 6 月 · 第 2 套", "2026 年 6 月 · 第 3 套",
            "2025 年 12 月 · 第 1 套", "2025 年 12 月 · 第 2 套",
        ])
        self.assertLess(canvas.yview()[1], 1)
        headings[0][1].event_generate("<MouseWheel>", delta=-120)
        self.root.update()
        self.assertGreater(canvas.yview()[0], 0)

        last_exam = headings[-1][1]
        last_exam.event_generate("<FocusIn>")
        self.root.update()
        self.assertLessEqual(last_exam.winfo_rooty() + last_exam.winfo_height(),
                             canvas.winfo_rooty() + canvas.winfo_height())
        last_exam.invoke()
        self.root.update()
        self.assertEqual([article["id"] for article in self.reader.attempt.articles],
                         ["2025-12-2-careful1", "2025-12-2-careful2"])
        self.assertEqual(len(self.reader.attempt.results()), 10)
        self.assertFalse(self.reader.attempt.aids_open)

    def test_startup_reports_an_unavailable_records_directory(self):
        invalid = Path(self.temp.name) / "not-a-directory"
        invalid.touch()
        with patch.object(sys, "argv", ["app.py", "--data-dir", str(invalid)]), \
                patch("app.tk.Tk") as make_root, patch("app.messagebox.showerror") as error, \
                self.assertLogs("app", level="ERROR"):
            self.assertEqual(run(), 1)
        self.assertEqual(error.call_args.args[0], "无法启动 CET-4 Reader")
        self.assertIn(str(invalid), error.call_args.args[1])
        make_root.return_value.destroy.assert_called_once()
        make_root.return_value.mainloop.assert_not_called()

    def test_exam_timeout_retains_the_review_and_retries_a_failed_write_once(self):
        reader = self.reader
        reader.start("exam", self.articles)
        self.root.update()
        self.assertFalse(reader.clock_pill.winfo_manager())
        article = self.articles[0]
        question = article["questions"][0]
        reader.record_answer((article["id"], question["no"]), question["answer"])
        reader.records.db.execute("PRAGMA busy_timeout = 0")
        with closing(sqlite3.connect(Path(self.temp.name) / "study.sqlite3")) as writer:
            writer.execute("BEGIN IMMEDIATE")
            try:
                reader.attempt.started = time.monotonic() - EXAM_SECONDS
                self.root.after_cancel(reader.clock_timer)
                with patch("app.messagebox.showerror") as error, self.assertLogs("app", level="ERROR"):
                    reader.tick()
                self.assertIn("占用", error.call_args.args[1])
                self.assertFalse(reader.clock_pill.winfo_manager())
                self.assertNotIn("总用时", reader.score_label.cget("text"))
                self.assertTrue(reader.attempt.aids_open)
                self.assertTrue(reader.submission_pending)
                self.assertEqual(reader.submit_button.title, "重试保存")
                self.assertEqual(reader.records.mistakes(), [])
                self.assertEqual(reader.records.best_results(), {})
                with patch("app.messagebox.askyesno", return_value=False) as confirmation:
                    reader.navigate("home")
                    self.assertIn("错题记录", confirmation.call_args.args[0])
                self.assertIsNotNone(reader.attempt)
            finally:
                writer.rollback()

        reader.submit_button.invoke()
        self.assertFalse(reader.submission_pending)
        self.assertFalse(reader.submit_button.winfo_manager())
        self.assertIn("1/10", reader.score_label.cget("text"))
        self.assertEqual(reader.records.best_results()["exam", "2026-06-1"], (1, 10, EXAM_SECONDS))
        records = reader.records.mistakes()
        self.assertEqual(len(records), 9)
        self.assertTrue(all(count == 1 for _, _, _, count in records))
        reader.submit()
        self.assertEqual(reader.records.mistakes(), records)

    def test_failed_marker_write_restores_the_previous_marks(self):
        self.train()
        left = self.reader.article
        sentence = left.segments[1]
        ranges = list(left.intersections(sentence.start, sentence.end))
        self.reader.change_markers(left, ranges, "add")
        original = left.tag_ranges("marker")
        with patch.object(self.reader.records, "save_highlights", side_effect=sqlite3.OperationalError), \
                patch("app.messagebox.showerror") as error, self.assertLogs("app", level="ERROR"):
            self.reader.change_markers(left, ranges, "remove")
        error.assert_called_once()
        self.assertEqual(left.tag_ranges("marker"), original)

    def test_translation_is_shown_even_when_saving_the_word_fails(self):
        self.train()
        reader = self.reader
        pane = reader.article
        sentence = pane.segments[1]
        pane.tag_add("sel", sentence.start, f"{sentence.start}+2c")
        with patch.object(reader.translations, "submit") as submit, patch.dict(reader.bank, dictionary={}):
            reader.request_translation(pane)
        saved = submit.call_args.args[2]
        self.assertEqual(inline_texts(pane), ["正在离线翻译…"])
        reader.translations.results.put((reader.token, "示例", saved))
        self.root.after_cancel(reader.translation_timer)
        with patch.object(reader.records, "remember", side_effect=sqlite3.OperationalError), \
                self.assertLogs("app", level="ERROR"):
            reader.receive_translations()
        self.assertIsNone(reader.translation_waiting)
        self.assertEqual(inline_texts(pane), ["示例（单词本保存失败）"])

    def test_settings_save_and_apply_to_training_fonts_and_timers(self):
        reader = self.reader

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        reader.settings_button.invoke()
        self.root.update()
        controls = list(descendants(reader.host))
        for name in ("不计时", "Arial", "大"):
            next(w for w in controls if isinstance(w, tk.Radiobutton) and w.cget("text") == name).invoke()
        next(w for w in controls if isinstance(w, Button) and w.title == "保存设置").invoke()
        self.assertEqual(reader.records.preferences(), Preferences("off", "Arial", "large"))
        reader.start("training", self.articles[:1])
        self.root.update()
        self.assertEqual(self.root.tk.splitlist(reader.article.cget("font")), ("Arial", str(-px(reader.article, 20))))
        self.assertEqual(self.root.tk.splitlist(reader.question_view.cget("font")), ("Arial", "14"))
        self.assertFalse(reader.clock_pill.winfo_manager())
        reader.submit()
        self.assertIn("未计时", reader.score_label.cget("text"))
        reader.navigation.invoke("home")
        self.assertIn("已做 · 最佳 0/5 · 未计时", [
            w.cget("text") for w in descendants(reader.host) if isinstance(w, tk.Label)])

        for mode, timer, visible in (("training", "summary", False), ("training", "live", True),
                                     ("exam", "live", False)):
            reader.preferences = Preferences(timer)
            reader.start(mode, self.articles[:1] if mode == "training" else self.articles)
            reader.attempt.started = time.monotonic() - 12.1
            reader.update_clock()
            self.assertEqual(bool(reader.clock_pill.winfo_manager()), visible)
            if visible:
                self.assertEqual(reader.clock.cget("text"), "00:12")
            reader.submit()
            self.assertIn("总用时 00:12", reader.score_label.cget("text"))

    def test_context_translation_appears_per_sentence_and_replaces_the_previous_selection(self):
        self.train()
        reader = self.reader
        pane = reader.article
        first, second = pane.segments[1:3]
        original = pane.get("1.0", "end")
        pane.tag_add("sel", first.start, second.end)
        x, y, _, _ = pane.bbox(first.start)
        with patch.object(pane.marker_menu, "tk_popup"):
            reader.selection_menu(SimpleNamespace(widget=pane, x=x, y=y, x_root=x, y_root=y))
        self.assertEqual(pane.marker_menu.entrycget(0, "label"), "翻译")
        pane.marker_menu.invoke(0)
        self.assertEqual(inline_texts(pane), [first.chinese])
        self.assertIsNotNone(reader.translation_job)
        self.root.after_cancel(reader.translation_job)
        reader.advance_translation()
        self.assertEqual(inline_texts(pane), [first.chinese, second.chinese])
        self.assertEqual(pane.source_text(first.start, second.end), first.english + " " + second.english)
        self.assertEqual(pane.get(first.end, f"{first.end}+1indices"), "\n")

        question = reader.question_view
        stem = question.segments[0]
        question.tag_add("sel", stem.start, stem.end)
        reader.request_translation(question)
        self.assertEqual(inline_texts(question), [stem.chinese])
        self.assertEqual(pane.get("1.0", "end"), original)
        reader.reveal((reader.current_article()["id"], reader.current_article()["questions"][0]["no"]))
        self.assertEqual(inline_texts(question), [stem.chinese])

    def test_late_translation_does_not_appear_after_switching_articles(self):
        reader = self.reader
        reader.start("exam", self.articles)
        reader.submit()
        pane = reader.article
        sentence = pane.segments[1]
        pane.tag_add("sel", sentence.start, f"{sentence.start}+12indices")
        with patch.object(reader.translations, "submit") as work:
            reader.request_translation(pane)
        token, _, saved = work.call_args.args
        self.assertEqual(inline_texts(pane), ["正在离线翻译…"])
        reader.switch_article(1)
        reader.translations.results.put((token, "旧文章译文", saved))
        self.root.after_cancel(reader.translation_timer)
        reader.receive_translations()
        self.assertEqual(inline_texts(pane), [])
        self.assertIsNone(reader.translation_pane)

    def test_exam_notice_appears_once_for_three_seconds_and_keeps_exam_aids_locked(self):
        reader = self.reader
        reader.start("exam", self.articles)
        self.root.after_cancel(reader.clock_timer)
        reader.attempt.started = time.monotonic() - (EXAM_SECONDS - EXAM_NOTICE_SECONDS - 0.2)
        reader.tick()
        self.assertFalse(reader.notice.winfo_manager())
        self.root.after_cancel(reader.clock_timer)
        reader.attempt.started -= 0.4
        reader.tick()
        self.root.update()
        self.assertTrue(reader.notice.winfo_ismapped())
        self.assertFalse(reader.clock_pill.winfo_manager())
        self.assertFalse(reader.quick_button.winfo_manager())
        reader.switch_article(1)
        elapsed = tk.BooleanVar(self.root, False)
        self.root.after(3100, elapsed.set, True)
        self.root.wait_variable(elapsed)
        self.assertFalse(reader.notice.winfo_manager())
        self.assertIsNone(reader.notice_job)
        self.assertFalse(reader.attempt.aids_open)
        reader.submit()
        self.assertTrue(reader.quick_button.winfo_manager())

    def test_instant_lookup_on_option_text_does_not_answer_and_marks_a_saved_word(self):
        self.train()
        reader = self.reader
        reader.quick_button.invoke()
        self.assertTrue(reader.records.preferences().quick_lookup)
        pane = reader.question_view
        segment = next(part for part in pane.segments if part.key.endswith(":A"))
        match = next(match for match in WORD.finditer(segment.english)
                     if find_word(reader.bank["dictionary"], match.group())[1])
        word, meaning = find_word(reader.bank["dictionary"], match.group())
        position = pane.index(f"{segment.start}+{match.start()}c")
        pane.see(position)
        self.root.update()
        x, y, width, height = pane.bbox(position)
        point = x + width // 2, y + height // 2
        for event, when in (("<ButtonPress-1>", 1000), ("<ButtonRelease-1>", 1050),
                            ("<ButtonPress-1>", 1150), ("<ButtonRelease-1>", 1200)):
            pane.event_generate(event, x=point[0], y=point[1], time=when)
            self.root.update()
        self.assertIsNotNone(reader.lookup_window)
        self.assertIn(reader.lookup_window.meaning.cget("text"), meaning)
        self.assertFalse(reader.attempt.answers)
        self.assertIsNone(pane.options.pending)
        self.assertIs(reader.records.word_focus(word), False)
        reader.lookup_window.star.invoke()
        self.assertIs(reader.records.word_focus(word), True)
        reader.escape_pen(None)
        self.assertIsNone(reader.lookup_window)

    def test_word_search_filters_all_pages_and_self_test_hides_both_previews(self):
        for i in range(PAGE_SIZE + 1):
            word = f"word{i:03}"
            self.reader.records.remember(word, word, f"释义 {i}", "The original sentence.", "训练来源")
        self.reader.navigate("vocabulary")
        self.root.update()
        surface = self.reader.host.winfo_children()[0].winfo_children()[0]
        view = next(child for child in surface.winfo_children() if isinstance(child, RecordsView))
        query = f"word{PAGE_SIZE:03}"
        view.search_value.set(query)
        self.assertEqual(list(view.buttons), [query])
        view.buttons[query].invoke()
        self.assertIn(f"释义 {PAGE_SIZE}", view.text.get("1.0", "end"))
        view.quiz_button.invoke()
        self.assertNotIn("释义", view.buttons[query].subtext)
        self.assertNotIn("释义", view.text.get("1.0", "end"))
        view.reveal_button.invoke()
        self.assertIn(f"释义 {PAGE_SIZE}", view.text.get("1.0", "end"))
        view.star.invoke()
        self.assertIn(query, self.reader.records.focused_words())

    def test_inline_split_preserves_highlight_and_ink_source_offsets(self):
        self.train()
        pane = self.reader.article
        sentence = max(pane.segments, key=lambda item: len(item.english))
        self.assertGreater(len(sentence.english), 35)
        anchor = pane.pin(f"{sentence.start}+18indices")
        pane.insert_inline(anchor, "行内译文")
        marker_ranges = list(pane.intersections(f"{sentence.start}+12indices",
                                               pane.source_index(sentence.start, sentence.end, 24, "indices")))
        self.reader.change_markers(pane, marker_ranges, "add")
        article, name = self.reader.marker_location(pane)
        self.assertEqual(self.reader.records.highlights(article, name)[sentence.key], [[12, 24]])
        start, end, _ = pane.ink.blocks[sentence.key]
        source = pane.source_index(start, end, 20, "indices")
        self.assertEqual(pane.get(source, f"{source}+1indices"), sentence.english[20])
        pane.clear_inline()
        self.assertEqual(pane.get(f"{sentence.start}+20indices", f"{sentence.start}+21indices"), sentence.english[20])

    def test_long_vocabulary_list_only_builds_the_visible_page(self):
        count = 2 * PAGE_SIZE + 1
        for i in range(count):
            word = f"word{i:03}"
            self.reader.records.remember(word, word, "释义", "语境", "来源")

        def open_vocabulary():
            self.reader.navigate("vocabulary")
            self.root.update()
            surface = self.reader.host.winfo_children()[0].winfo_children()[0]
            return next(child for child in surface.winfo_children() if isinstance(child, RecordsView))

        view = open_vocabulary()
        self.assertEqual(len(view.buttons), PAGE_SIZE)
        view.next.invoke()
        view.next.invoke()
        last = f"word{count - 1:03}"
        self.assertEqual(list(view.buttons), [last])
        self.assertTrue(view.next.instate(["disabled"]))
        view.buttons[last].invoke()
        self.reader.navigate("home")
        view = open_vocabulary()
        self.assertEqual(view.selected, last)
        self.assertTrue(view.buttons[last].selected)
        view.previous.invoke()
        self.assertTrue(view.deselect())

    def test_overlay_origin_geometry_and_existing_stroke_cache(self):
        self.train()
        left, right = self.reader.article, self.reader.question_view
        original_pane_size = left.winfo_height(), right.winfo_height()
        self.pen()
        self.assertEqual((left.winfo_height(), right.winfo_height()), original_pane_size)
        for text in (left, right):
            text.yview_scroll(125, "pixels")
            self.root.update()
            self.assertGreater(text.yview()[0], 0)
            ink = text.ink
            self.assertEqual((ink.canvas.winfo_rootx(), ink.canvas.winfo_rooty()),
                             (text.winfo_rootx(), text.winfo_rooty()))
            start = (145, 161)
            self.drag(text, start, (205, 162), (250, 218))
            self.assertLess(math.dist(ink.project(ink.strokes[-1].paths[0][0]), start), 0.04)
            self.assertEqual(text.cget("cursor"), "none")
            dot = ink.canvas.coords(ink.tip)
            self.assertEqual(((dot[0] + dot[2]) / 2, (dot[1] + dot[3]) / 2), (250, 218))
            static = ink.canvas.find_withtag(f"stroke-{ink.strokes[-1].id}")
            self.event(text, "<ButtonPress-1>", (70, 245))
            self.event(text, "<Motion>", (145, 260), 0x100)
            self.assertEqual(ink.canvas.find_withtag(f"stroke-{ink.strokes[-1].id}"), static)
            self.event(text, "<ButtonRelease-1>", (145, 260))

    def test_small_eraser_only_removes_ink_in_all_directions(self):
        self.train()
        for widget in (self.reader.article, self.reader.question_view):
            self.pen()
            self.drag(widget, (75, 200), (360, 200))
            saved = list(self.reader.ink_strokes)
            self.pen("eraser")
            self.drag(widget, (335, 270), (115, 270))
            self.assertEqual(self.reader.ink_strokes, saved)
            for start, end in (((300, 200), (135, 200)), ((135, 200), (300, 200)),
                               ((215, 240), (215, 156)), ((250, 240), (180, 156))):
                count = len(self.reader.ink_history)
                self.drag(widget, start, end)
                self.assertNotEqual(self.reader.ink_strokes, saved)
                self.assertEqual([s.id for s in self.reader.ink_strokes], [s.id for s in saved])
                self.assertEqual(len(self.reader.ink_history), count + 1)
                self.assertFalse(widget.ink.draft)
                self.assertFalse(widget.ink.canvas.find_withtag("draft"))
                self.reader.undo_stroke()
                self.root.update()
                self.assertEqual(self.reader.ink_strokes, saved)
            for size, diameter in (("small", 18), ("medium", 42), ("large", 96)):
                self.pen("eraser", size)
                self.event(widget, "<Motion>", (160, 170))
                x1, y1, x2, y2 = widget.ink.canvas.coords(widget.ink.ring)
                self.assertAlmostEqual((x1 + x2) / 2, 160)
                self.assertAlmostEqual((y1 + y2) / 2, 170)
                self.assertAlmostEqual((x2 - x1) / widget.ink.scale, diameter)
            self.pen("eraser", "small", whole=True)
            self.drag(widget, (300, 200), (135, 200))
            self.assertEqual(self.reader.ink_strokes, saved[:-1])
            self.reader.undo_stroke()
            self.root.update()

    def test_answer_row_selects_without_consuming_text_selection(self):
        self.train()
        text = self.reader.question_view
        row = next(iter(text.options.rows.values()))
        segment = next(item for item in text.segments if item.key.endswith(":A"))
        x, y, _, height = text.bbox(segment.start)
        self.drag(text, (x + 2, y + height // 2))
        self.assertTrue(row.selected)
        self.assertEqual(self.reader.attempt.answers[row.key], "A")
        self.reader.attempt.answers.clear()
        end_x, _, _, _ = text.bbox(f"{segment.start}+8c")
        self.drag(text, (x + 1, y + height // 2), (end_x, y + height // 2))
        self.assertTrue(text.selected())
        self.assertFalse(self.reader.attempt.answers)
        self.assertEqual(text.count(row.text_index, segment.start, "indices"), (3,))
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", segment.start, segment.end)
        self.reader.select_widget(text)
        self.reader.request_translation(text)
        self.assertEqual(inline_texts(text), [segment.chinese])
        self.reader.clear_translation()
        self.assertFalse(text.tag_ranges(INLINE))
        self.pen()
        badge = row.badge
        self.drag(badge, (10, 10))
        self.assertFalse(self.reader.attempt.answers)
        self.assertEqual(self.reader.ink_strokes[-1].pane, "questions")

    def test_record_views_show_empty_detail_and_keep_selection_per_page(self):
        self.reader.records.remember("focus", "focus", "专注", "Focus on the passage.", "训练")
        self.train()
        self.reader.submit()
        for page, search in (("mistakes", "原文依据"), ("vocabulary", "Focus on the passage.")):
            self.reader.navigate(page)
            self.root.update()
            surface = self.reader.host.winfo_children()[0].winfo_children()[0]
            view = next(child for child in surface.winfo_children() if isinstance(child, RecordsView))
            self.assertTrue(view.empty.winfo_ismapped())
            self.assertGreater(view.detail.winfo_rootx(), view.list_card.winfo_rootx())
            key, button = next(iter(view.buttons.items()))
            button.invoke()
            self.root.update()
            self.assertTrue(view.text.winfo_ismapped())
            self.assertIn(search, view.text.get("1.0", "end"))
            self.assertEqual(self.reader.record_selection[page], key)
            self.assertTrue(view.deselect())
            self.root.update()
            self.assertTrue(view.empty.winfo_ismapped())


if __name__ == "__main__":
    unittest.main()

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
from unittest.mock import patch

from app import ROOT, Reader, run
from core import EXAM_SECONDS, load_bank
from records_view import PAGE_SIZE, RecordsView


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
            "2026 年 6 月第 1 套", "2026 年 6 月第 2 套", "2026 年 6 月第 3 套",
            "2025 年 12 月第 1 套", "2025 年 12 月第 2 套",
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
                self.assertEqual(reader.clock.cget("text"), "00:00")
                self.assertTrue(reader.attempt.aids_open)
                self.assertTrue(reader.submission_pending)
                self.assertEqual(reader.submit_button.title, "重试保存")
                self.assertEqual(reader.records.mistakes(), [])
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
        reader.translating = True
        reader.refresh_translate_button()
        saved = ("example", "Example", "Example sentence.", "来源")
        reader.translations.results.put((reader.token, "示例", saved))
        self.root.after_cancel(reader.translation_timer)
        with patch.object(reader.records, "remember", side_effect=sqlite3.OperationalError), \
                self.assertLogs("app", level="ERROR"):
            reader.receive_translations()
        self.assertTrue(reader.translate_button.instate(["!disabled"]))
        self.assertIn("单词本保存失败", reader.aid_status.cget("text"))
        self.assertEqual(reader.aid_result.get("1.0", "end-1c"), "Example  示例")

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
        self.assertFalse(self.reader.aid_frame.winfo_manager())
        self.reader.translate_button.invoke()
        self.assertEqual(self.reader.aid_result.get("1.0", "end-1c"), segment.chinese)
        self.assertTrue(self.reader.aid_frame.winfo_manager())
        self.reader.aid_toggle.invoke()
        self.assertFalse(self.reader.aid_frame.winfo_manager())
        self.reader.aid_toggle.invoke()
        self.assertTrue(self.reader.aid_frame.winfo_manager())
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

import ctypes
import math
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from app import ROOT, Reader
from core import load_bank
from records_view import RecordsView


@unittest.skipUnless(sys.platform == "win32", "Windows Tk overlay")
class ReaderUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctypes.windll.user32.SetProcessDPIAware()
        cls.bank = load_bank(ROOT / "bank.json")
        cls.articles = [article for article in cls.bank["articles"] if article["set"] == 1]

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

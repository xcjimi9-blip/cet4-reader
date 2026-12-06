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

from app import ICON_PATH, ROOT, Reader, run
from core import EXAM_NOTICE_SECONDS, EXAM_SECONDS, VERSION, WORD, Preferences, find_word, load_bank
from ink import pen_display_color
from records_view import PAGE_SIZE, RecordsView
from study_text import INLINE
import ui
from ui import AlertDialog, Button, SegmentedControl, Slider, Switch, ensure_app_icon, px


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
            "2025 年 12 月 · 第 1 套", "2025 年 12 月 · 第 2 套", "2025 年 12 月 · 第 3 套",
            "2025 年 6 月 · 第 1 套", "2025 年 6 月 · 第 2 套", "2025 年 6 月 · 第 3 套",
            "2024 年 12 月 · 第 1 套", "2024 年 12 月 · 第 2 套", "2024 年 12 月 · 第 3 套",
            "2024 年 6 月 · 第 1 套", "2024 年 6 月 · 第 2 套", "2024 年 6 月 · 第 3 套",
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
                         ["2024-06-3-careful1", "2024-06-3-careful2"])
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
                with patch("app.show_alert") as error, self.assertLogs("app", level="ERROR"):
                    reader.tick()
                self.assertIn("占用", error.call_args.args[2])
                self.assertFalse(reader.clock_pill.winfo_manager())
                self.assertNotIn("总用时", reader.score_label.cget("text"))
                self.assertTrue(reader.attempt.aids_open)
                self.assertTrue(reader.submission_pending)
                self.assertEqual(reader.submit_button.title, "重试保存")
                self.assertEqual(reader.records.mistakes(), [])
                self.assertEqual(reader.records.best_results(), {})
                with patch("app.ask_confirm", return_value=False) as confirmation:
                    reader.navigate("home")
                    self.assertIn("错题记录", confirmation.call_args.args[1])
                    self.assertEqual(confirmation.call_args.kwargs["confirm_text"], "离开并放弃")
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
                patch("app.show_alert") as error, self.assertLogs("app", level="ERROR"):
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
        self.assertFalse(any(isinstance(w, (tk.Radiobutton, tk.Scale)) for w in controls))
        self.assertFalse(any(isinstance(w, Button) and w.title == "保存设置" for w in controls))
        reader.timer_control.invoke("off")
        reader.family_control.invoke("Arial")
        sliders = [w for w in controls if isinstance(w, Slider)]
        self.assertEqual([slider.get() for slider in sliders], [13.5, 12, 11])
        for slider, points in zip(sliders, (22.5, 21, 19.5)):
            slider.set(points)
        sliders[0].focus_force()
        self.root.update()
        sliders[0].event_generate("<Left>")
        self.root.update()
        self.assertEqual(sliders[0].get(), 22)
        sliders[0].event_generate("<Right>")
        self.root.update()
        self.assertEqual(sliders[0].get(), 22.5)
        self.assertTrue(any(isinstance(w, tk.Label) and w.cget("text") == "19.5 pt" for w in controls))
        self.assertTrue(any(isinstance(w, tk.Label) and w.cget("text") == "已自动保存" for w in controls))
        self.assertTrue(any(isinstance(w, tk.Label) and f"版本 {VERSION}" in w.cget("text") for w in controls))
        self.assertEqual(reader.records.preferences(), Preferences("off", "Arial", font_sizes=(22.5, 21, 19.5)))
        reader.start("training", self.articles[:1])
        self.root.update()
        self.assertEqual(self.root.tk.splitlist(reader.article.cget("font")), ("Arial", str(-px(reader.article, 30))))
        self.assertEqual(self.root.tk.splitlist(reader.question_view.cget("font")), ("Arial", "21"))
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
        reader.selection_menu(SimpleNamespace(widget=pane, x=x, y=y, x_root=x, y_root=y))
        menu = reader.context_menu
        self.assertEqual(menu.items[0].cget("text"), "翻译")
        menu.items[0].invoke()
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

    def test_blank_click_closes_pending_translation_but_answer_and_selection_do_not(self):
        self.train()
        reader, article = self.reader, self.reader.article
        segment = article.segments[2]
        article.see(segment.start)
        self.root.update()
        article.tag_add("sel", segment.start, f"{segment.start}+5c")
        with patch.object(reader.translations, "submit") as submit, patch.dict(reader.bank, dictionary={}):
            reader.request_translation(article)
        token, _, saved = submit.call_args.args
        self.assertIs(reader.translation_pane, article)
        pane = reader.question_view
        option = next(segment for segment in pane.segments if segment.key.endswith(":A"))
        x, y, _, height = pane.bbox(option.start)
        self.drag(pane, (x + 1, y + height // 2))
        self.assertTrue(reader.attempt.answers)
        self.assertIs(reader.translation_pane, article)
        x2, _, _, _ = pane.bbox(f"{option.start}+6c")
        self.drag(pane, (x + 1, y + height // 2), (x2, y + height // 2))
        self.assertTrue(pane.selected())
        self.assertIs(reader.translation_pane, article)
        self.drag(article, (2, 2))
        self.assertIsNone(reader.translation_pane)
        reader.translations.results.put((token, "晚到的译文", saved))
        self.root.after_cancel(reader.translation_timer)
        reader.receive_translations()
        self.assertFalse(article.tag_ranges(INLINE))

    def test_keyboard_context_menu_focus_activation_and_mode_rules(self):
        reader = self.reader
        reader.start("exam", self.articles)
        self.root.update()
        pane = reader.article
        segment = pane.segments[1]
        pane.tag_add("sel", segment.start, segment.end)
        pane.focus_force()
        self.root.update()
        pane.event_generate("<Shift-F10>")
        self.root.update()
        menu = reader.context_menu
        self.assertEqual([item.cget("text") for item in menu.items], ["荧光标记"])
        menu.items[0].event_generate("<Return>")
        self.root.update()
        self.assertFalse(menu.winfo_exists())
        self.assertTrue(pane.tag_ranges("marker"))
        reader.submit()
        pane.tag_add("sel", segment.start, segment.end)
        pane.event_generate("<Shift-F10>")
        self.root.update()
        menu = reader.context_menu
        self.assertEqual(self.root.focus_get(), menu.items[0])
        self.assertEqual(menu.items[0].cget("text"), "翻译")
        menu.items[0].event_generate("<Down>")
        self.root.update()
        self.assertEqual(self.root.focus_get(), menu.items[1])
        menu.items[1].event_generate("<Escape>")
        self.root.update()
        self.assertFalse(menu.winfo_exists())
        self.assertEqual(self.root.focus_get(), pane)

    def test_right_drag_marks_text_in_both_panes_and_right_click_still_opens_menu(self):
        self.train()
        reader = self.reader
        panes = ((reader.article, "article", reader.article.segments[1]),
                 (reader.question_view, "questions", reader.question_view.segments[0]))
        for pane, side, segment in panes:
            x, y, _, height = pane.bbox(segment.start)
            x2, y2, _, height2 = pane.bbox(f"{segment.start}+9c")
            first, last = (x, y + height // 2), (x2, y2 + height2 // 2)
            start, end = (first, last) if side == "article" else (last, first)
            self.event(pane, "<ButtonPress-3>", start)
            self.event(pane, "<B3-Motion>", end, state=0x400)
            self.assertTrue(pane.selected())
            self.event(pane, "<ButtonRelease-3>", end)
            self.assertFalse(reader.context_menu is not None and reader.context_menu.winfo_exists())
            self.assertEqual(reader.records.highlights(reader.current_article()["id"], side)[segment.key], [[0, 9]])
            self.assertFalse(pane.tag_ranges("sel"))
            self.event(pane, "<ButtonPress-3>", first)
            self.event(pane, "<ButtonRelease-3>", first)
            menu = reader.context_menu
            self.assertEqual([item.cget("text") for item in menu.items], ["取消荧光标记"])
            menu.items[0].invoke()
            self.assertFalse(pane.tag_ranges("marker"))
        self.assertFalse(reader.attempt.answers)

    def test_narrow_maximum_fonts_preserve_scroll_and_return_to_the_question(self):
        reader = self.reader
        reader.preferences = Preferences(font_sizes=(22.5, 21, 19.5))
        self.train()
        width, height = self.root.minsize()
        self.root.geometry(f"{width}x{height}")
        self.root.update()
        resized = tk.BooleanVar(value=False)
        self.root.after(100, resized.set, True)
        self.root.wait_variable(resized)
        self.root.update()
        self.assertTrue(reader.narrow)
        article, questions = reader.article, reader.question_view
        with patch("study_text.animations_enabled", return_value=False):
            article.yview_moveto(0.23)
            self.root.update()
            article_position = article.scroll_position()
            reader.show_reading_pane("questions")
            questions.yview_moveto(0.35)
            self.root.update()
            question_position = questions.scroll_position()
            reader.show_reading_pane("article")
            self.root.update()
            self.assertEqual(article.scroll_position(), article_position)
            self.pen()
            self.drag(article, (px(article, 40), px(article, 150)), (px(article, 100), px(article, 155)))
            self.assertEqual(reader.ink_strokes[-1].pane, "article")
            reader.set_pen(False)
            reader.show_reading_pane("questions")
            self.root.update()
            self.assertEqual(questions.scroll_position(), question_position)
            reader.submit()
            question = reader.current_article()["questions"][1]
            questions.yview(questions.ink_starts[f"{question['no']}:explanation"])
            self.root.update()
            question_position = questions.scroll_position()
            reader.highlight(question["evidence"], question["no"])
            self.root.update()
            self.assertTrue(article.winfo_viewable())
            self.assertEqual(reader.evidence_label.cget("text"), f"第 {question['no']} 题依据")
            self.assertTrue(article.tag_ranges("evidence"))
            self.assertEqual(reader.ink_strokes[-1].pane, "article")
            self.assertIsNone(article.scroll_animation.job)
            reader.return_to_question.invoke()
            self.root.update()
            self.assertTrue(questions.winfo_viewable())
            self.assertEqual(questions.scroll_position(), question_position)
            self.assertTrue(reader.question_jumps[reader.current_question].current)

    def test_split_divider_tracks_live_and_reflows_both_panes(self):
        self.train()
        panes = self.reader.panes
        divider = panes.divider
        original, _ = panes.sash_coord(0)
        x = divider.winfo_rootx() + 2
        panes.grab(SimpleNamespace(x_root=x))
        panes.drag(SimpleNamespace(x_root=x + px(panes, 40)))
        self.root.update()
        self.assertEqual(panes.sash_coord(0)[0], original + px(panes, 40))
        self.assertGreater(divider.winfo_x(), original)
        panes.release(SimpleNamespace(x=2, x_root=x + px(panes, 40)))
        self.root.update()
        self.assertEqual(panes.sash_coord(0)[0], original + px(panes, 40))

    def test_question_and_option_keyboard_focus_and_answer_status(self):
        self.train()
        reader = self.reader
        key = next(iter(reader.question_jumps))
        button = reader.question_jumps[key]
        button.focus_force()
        self.root.update()
        button.event_generate("<Down>")
        self.root.update()
        row = next(iter(reader.question_view.options.rows.values()))
        self.assertEqual(self.root.focus_get(), row.badge)
        self.assertIn("选项 A，未选中", row.badge.accessible_name)
        row.badge.event_generate("<space>")
        self.root.update()
        self.assertEqual(reader.attempt.answers[key], "A")
        self.assertIn("选项 A，已选中", row.badge.accessible_name)
        self.assertIn("已作答，当前题", button.accessible_name)
        self.assertIn(str(key[1]), [button.itemcget(i, "text") for i in button.find_all() if button.type(i) == "text"])

    def test_review_question_numbers_and_option_letters_stay_clean(self):
        self.train()
        reader = self.reader
        article = reader.current_article()
        correct, wrong, unanswered = article["questions"][:3]
        keys = [(article["id"], question["no"]) for question in (correct, wrong, unanswered)]
        reader.record_answer(keys[0], correct["answer"])
        reader.record_answer(keys[1], next(letter for letter in "ABCD" if letter != wrong["answer"]))

        def texts(button):
            return [button.itemcget(item, "text") for item in button.find_all() if button.type(item) == "text"]

        self.assertEqual(texts(reader.question_jumps[keys[1]]), [str(wrong["no"])])
        self.assertTrue(reader.question_jumps[keys[1]].find_withtag("question-indicator"))
        reader.submit()
        self.root.update()
        for key, status in zip(keys, ("答对", "答错", "未作答")):
            button = reader.question_jumps[key]
            self.assertEqual(texts(button), [str(key[1])])
            self.assertTrue(button.find_withtag("question-indicator"))
            self.assertIn(status, button.accessible_name)
        # Option badges retain A/B/C/D after submission while row canvas shows check/cross.
        badge_letters = [
            row.badge.itemcget(item, "text")
            for row in list(reader.question_view.options.rows.values())[:4]
            for item in row.badge.find_all() if row.badge.type(item) == "text"
        ]
        self.assertEqual(badge_letters, ["A", "B", "C", "D"])
        canvas = reader.question_view.options.canvas
        result_marks = {canvas.itemcget(i, "text") for i in canvas.find_withtag("option-result")}
        self.assertEqual(result_marks, {"✓", "✕"})
        reader.toggle_wrong()
        self.assertNotIn(keys[0], reader.question_jumps)
        self.assertTrue(all(key in reader.question_jumps for key in keys[1:]))

    def test_scrolling_and_dock_motion_can_be_interrupted(self):
        self.train()
        reader, pane = self.reader, self.reader.article
        with patch("study_text.animations_enabled", return_value=True), patch("ui.animations_enabled", return_value=True):
            pane.yview_moveto(0.35)
            self.root.update()
            pane.wheel(SimpleNamespace(delta=-120))
            self.assertIsNotNone(pane.scroll_animation.job)
            position = pane.yview()[0]
            pane.wheel(SimpleNamespace(delta=120))
            self.assertLess(pane.scroll_target, position)
            pane.event_generate("<ButtonPress-1>", x=3, y=3)
            self.assertIsNone(pane.scroll_animation.job)
            pane.event_generate("<ButtonRelease-1>", x=3, y=3)
            pane.jump(pane.segments[-1].start)
            thumb = next(widget for widget in pane.master.winfo_children() if type(widget).__name__ == "Scrollbar")
            thumb.press(SimpleNamespace(y=thumb.thumb()[0] + 1))
            self.assertIsNone(pane.scroll_animation.job)

            reader.set_pen(True)
            step_done = tk.BooleanVar(value=False)
            self.root.after(40, step_done.set, True)
            self.root.wait_variable(step_done)
            opacity, rise = reader.dock_opacity, reader.dock_rise
            self.assertGreater(opacity, 0)
            self.assertLess(opacity, 255)
            reader.set_pen(False)
            self.assertLessEqual(abs(reader.dock_opacity - opacity), 2)
            self.assertEqual(reader.dock_rise, rise)
            reader.set_pen(True)
            self.assertLessEqual(abs(reader.dock_opacity - opacity), 2)
        with patch("ui.animations_enabled", return_value=False):
            reader.set_pen(False)
            self.assertIsNone(reader.dock_animation.job)
            self.assertFalse(reader.pen_bar.winfo_manager())

    def test_reading_scroll_retargets_the_spring_and_honors_reduced_motion(self):
        self.reader.start("training", self.articles)
        self.root.update()
        pane = self.reader.article
        animation = pane.scroll_animation
        down, up = SimpleNamespace(delta=-120), SimpleNamespace(delta=240)
        pane.yview_moveto(0.35)
        self.root.update()
        with patch("study_text.animations_enabled", return_value=True), patch("ui.animations_enabled", return_value=True):
            pane.wheel(down)
            first_target = pane.scroll_target
            self.assertGreater(animation.spring_velocity, 0)
            with patch.object(animation, "cancel", wraps=animation.cancel) as cancel, \
                    patch.object(animation, "play_spring", wraps=animation.play_spring) as play:
                pane.wheel(down)
                cancel.assert_not_called()
                self.assertGreater(pane.scroll_target, first_target)
                self.assertEqual(play.call_args.kwargs, {"damping": 1.0, "response": 0.26})
                before_reversal = pane.yview()[0]
                pane.wheel(up)
                cancel.assert_called_once()
                self.assertLess(pane.scroll_target, before_reversal)
                self.assertLess(animation.spring_velocity, 0)

            pane.scroll("moveto", 0.2)
            self.assertIsNone(animation.job)
            pane.jump(pane.segments[-1].start)
            self.assertIsNotNone(animation.job)
            self.reader.switch_article(1)
            self.assertIsNone(animation.job)
            self.assertEqual(pane.yview()[0], 0)
            pane.wheel(down)
            self.assertIsNotNone(animation.job)

        with patch("study_text.animations_enabled", return_value=False), patch("ui.animations_enabled", return_value=False):
            before = pane.yview()[0]
            pane.wheel(down)
            self.assertIsNone(animation.job)
            self.assertGreater(pane.yview()[0], before)
            self.assertEqual(pane.yview()[0], pane.scroll_target)
            pane.jump("1.0")
            self.assertIsNone(animation.job)
            self.assertEqual(pane.yview()[0], 0)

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
        self.assertIsNotNone(reader.lookup_window)
        self.drag(pane, (2, 2))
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

    def test_ink_viewport_skips_empty_canvas_and_debounces_configure(self):
        self.train()
        self.pen()
        pane = self.reader.article
        ink = pane.ink
        with patch.object(ink, "schedule_redraw", wraps=ink.schedule_redraw) as schedule:
            ink.boxes[("title", 0)] = None
            ink.viewport_changed()
            pane.event_generate("<Configure>", width=pane.winfo_width(), height=pane.winfo_height())
            self.assertFalse(ink.boxes)
            self.assertIsNone(ink.resize_id)
            schedule.assert_not_called()

        self.drag(pane, (125, 160), (220, 162))
        tag = f"stroke-{ink.strokes[-1].id}"
        items = ink.canvas.find_withtag(tag)
        self.assertTrue(items)
        with patch.object(ink, "schedule_redraw", wraps=ink.schedule_redraw) as schedule:
            width, height = pane.winfo_width(), pane.winfo_height()
            for extra in (1, 2, 3):
                pane.event_generate("<Configure>", width=width + extra, height=height)
                ink.viewport_changed()
            schedule.assert_not_called()
            self.assertEqual(ink.canvas.find_withtag(tag), items)
            done = tk.BooleanVar(self.root, False)
            self.root.after(90, done.set, True)
            self.root.wait_variable(done)
            self.root.update_idletasks()
            schedule.assert_called_once()
            self.assertIsNone(ink.resize_id)
            self.assertNotEqual(ink.canvas.find_withtag(tag), items)

        self.reader.attempt.submit()
        pane.event_generate("<Configure>", width=width, height=height)
        self.assertIsNotNone(ink.resize_id)
        self.reader.navigate("home")
        self.assertIsNone(ink.resize_id)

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

    def test_option_row_press_is_immediate_and_clears_on_exit_or_release(self):
        self.train()
        pane = self.reader.question_view
        row = next(iter(pane.options.rows.values()))
        segment = next(part for part in pane.segments if part.key.endswith(":A"))
        x, y, width, height = pane.bbox(segment.start)
        point = x + width // 2, y + height // 2
        self.event(pane, "<Leave>", (0, 0))

        pane.event_generate("<ButtonPress-1>", x=point[0], y=point[1], time=1000)
        self.assertIs(pane.options.pressed, row)
        self.assertNotEqual(pane.tag_cget(row.text_index, "background"), ui.WHITE)
        self.assertNotEqual(row.outline, ui.LINE)
        self.assertFalse(self.reader.attempt.answers)
        self.event(pane, "<Motion>", (2, point[1]), 0x100)
        self.assertIsNone(pane.options.pressed)
        self.assertEqual(row.fill, ui.WHITE)
        self.assertEqual(row.outline, ui.LINE)
        pane.event_generate("<ButtonRelease-1>", x=2, y=point[1], time=1050)
        self.assertFalse(self.reader.attempt.answers)

        pane.event_generate("<ButtonPress-1>", x=point[0], y=point[1], time=2000)
        self.assertIs(pane.options.pressed, row)
        pane.event_generate("<ButtonRelease-1>", x=point[0], y=point[1], time=2050)
        self.assertIsNone(pane.options.pressed)
        self.assertTrue(row.selected)
        self.assertEqual(row.outline, ui.ACCENT)
        self.assertEqual(self.reader.attempt.answers[row.key], "A")

        row.badge.event_generate("<ButtonPress-1>", x=8, y=8)
        self.assertIs(pane.options.pressed, row)
        row.badge.event_generate("<Leave>", x=-1, y=8)
        self.assertIsNone(pane.options.pressed)
        row.badge.event_generate("<ButtonRelease-1>", x=-1, y=8)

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

    def test_records_resize_skips_duplicate_layout_and_icon_repaints(self):
        self.reader.records.remember("focus", "focus", "专注", "Focus on the passage.", "训练")
        self.reader.navigate("vocabulary")
        self.root.update()
        surface = self.reader.host.winfo_children()[0].winfo_children()[0]
        view = next(child for child in surface.winfo_children() if isinstance(child, RecordsView))
        view.search_value.set("focus")
        self.root.update()
        clear = view.clear_search_btn
        search = next(child for child in clear.master.winfo_children() if type(child) is tk.Canvas and child is not clear)
        canvas, menu = view.list_canvas, view.menu

        with patch("records_view.px", wraps=px) as measure, \
                patch("records_view.raster_icon", wraps=ui.raster_icon) as raster, \
                patch.object(canvas, "itemconfigure", wraps=canvas.itemconfigure) as set_item, \
                patch.object(canvas, "configure", wraps=canvas.configure) as set_canvas:
            view.event_generate("<Configure>", width=view.winfo_width(), height=view.winfo_height() + 1)
            canvas.event_generate("<Configure>", width=canvas.winfo_width(), height=canvas.winfo_height() + 1)
            for widget in (menu, search, clear):
                widget.event_generate("<Configure>", width=widget.winfo_width(), height=widget.winfo_height())
            measure.assert_not_called()
            set_item.assert_not_called()
            set_canvas.assert_not_called()
            raster.assert_not_called()

            canvas.event_generate("<Configure>", width=canvas.winfo_width() - 1, height=canvas.winfo_height())
            menu.event_generate("<Configure>", width=menu.winfo_width(), height=menu.winfo_height() + 1)
            set_item.assert_called_once()
            set_canvas.assert_called_once()
            search.event_generate("<Configure>", width=search.winfo_width() + 1, height=search.winfo_height())
            raster.assert_called_once()
            self.assertEqual(raster.call_args.args[1], "search")

        view.event_generate("<Configure>", width=px(view, 840), height=view.winfo_height())
        self.assertTrue(view.stacked)
        self.assertTrue(view.buttons["focus"].chevron)

    def test_zero_latency_option_click_commits_instantly_and_rolls_back_on_double_click(self):
        self.train()
        reader = self.reader
        self.assertIsInstance(reader.quick_button, Switch)
        reader.quick_button.invoke()
        self.assertTrue(reader.preferences.quick_lookup)
        pane = reader.question_view
        segment = next(part for part in pane.segments if part.key.endswith(":B"))
        match = next(m for m in WORD.finditer(segment.english)
                     if find_word(reader.bank["dictionary"], m.group())[1])
        pos = pane.index(f"{segment.start}+{match.start()}c")
        pane.see(pos)
        self.root.update()
        x, y, width, height = pane.bbox(pos)
        point = (x + width // 2, y + height // 2)
        q_key = (reader.current_article()["id"], reader.current_article()["questions"][0]["no"])
        # Single click commits immediately with zero 520ms disambiguation lag.
        for ev, when in (("<ButtonPress-1>", 2000), ("<ButtonRelease-1>", 2050)):
            pane.event_generate(ev, x=point[0], y=point[1], time=when)
            self.root.update()
        self.assertEqual(reader.attempt.answers.get(q_key), "B")
        # Double click within window reverts B back to previous state and opens lookup.
        for ev, when in (("<ButtonPress-1>", 2150), ("<ButtonRelease-1>", 2200)):
            pane.event_generate(ev, x=point[0], y=point[1], time=when)
            self.root.update()
        self.assertNotIn(q_key, reader.attempt.answers)
        self.assertIsNotNone(reader.lookup_window)

    def test_apple_ui_v28_polish_dock_buttons_search_dialog_and_dark_mode(self):
        ensure_app_icon(ICON_PATH)
        self.assertTrue(ICON_PATH.exists())
        self.assertEqual(self.root.title(), "CET-4 仔细阅读")

        # Home page has exactly one primary button and soft tinted buttons for remaining papers.
        surface = self.reader.host.winfo_children()[0].winfo_children()[0]
        canvas = next(child for child in surface.winfo_children() if type(child) is tk.Canvas)
        cards = canvas.winfo_children()[0].winfo_children()
        exam_buttons = [card.body.winfo_children()[0].winfo_children()[1] for card in cards]
        self.assertEqual([b.kind for b in exam_buttons].count("primary"), 1)
        self.assertEqual([b.kind for b in exam_buttons].count("tinted"), len(exam_buttons) - 1)

        # Ink dock defaults to bottom center, and explanation locate button matches EXPLANATION bg.
        self.train()
        self.pen()
        self.assertGreater(self.reader.pen_bar.winfo_y(), self.reader.pane_frame.winfo_height() // 2)
        self.reader.set_pen(False)
        q_key = (self.reader.current_article()["id"], self.reader.current_article()["questions"][0]["no"])
        self.reader.reveal(q_key)
        self.root.update()
        embedded = [self.root.nametowidget(w) for w in self.reader.question_view.window_names()]
        locate_btn = next(w for w in embedded if isinstance(w, Button) and w.title == "定位原文")
        self.assertEqual(locate_btn.cget("bg"), ui.EXPLANATION)
        self.assertEqual(locate_btn.kind, "tinted")

        # Modal AlertDialog works with keyboard/button actions.
        dialog = AlertDialog(self.root, "提交作答", "现在交卷？", confirm_text="交卷", cancel_text="取消")
        self.root.update()
        self.assertEqual(dialog.confirm_button.title, "交卷")
        dialog.confirm_button.invoke()
        self.assertTrue(dialog.result)

        # Vocabulary split view hides row chevrons on desktop and toggles search placeholder + clear button.
        self.reader.attempt.submit()
        self.reader.records.remember("apple", "apple", "苹果", "An apple a day.", "来源")
        self.reader.navigate("vocabulary")
        self.root.update()
        rec_surface = self.reader.host.winfo_children()[0].winfo_children()[0]
        view = next(child for child in rec_surface.winfo_children() if isinstance(child, RecordsView))
        self.assertFalse(view.stacked)
        self.assertFalse(view.buttons["apple"].chevron)
        self.assertTrue(view.placeholder.winfo_manager())
        self.assertFalse(view.clear_search_btn.winfo_manager())
        view.search_value.set("app")
        self.root.update()
        self.assertFalse(view.placeholder.winfo_manager())
        self.assertTrue(view.clear_search_btn.winfo_manager())
        view.clear_search_click()
        self.assertEqual(view.search_value.get(), "")
        self.assertTrue(view.placeholder.winfo_manager())

        # Dark mode palette and readable ink adaptation.
        previous_dark = ui.DARK_MODE
        try:
            ui.set_theme(True)
            self.assertEqual(ui.BG, "#1c1c1e")
            self.assertEqual(ui.WHITE, "#2c2c2e")
            self.assertEqual(pen_display_color("black"), "#e5e5ea")
            self.reader.start("training", self.articles[:1])
            self.root.update()
            self.assertEqual(self.reader.article.cget("bg"), "#2c2c2e")
            self.assertEqual(self.reader.article.cget("fg"), "#f5f5f7")
        finally:
            ui.set_theme(previous_dark)

    def test_split_divider_stays_aligned_on_window_resize_and_double_click_reset(self):
        self.train()
        panes = self.reader.panes
        left_card = self.reader.article.card

        def wait(ms):
            done = tk.BooleanVar(value=False)
            self.root.after(ms, done.set, True)
            self.root.wait_variable(done)

        def assert_aligned():
            self.root.update()
            wait(50)
            self.root.update()
            if len(panes.panes()) > 1:
                expected = left_card.winfo_x() + left_card.winfo_width()
                self.assertLessEqual(abs(panes.divider.winfo_x() - expected), 1)

        # 依次放大、缩小、切窄到单栏、再拉宽回双栏，验证分隔条绝不错位压住左栏
        w_wide = max(1360, ui.px(self.root, 1200))
        w_mid = max(1080, ui.px(self.root, 1000))
        w_narrow = max(680, ui.px(self.root, 640))
        h = max(740, ui.px(self.root, 680))
        for width in (w_wide, w_mid, w_narrow, w_wide):
            self.root.geometry(f"{width}x{h}+40+40")
            assert_aligned()
        self.assertEqual(len(panes.panes()), 2)

        # 偏离默认比例后双击分隔条，应弹簧复位回默认比例并保持对齐
        panes.sash_place(0, panes.winfo_width() // 3, 0)
        panes.position()
        self.root.update()
        panes.reset_split()
        wait(380)
        self.root.update()
        expected_mid = round((panes.winfo_width() - panes.gutter) * panes.default_fraction)
        self.assertLessEqual(abs(panes.divider.winfo_x() - expected_mid), 4)
        assert_aligned()

    def test_card_reuses_canvas_items_on_resize_and_dock_rubberbands_back(self):
        self.train()
        card = self.reader.article.card
        self.root.update()
        initial_rects = card._rect_items
        self.assertTrue(initial_rects)

        def wait(ms):
            done = tk.BooleanVar(value=False)
            self.root.after(ms, done.set, True)
            self.root.wait_variable(done)

        self.root.geometry("1380x820+40+40")
        self.root.update()
        wait(50)
        self.root.update()
        # 缩放时九宫格背景复用已有图元而非每帧重建
        self.assertEqual(card._rect_items, initial_rects)

        # 批注栏拖出安全边界后松手应回弹进边界内
        self.pen()
        _, _, min_x, max_x, min_y, max_y = self.reader.dock_bounds()
        self.reader.dock_offset = (min_x - 80, max_y + 60)
        self.reader.position_dock(clamp=False)
        self.reader.release_dock()
        wait(380)
        self.root.update()
        ox, oy = self.reader.dock_offset
        self.assertGreaterEqual(ox, min_x - 1)
        self.assertLessEqual(ox, max_x + 1)
        self.assertGreaterEqual(oy, min_y - 1)
        self.assertLessEqual(oy, max_y + 1)


if __name__ == "__main__":
    unittest.main()

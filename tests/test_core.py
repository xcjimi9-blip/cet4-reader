import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from core import EXAM_SECONDS, Attempt, Preferences, Records, Stroke, find_word, load_bank


class AttemptTests(unittest.TestCase):
    def test_exam_expires_and_submits_once_at_the_deadline(self):
        exam = Attempt("exam", [], started=100)
        deadline = exam.started + EXAM_SECONDS
        self.assertEqual(exam.seconds(now=deadline - 1), 1)
        self.assertFalse(exam.due(now=deadline - 1))
        self.assertTrue(exam.due(now=deadline))
        self.assertTrue(exam.submit(now=deadline + 8))
        self.assertEqual(exam.ended, deadline)
        self.assertFalse(exam.submit(now=deadline + 9))
        self.assertTrue(exam.aids_open)


class RecordsTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "study.sqlite3"

    def test_current_database_opens_while_another_writer_holds_a_reserved_lock(self):
        with closing(Records(self.path).db) as writer:
            writer.execute("BEGIN IMMEDIATE")
            try:
                with closing(Records(self.path).db) as reader:
                    self.assertEqual(reader.execute("SELECT count(*) FROM vocabulary").fetchone(), (0,))
            finally:
                writer.rollback()

    def test_old_ink_schema_migrates_and_preserves_strokes(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE ink_strokes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, article TEXT NOT NULL, pane TEXT NOT NULL,
                color TEXT NOT NULL, points TEXT NOT NULL
            )""")
            db.execute("INSERT INTO ink_strokes (article, pane, color, points) VALUES (?, ?, ?, ?)",
                       ("example", "article", "red", '[["title", 0, 0, 0]]'))
        for _ in range(2):
            records = Records(self.path)
            with closing(records.db):
                self.assertEqual(records.strokes("example"),
                                 [Stroke(1, "article", "red", "medium", [[["title", 0, 0, 0]]])])

    def test_preferences_survive_reopening_the_database(self):
        records = Records(self.path)
        expected = Preferences("summary", "Arial", "large", quick_lookup=True)
        with closing(records.db):
            self.assertEqual(records.preferences(), Preferences())
            records.save_preferences(expected)
        records = Records(self.path)
        with closing(records.db):
            self.assertEqual(records.preferences(), expected)

    def test_slider_sizes_fall_back_to_the_actual_legacy_points(self):
        records = Records(self.path)
        with closing(records.db):
            for size, points in (("small", (12.5, 10, 9)), ("medium", (13.5, 12, 11)),
                                 ("large", (15, 14, 13))):
                records.save_preferences(Preferences(size=size))
                self.assertEqual(records.preferences().reading_sizes, points)
            with records.db:
                records.db.executemany("INSERT INTO reader_preferences VALUES (?, ?)",
                                       (("article_points", "22.5"), ("question_points", "nan"),
                                        ("translation_points", "9.5")))
            self.assertEqual(records.preferences().reading_sizes, (22.5, 14, 9.5))

    def test_word_focus_migrates_and_survives_dictionary_updates(self):
        with closing(sqlite3.connect(self.path)) as old, old:
            old.execute("CREATE TABLE vocabulary (word TEXT PRIMARY KEY, surface TEXT, meaning TEXT, context TEXT, origin TEXT)")
            old.execute("INSERT INTO vocabulary VALUES ('focus', 'focus', 'old meaning', 'context', 'origin')")
        records = Records(self.path)
        with closing(records.db):
            self.assertIs(records.word_focus("focus"), False)
            records.set_word_focus("missing", True)
            records.set_word_focus("focus", True)
            records.remember("focus", "focused", "new meaning", "new context", "origin")
            self.assertEqual(records.focused_words(), {"focus"})
        records = Records(self.path)
        with closing(records.db):
            self.assertIs(records.word_focus("focus"), True)
            self.assertIsNone(records.word_focus("missing"))
            self.assertEqual(records.vocabulary()[0][1:3], ("focused", "new meaning"))
            records.set_word_focus("focus", False)
            self.assertIs(records.word_focus("focus"), False)

    def test_exam_and_training_keep_separate_best_scores_and_associated_times(self):
        article = {"id": "2026-06-1-careful1", "questions": [{"no": 46, "answer": "A"}, {"no": 47, "answer": "B"}]}
        records = Records(self.path)
        with closing(records.db):
            for mode, timer, answers, elapsed in (
                    ("training", "off", {46: "A"}, 5),
                    ("training", "summary", {46: "A"}, 14),
                    ("training", "live", {46: "A"}, 11),
                    ("training", "live", {}, 3),
                    ("exam", "off", {46: "A", 47: "B"}, 12)):
                attempt = Attempt(mode, [article], started=100, timer=timer)
                attempt.answers = {(article["id"], no): choice for no, choice in answers.items()}
                attempt.submit(now=100 + elapsed)
                records.record_submission(attempt)
            self.assertEqual(records.best_results(), {
                ("training", "2026-06-1-careful1"): (1, 2, 11),
                ("exam", "2026-06-1"): (2, 2, 12),
            })
            untimed = Attempt("training", [article], started=100, timer="off")
            untimed.answers = {(article["id"], 46): "A", (article["id"], 47): "B"}
            untimed.submit(now=123)
            records.record_submission(untimed)
            self.assertEqual(records.best_results()["training", article["id"]], (2, 2, None))


class DictionaryTests(unittest.TestCase):
    def test_common_words_and_irregular_forms_are_available_locally(self):
        dictionary = load_bank(Path(__file__).resolve().parents[1] / "bank.json")["dictionary"]
        for word in ("the", "about", "able", "children", "was", "happier", "focusing"):
            with self.subTest(word=word):
                self.assertTrue(find_word(dictionary, word)[1])
        self.assertEqual(find_word(dictionary, "focusing")[0], "focus")

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from core import EXAM_SECONDS, Attempt, Records, Stroke, find_word, load_bank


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


class DictionaryTests(unittest.TestCase):
    def test_common_words_and_irregular_forms_are_available_locally(self):
        dictionary = load_bank(Path(__file__).resolve().parents[1] / "bank.json")["dictionary"]
        for word in ("the", "about", "able", "children", "was", "happier", "focusing"):
            with self.subTest(word=word):
                self.assertTrue(find_word(dictionary, word)[1])
        self.assertEqual(find_word(dictionary, "focusing")[0], "focus")

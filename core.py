import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path


LETTERS = "ABCD"
VERSION = "2.4"
EXAM_SECONDS = 25 * 60
WORD = re.compile(r"[A-Za-z]+(?:[’'-][A-Za-z]+)*")
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CET4Reader"


def load_bank(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def normalize_word(word):
    return word.lower().replace("’", "'")


def find_word(dictionary, word):
    key = normalize_word(word)
    candidates = [key]
    for ending in ("'s", "ies", "ing", "ed", "es", "s", "ly"):
        if key.endswith(ending) and len(key) > len(ending) + 1:
            base = key[:-len(ending)]
            candidates.extend((base, base + "e"))
            if ending == "ies":
                candidates.append(base + "y")
            if len(base) > 2 and base[-1] == base[-2]:
                candidates.append(base[:-1])
    for candidate in candidates:
        if candidate in dictionary:
            return candidate, dictionary[candidate]
    return key, ""


@dataclass
class Attempt:
    mode: str
    articles: list
    started: float = field(default_factory=time.monotonic)
    answers: dict = field(default_factory=dict)
    revealed: set = field(default_factory=set)
    ended: float | None = None
    marks: dict = field(default_factory=dict)
    ink: dict = field(default_factory=dict)

    @property
    def aids_open(self):
        return self.mode == "training" or self.ended is not None

    def seconds(self, now=None):
        when = self.ended if self.ended is not None else (time.monotonic() if now is None else now)
        elapsed = max(0, int(when - self.started))
        return max(0, EXAM_SECONDS - elapsed) if self.mode == "exam" else elapsed

    def due(self, now=None):
        return self.mode == "exam" and self.ended is None and self.seconds(now) == 0

    def answer(self, article, number, letter):
        if self.ended is None and not self.due() and letter in tuple(LETTERS):
            self.answers[(article, number)] = letter

    def submit(self, now=None):
        if self.ended is not None:
            return False
        when = time.monotonic() if now is None else now
        self.ended = min(when, self.started + EXAM_SECONDS) if self.mode == "exam" else when
        return True

    def results(self):
        return [
            (article, question, self.answers.get((article["id"], question["no"]), ""))
            for article in self.articles for question in article["questions"]
        ]


@dataclass(frozen=True)
class Stroke:
    id: int
    pane: str
    color: str
    width: str
    paths: list


class Records:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        try:
            self._initialize()
        except Exception:
            self.db.close()
            raise

    def _initialize(self):
        required_objects = {"vocabulary", "mistakes", "highlights", "ink_strokes", "ink_by_article"}
        objects = {name for name, in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'index')"
        )}
        columns = {column[1] for column in self.db.execute("PRAGMA table_info(ink_strokes)")}
        if required_objects <= objects and {"width", "fragments"} <= columns:
            return

        with self.db:
            # Keep schema changes and the migration check in the same write transaction.
            self.db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS vocabulary (
                word TEXT PRIMARY KEY, surface TEXT, meaning TEXT, context TEXT, origin TEXT
            );
            CREATE TABLE IF NOT EXISTS mistakes (
                article TEXT, number INTEGER, chosen TEXT, attempts INTEGER,
                PRIMARY KEY (article, number)
            );
            CREATE TABLE IF NOT EXISTS highlights (
                article TEXT, pane TEXT, segment TEXT, ranges TEXT NOT NULL,
                PRIMARY KEY (article, pane, segment)
            );
            CREATE TABLE IF NOT EXISTS ink_strokes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, article TEXT NOT NULL,
                pane TEXT NOT NULL, color TEXT NOT NULL, points TEXT NOT NULL,
                width TEXT NOT NULL DEFAULT 'medium', fragments TEXT
            );
            CREATE INDEX IF NOT EXISTS ink_by_article ON ink_strokes(article, id);
            """)
            columns = {column[1] for column in self.db.execute("PRAGMA table_info(ink_strokes)")}
            if "width" not in columns:
                self.db.execute("ALTER TABLE ink_strokes ADD COLUMN width TEXT NOT NULL DEFAULT 'medium'")
            if "fragments" not in columns:
                self.db.execute("ALTER TABLE ink_strokes ADD COLUMN fragments TEXT")

    def remember(self, word, surface, meaning, context, origin):
        with self.db:
            self.db.execute("""
                INSERT INTO vocabulary VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(word) DO UPDATE SET
                  surface=excluded.surface,
                  meaning=COALESCE(NULLIF(excluded.meaning, ''), vocabulary.meaning),
                  context=excluded.context, origin=excluded.origin
            """, (word, surface, meaning, context, origin))

    def record_mistakes(self, results):
        wrong = [
            (article["id"], question["no"], chosen)
            for article, question, chosen in results if chosen != question["answer"]
        ]
        with self.db:
            self.db.executemany("""
                INSERT INTO mistakes VALUES (?, ?, ?, 1)
                ON CONFLICT(article, number) DO UPDATE SET
                  chosen=excluded.chosen, attempts=mistakes.attempts+1
            """, wrong)

    def vocabulary(self):
        return self.db.execute(
            "SELECT word, surface, meaning, context, origin FROM vocabulary ORDER BY word"
        ).fetchall()

    def mistakes(self):
        return self.db.execute(
            "SELECT article, number, chosen, attempts FROM mistakes ORDER BY article, number"
        ).fetchall()

    def highlights(self, article, pane):
        rows = self.db.execute(
            "SELECT segment, ranges FROM highlights WHERE article = ? AND pane = ?",
            (article, pane),
        )
        return {segment: json.loads(ranges) for segment, ranges in rows}

    def save_highlights(self, article, pane, updates):
        with self.db:
            for segment, ranges in updates.items():
                if ranges:
                    self.db.execute("""
                        INSERT INTO highlights VALUES (?, ?, ?, ?)
                        ON CONFLICT(article, pane, segment) DO UPDATE SET ranges=excluded.ranges
                    """, (article, pane, segment, json.dumps(ranges)))
                else:
                    self.db.execute("""
                        DELETE FROM highlights WHERE article = ? AND pane = ? AND segment = ?
                    """, (article, pane, segment))

    def strokes(self, article):
        rows = self.db.execute(
            """SELECT id, pane, color, width, points, fragments
               FROM ink_strokes WHERE article = ? ORDER BY id""", (article,),
        )
        strokes = []
        for id_, pane, color, width, points, fragments in rows:
            paths = json.loads(fragments) if fragments is not None else [json.loads(points)]
            strokes.append(Stroke(id_, pane, color, width, paths))
        return strokes

    def save_stroke(self, article, pane, color, width, points):
        with self.db:
            cursor = self.db.execute("""
                INSERT INTO ink_strokes (article, pane, color, width, points) VALUES (?, ?, ?, ?, ?)
            """, (article, pane, color, width, json.dumps(points, separators=(",", ":"))))
        return Stroke(cursor.lastrowid, pane, color, width, [points])

    def replace_strokes(self, article, removed, added):
        rows = [
            (stroke.id, article, stroke.pane, stroke.color, stroke.width,
             json.dumps(stroke.paths[0], separators=(",", ":")),
             json.dumps(stroke.paths, separators=(",", ":")) if len(stroke.paths) > 1 else None)
            for stroke in added
        ]
        with self.db:
            self.db.executemany("DELETE FROM ink_strokes WHERE article = ? AND id = ?",
                                ((article, stroke.id) for stroke in removed))
            self.db.executemany("""
                INSERT INTO ink_strokes (id, article, pane, color, width, points, fragments)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, rows)

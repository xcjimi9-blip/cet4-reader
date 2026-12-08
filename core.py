import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path


LETTERS = "ABCD"
VERSION = "2.11"
EXAM_SECONDS = 25 * 60
EXAM_NOTICE_SECONDS = 5 * 60
TIMERS = {"off": "不计时", "summary": "交卷后显示总用时", "live": "做题时显示"}
FONT_FAMILIES = ("Georgia", "Times New Roman", "Arial")
LEGACY_FONT_SIZES = {"small": (12.5, 10, 9), "medium": (13.5, 12, 11), "large": (15, 14, 13)}
FONT_RANGES = (
    ("article_points", "原文", 12.5, 22.5),
    ("question_points", "题干与选项", 10, 21),
    ("translation_points", "行内译文", 9, 19.5),
)
WORD = re.compile(r"[A-Za-z]+(?:[’'-][A-Za-z]+)*")
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CET4Reader"


def load_bank(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def normalize_word(word):
    return word.lower().replace("’", "'")


def format_duration(seconds):
    if seconds is None:
        return "未计时"
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes:02d}:{remainder:02d}"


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


@dataclass(frozen=True)
class Preferences:
    timer: str = "live"
    family: str = FONT_FAMILIES[0]
    size: str = "medium"
    quick_lookup: bool = False
    font_sizes: tuple[float, float, float] | None = None

    @property
    def reading_sizes(self):
        return self.font_sizes if self.font_sizes is not None else LEGACY_FONT_SIZES[self.size]


def reading_points(value, minimum, maximum, default):
    try:
        points = float(value)
    except (ValueError, TypeError):
        return default
    if minimum <= points <= maximum:
        return round(points * 2) / 2
    return default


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
    timer: str = "live"

    @property
    def aids_open(self):
        return self.mode == "training" or self.ended is not None

    def elapsed(self, now=None):
        when = self.ended if self.ended is not None else (time.monotonic() if now is None else now)
        return max(0, int(when - self.started))

    def seconds(self, now=None):
        elapsed = self.elapsed(now)
        return max(0, EXAM_SECONDS - elapsed) if self.mode == "exam" else elapsed

    @property
    def duration(self):
        if self.mode == "training" and self.timer == "off":
            return None
        if self.timed_out:
            return EXAM_SECONDS
        return self.elapsed()

    @property
    def timed_out(self):
        return self.mode == "exam" and self.ended == self.started + EXAM_SECONDS

    @property
    def target(self):
        article = self.articles[0]["id"]
        return article.rsplit("-", 1)[0] if self.mode == "exam" else article

    def due(self, now=None):
        return self.mode == "exam" and self.ended is None and self.seconds(now) == 0

    def answer(self, article, number, letter, now=None):
        if self.ended is None and not self.due(now) and letter in tuple(LETTERS):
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
        required_objects = {"vocabulary", "mistakes", "highlights", "ink_strokes", "ink_by_article",
                            "reader_preferences", "best_results", "vocabulary_focus"}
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
            CREATE TABLE IF NOT EXISTS vocabulary_focus (word TEXT PRIMARY KEY);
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
            CREATE TABLE IF NOT EXISTS reader_preferences (
                name TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS best_results (
                mode TEXT NOT NULL, target TEXT NOT NULL, correct INTEGER NOT NULL,
                total INTEGER NOT NULL, elapsed INTEGER, PRIMARY KEY (mode, target)
            );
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

    def preferences(self):
        values = dict(self.db.execute("SELECT name, value FROM reader_preferences"))
        defaults = Preferences()
        size = values.get("size")
        if size not in LEGACY_FONT_SIZES:
            size = defaults.size
        font_sizes = None
        if any(key in values for key, _, _, _ in FONT_RANGES):
            font_sizes = tuple(
                reading_points(values.get(key), minimum, maximum, default)
                for (key, _, minimum, maximum), default in zip(FONT_RANGES, LEGACY_FONT_SIZES[size])
            )
        return Preferences(
            values.get("timer") if values.get("timer") in TIMERS else defaults.timer,
            values.get("family") if values.get("family") in FONT_FAMILIES else defaults.family,
            size,
            values.get("quick_lookup") == "1",
            font_sizes,
        )

    def save_preferences(self, preferences):
        with self.db:
            sizes = [(key, str(points)) for (key, _, _, _), points in zip(FONT_RANGES, preferences.reading_sizes)]
            self.db.executemany("INSERT INTO reader_preferences VALUES (?, ?) "
                                "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                                (("timer", preferences.timer), ("family", preferences.family),
                                 ("size", preferences.size), ("quick_lookup", str(int(preferences.quick_lookup))),
                                 *(sizes if preferences.font_sizes is not None else ())))
            if preferences.font_sizes is None:
                self.db.executemany("DELETE FROM reader_preferences WHERE name = ?", ((key,) for key, _ in sizes))

    def record_submission(self, attempt):
        results = attempt.results()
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
            self.db.execute("""
                INSERT INTO best_results VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(mode, target) DO UPDATE SET
                  correct=excluded.correct, total=excluded.total, elapsed=excluded.elapsed
                WHERE excluded.correct > best_results.correct OR (
                    excluded.correct = best_results.correct AND excluded.elapsed IS NOT NULL
                    AND (best_results.elapsed IS NULL OR excluded.elapsed < best_results.elapsed)
                )
            """, (attempt.mode, attempt.target, len(results) - len(wrong), len(results), attempt.duration))

    def best_results(self):
        return {(mode, target): (correct, total, elapsed) for mode, target, correct, total, elapsed
                in self.db.execute("SELECT mode, target, correct, total, elapsed FROM best_results")}

    def vocabulary(self):
        return self.db.execute(
            "SELECT word, surface, meaning, context, origin FROM vocabulary ORDER BY word"
        ).fetchall()

    def focused_words(self):
        return {word for (word,) in self.db.execute("SELECT word FROM vocabulary_focus")}

    def word_focus(self, word):
        row = self.db.execute(
            """SELECT vocabulary_focus.word IS NOT NULL FROM vocabulary
               LEFT JOIN vocabulary_focus USING (word) WHERE vocabulary.word = ?""", (word,)
        ).fetchone()
        return None if row is None else bool(row[0])

    def set_word_focus(self, word, focused):
        with self.db:
            if focused:
                self.db.execute("INSERT OR IGNORE INTO vocabulary_focus SELECT word FROM vocabulary WHERE word = ?",
                                (word,))
            else:
                self.db.execute("DELETE FROM vocabulary_focus WHERE word = ?", (word,))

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

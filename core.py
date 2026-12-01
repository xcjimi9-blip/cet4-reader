import html
import json
import os
import re
import socket
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


LETTERS = "ABCD"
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


class Records:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS vocabulary (
                word TEXT PRIMARY KEY, surface TEXT, meaning TEXT, context TEXT, origin TEXT
            );
            CREATE TABLE IF NOT EXISTS mistakes (
                article TEXT, number INTEGER, chosen TEXT, attempts INTEGER,
                PRIMARY KEY (article, number)
            );
        """)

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


def chunks(text, limit=480):
    words = text.split()
    pieces = []
    current = ""
    for word in words:
        if len(word.encode("utf-8")) > limit:
            # Even four-byte characters fit within the limit in these pieces.
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(word[i:i + limit // 4] for i in range(0, len(word), limit // 4))
            continue
        combined = f"{current} {word}".strip()
        if len(combined.encode("utf-8")) > limit:
            pieces.append(current)
            current = word
        else:
            current = combined
    if current:
        pieces.append(current)
    return pieces


def translate_online(text):
    """Return Chinese for the requested selection, or raise when the service is unavailable."""
    key = os.environ.get("CET4_TRANSLATOR_KEY", "").strip()
    if key:
        url = "https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&from=en&to=zh-Hans"
        headers = {"Content-Type": "application/json", "Ocp-Apim-Subscription-Key": key}
        region = os.environ.get("CET4_TRANSLATOR_REGION", "").strip()
        if region:
            headers["Ocp-Apim-Subscription-Region"] = region
        request = Request(url, json.dumps([{"Text": text}]).encode("utf-8"), headers)
        with urlopen(request, timeout=4) as response:
            translated = json.load(response)[0]["translations"][0]["text"].strip()
        if translated:
            return translated
        raise ValueError("Empty response")

    translated = []
    for piece in chunks(text):
        args = urlencode({"q": piece, "langpair": "en|zh-CN", "mt": 1})
        request = Request(f"https://api.mymemory.translated.net/get?{args}", headers={
            "Accept": "application/json", "User-Agent": "CET4-Reader/0.1"
        })
        with urlopen(request, timeout=4) as response:
            payload = json.load(response)
        if str(payload.get("responseStatus")) != "200" or payload.get("quotaFinished"):
            raise ValueError("Translation service unavailable")
        value = html.unescape(payload["responseData"]["translatedText"]).strip()
        if not re.search(r"[\u3400-\u9fff]", value):
            raise ValueError("No Chinese translation returned")
        translated.append(value)
    if not translated:
        raise ValueError("Empty selection")
    return "\n".join(translated)


TRANSLATION_ERRORS = (URLError, socket.timeout, OSError, ValueError, KeyError, IndexError, TypeError)

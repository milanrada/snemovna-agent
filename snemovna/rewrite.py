"""Turn a question into better text to search for. The LLM that answers still gets the original question.

People ask in everyday words, but politicians use the words of laws and ministries.
Three ways to rewrite, to compare which one finds the most:
    question   one better question
    searches   three short searches, each from a different angle
    speech     a made-up piece of a speech that would answer the question (called HyDE).
               It may be false, so we only search with it and never show it.
"""

import hashlib
import json
from datetime import date
from pathlib import Path

from openai import OpenAI

from snemovna.answer import MODEL, ask

COMMON = """\
We search the transcripts of the Czech Chamber of Deputies (since November 2025). Today is {today}.
The search compares words and meaning with what was said in the speeches.
People ask in everyday words, sometimes with typos or without accents. Politicians use formal words and the language of laws.
"""
TASKS = {
    "question": """\
Rewrite the question below into one clear Czech question, in the words politicians would use.
Keep its meaning and all names, dates and numbers. Don't add facts.
Write only the question.""",
    "searches": """\
Write 3 short Czech searches (2 to 6 words each) that would find speeches answering the question below.
Use the words politicians would use, and make each search look at it from a different angle or with different words.
Keep the names from the question. Don't add facts.
Write only the searches, one per line, without numbers.""",
    "speech": """\
Write 2 or 3 Czech sentences that could be said in the Chamber and would answer the question below.
Use the words politicians would use. Keep the names from the question.
It doesn't have to be true; it's only used to find similar real speeches.
Write only the sentences.""",
}


def rewrite(client: OpenAI, question: str, way: str, today: date) -> list[str]:
    """The texts to search for."""
    prompt = f"{COMMON.format(today=today)}\n{TASKS[way]}\n\nQuestion: {question}"
    text = ask(client, MODEL, prompt).text
    if way == "speech":
        return [" ".join(text.split())] if text else []
    return [line.strip(" -•*\"„“") for line in text.splitlines() if line.strip()]


class SavedRewrites:
    """Keeps rewrites in a file, so measuring again costs nothing. A changed prompt makes new ones."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.saved: dict[str, list[str]] = json.loads(path.read_text()) if path.exists() else {}

    @staticmethod
    def key(question: str, way: str) -> str:
        version = hashlib.sha256((MODEL + COMMON + TASKS[way]).encode()).hexdigest()[:8]
        return f"{way} {version} {question}"

    def get(self, question: str, way: str) -> list[str] | None:
        return self.saved.get(self.key(question, way))

    def add(self, question: str, way: str, texts: list[str]) -> None:
        self.saved[self.key(question, way)] = texts

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.saved, ensure_ascii=False, indent=2))

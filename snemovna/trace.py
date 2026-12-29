"""Monitoring: a record (trace) of how each answer was made, with its cost, time, lookups and mistakes.

A trace is plain data, so it doesn't depend on a cloud or on the company that runs the model.
Only TraceStore knows where traces are saved. On a server it can be replaced by another database.
"""

import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from snemovna.download import PROJECT_DIR

DATABASE = PROJECT_DIR / "data" / "traces.db"


class Price(BaseModel):
    """Dollars for a million tokens"""

    model_config = ConfigDict(frozen=True)

    input: float
    cache_read: float
    cache_write: float
    output: float


# For companies that don't send the price with the answer, as OpenRouter does. Checked on 24 December 2026.
PRICES = {"gpt-6-luna": Price(input=0.10, cache_read=0.01, cache_write=0.125, output=0.50)}


class ModelCall(BaseModel):
    """One request to the LLM. An answer usually needs two or three."""

    model_config = ConfigDict(frozen=True)

    seconds: float
    # All tokens we sent, including those read from the cache and written to it.
    input_tokens: int
    cached_tokens: int
    cache_write_tokens: int
    # Including thinking.
    output_tokens: int
    thinking_tokens: int
    # None if we don't know the price.
    dollars: float | None


class Lookup(BaseModel):
    """One function the LLM called"""

    model_config = ConfigDict(frozen=True)

    name: str
    arguments: str
    # When more questions run at once, this includes waiting for the embedding model.
    seconds: float
    # How much text the LLM got back.
    characters: int


class Trace(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(default_factory=lambda: uuid4().hex)
    asked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Which answers belong together: one evaluation, or "ask".
    run: str
    version: str
    model: str
    question: str
    # None if it failed.
    answer: str | None
    error: str | None
    # False if the answer was cut off or there is none.
    is_complete: bool
    # True if we showed "I don't know" because the correction didn't help.
    gave_up: bool
    # True if the gatekeeper refused the question. Older records don't have it.
    refused: bool = False
    seconds: float
    calls: list[ModelCall]
    lookups: list[Lookup]
    # What our checks found, also if the LLM corrected it.
    mistakes: list[str]
    # Links to everything the LLM read, and to what the answer cites.
    read: list[str]
    cited: list[str]


def price_of(model: str, input_tokens: int, cached: int, written: int, output_tokens: int) -> float | None:
    price = PRICES.get(model.split("/")[-1])
    if price is None:
        return None
    normal = input_tokens - cached - written
    parts = [(normal, price.input), (cached, price.cache_read), (written, price.cache_write), (output_tokens, price.output)]
    return sum(tokens * dollars for tokens, dollars in parts) / 1_000_000


def record_call(model: str, usage: Any, seconds: float) -> ModelCall:
    """Read the usage the API sent. Companies leave out the fields they don't have."""
    sent = getattr(usage, "prompt_tokens_details", None)
    written = getattr(usage, "completion_tokens_details", None)
    cached = getattr(sent, "cached_tokens", None) or 0
    cache_write = getattr(sent, "cache_write_tokens", None) or 0
    dollars = getattr(usage, "cost", None)  # only OpenRouter sends it
    if dollars is None:
        dollars = price_of(model, usage.prompt_tokens, cached, cache_write, usage.completion_tokens)
    return ModelCall(
        seconds=seconds,
        input_tokens=usage.prompt_tokens,
        cached_tokens=cached,
        cache_write_tokens=cache_write,
        output_tokens=usage.completion_tokens,
        thinking_tokens=getattr(written, "reasoning_tokens", None) or 0,
        dollars=dollars,
    )


def code_version() -> str:
    """The commit, with + if the code has changed since. A server has no git, so there it comes from APP_VERSION."""
    if version := os.environ.get("APP_VERSION"):
        return version

    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], cwd=PROJECT_DIR, capture_output=True, text=True, check=True).stdout.strip()

    try:
        return git("rev-parse", "--short", "HEAD") + ("+" if git("status", "--porcelain", "--", "snemovna") else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


class TraceStore:
    """Saves traces to a SQLite file. Each trace is one JSON, so a new field doesn't need a new table."""

    def __init__(self, path: Path = DATABASE) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        database = sqlite3.connect(self.path)
        database.execute("CREATE TABLE IF NOT EXISTS traces (id TEXT PRIMARY KEY, run TEXT NOT NULL, asked_at TEXT NOT NULL, trace TEXT NOT NULL)")
        return database

    def save(self, trace: Trace) -> None:
        """Never raises: a problem with monitoring mustn't take away the answer."""
        try:
            with closing(self.connect()) as database, database:
                database.execute(
                    "INSERT INTO traces VALUES (?, ?, ?, ?)",
                    (trace.id, trace.run, trace.asked_at.isoformat(), trace.model_dump_json()),
                )
        except (sqlite3.Error, OSError) as error:
            print(f"The trace wasn't saved: {error}")

    def load(self, run: str) -> list[Trace]:
        with closing(self.connect()) as database:
            rows = database.execute("SELECT trace FROM traces WHERE run = ? ORDER BY asked_at", (run,)).fetchall()
        return [Trace.model_validate_json(row[0]) for row in rows]

    def runs(self) -> dict[str, int]:
        """All runs with the number of answers, the one used last at the end."""
        with closing(self.connect()) as database:
            return dict(database.execute("SELECT run, COUNT(*) FROM traces GROUP BY run ORDER BY MAX(asked_at)").fetchall())

"""Measure how well each search finds the right speeches.

Usage:
    uv run -m snemovna.evaluate                # chunks of 2,000 characters
    uv run -m snemovna.evaluate --chars 600    # smaller chunks (their vectors must exist)
    uv run -m snemovna.evaluate --held-out     # the questions set aside for a final check

Searching by meaning needs the vectors from `uv run -m snemovna.embed` first.
"""

import argparse
import os
import tomllib
from collections.abc import Callable

from dotenv import load_dotenv

from snemovna.chunk import MAX_CHARS, MIN_SPEECH_CHARS, Chunk, split_speech
from snemovna.download import PROJECT_DIR
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.session import read_session

QUESTIONS = PROJECT_DIR / "evals" / "questions.toml"
# What we score: the first 5 different speeches, and the first 20 as a wider look.
LIMIT = 5
WIDE_LIMIT = 20

Search = Callable[[str, int], list[Chunk]]


def load_chunks(max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Read all downloaded sessions and cut them into chunks."""
    folders = sorted((PROJECT_DIR / os.environ["RAW_DIR"]).glob("[0-9]*"))
    speeches = [speech for folder in folders for speech in read_session(folder, os.environ["PSP_URL"])]
    return [chunk for speech in speeches for chunk in split_speech(speech, max_chars)]


def places(results: list[Chunk], expected: list[str]) -> list[int | None]:
    """The place of each right speech among the different speeches found. None if it's not there."""
    speeches = list(dict.fromkeys(chunk.speech.link for chunk in results))
    return [speeches.index(link) + 1 if link in speeches else None for link in expected]


def load_questions(held_out: bool) -> list[dict]:
    """Read the questions for everyday work, or the ones set aside."""
    questions = tomllib.loads(QUESTIONS.read_text())["questions"]
    # Questions without links have nothing to find; we'll test them with the agent's answers.
    return [q for q in questions if q["links"] and q.get("held_out", False) == held_out]


def measure(searches: dict[str, Search], questions: list[dict]) -> None:
    """Print where each search puts the right speeches, and the totals."""
    found = {name: [places(search(q["question"], DEPTH), q["links"]) for q in questions] for name, search in searches.items()}

    print("Place of each right speech (— means not in the first", DEPTH, "chunks):\n")
    print(f"{'':62}" + "".join(f"{name:>16}" for name in searches))
    for number, question in enumerate(questions):
        row = "".join(f"{', '.join(str(p) if p else '—' for p in found[name][number]):>16}" for name in searches)
        print(f"{question['question'][:60]:62}{row}")

    print()
    for name, results in found.items():
        hits = sum(any(p and p <= LIMIT for p in result) for result in results)
        print(
            f"{name:10} found {hits:2} of {len(results)}"
            f"   recall@{LIMIT} {recall(results, LIMIT):4.0%}   recall@{WIDE_LIMIT} {recall(results, WIDE_LIMIT):4.0%}"
        )


def recall(results: list[list[int | None]], limit: int) -> float:
    """How many of the right speeches are within the limit, on average per question."""
    shares = [sum(bool(p and p <= limit) for p in result) / len(result) for result in results]
    return sum(shares) / len(shares)


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure search with the eval questions.")
    parser.add_argument("--chars", type=int, default=MAX_CHARS, help="the longest chunk, in characters")
    parser.add_argument("--held-out", action="store_true", help="use the questions set aside for a final check")
    args = parser.parse_args()
    chars = args.chars

    load_dotenv(PROJECT_DIR / ".env")
    chunks = load_chunks(chars)
    searchable = sum(chunk.is_searchable for chunk in chunks)
    print(f"{len(chunks)} chunks, {searchable} searchable (speeches of at least {MIN_SPEECH_CHARS} characters)\n")

    both = load_hybrid(chunks, chars)
    searches = {"keyword": both.keyword.search, "meaning": both.embedding.search, "both": both.search}
    measure(searches, load_questions(args.held_out))


if __name__ == "__main__":
    main()

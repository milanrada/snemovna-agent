"""Bring all data up to date with one command: transcripts, votes with offices, and the search.

Usage:
    uv run -m snemovna.update

It gets only what is new or changed, so it can run at any time. If one step fails, the others still run, and the old
data of the failed step stays. Then the command ends with an error, so an automatic job can notice it.
"""

import os
import sqlite3
import sys
import time
from collections.abc import Callable
from datetime import date

from dotenv import load_dotenv
from pydantic import BaseModel

from snemovna.chunk import MAX_CHARS, Chunk
from snemovna.download import PROJECT_DIR, DownloadService
from snemovna.embed import build_vectors, keep_awake, vectors_folder
from snemovna.evaluate import load_chunks
from snemovna.votes import DATABASE, update_votes


class State(BaseModel):
    """How much data we have and how recent it is"""

    speeches: int
    last_speech: str
    votes: int
    last_vote: str


def read_state(chunks: list[Chunk]) -> State:
    speeches = {chunk.speech.link: chunk.speech.spoken_on.isoformat() for chunk in chunks}
    votes, last_vote = 0, None
    if DATABASE.exists():
        database = sqlite3.connect(DATABASE)
        votes, last_vote = database.execute("SELECT count(*), max(voted_at) FROM votes").fetchone()
        database.close()
    return State(
        speeches=len(speeches),
        last_speech=max(speeches.values(), default="none"),
        votes=votes,
        last_vote=(last_vote or "none")[:10],
    )


def run_steps(steps: dict[str, Callable[[], None]]) -> list[str]:
    """Run every step, also after one fails. Return the names of the failed ones."""
    failed = []
    for number, (name, step) in enumerate(steps.items(), 1):
        print(f"\n{number}/{len(steps)} {name}", flush=True)
        start = time.monotonic()
        try:
            step()
            print(f"done in {(time.monotonic() - start) / 60:.1f} min", flush=True)
        except Exception as error:  # whatever happened, the other data can still be updated
            print(f"FAILED: {type(error).__name__}: {error}", flush=True)
            failed.append(name)
    return failed


def describe(before: State, after: State) -> str:
    return "\n".join(
        [
            f"{'':10}{'before':>24}{'now':>24}",
            f"{'speeches':10}{f'{before.speeches:,} to {before.last_speech}':>24}{f'{after.speeches:,} to {after.last_speech}':>24}",
            f"{'votes':10}{f'{before.votes:,} to {before.last_vote}':>24}{f'{after.votes:,} to {after.last_vote}':>24}",
        ]
    )


def download_transcripts() -> None:
    if failed := DownloadService.from_env().download_all():
        raise RuntimeError(f"sessions {', '.join(failed)}")


def main() -> None:
    load_dotenv(PROJECT_DIR / ".env")
    keep_awake()
    before = read_state(load_chunks())
    failed = run_steps(
        {
            "Transcripts": download_transcripts,
            # Votes need the new transcripts, to know what each vote was about.
            "Votes and offices": lambda: update_votes(PROJECT_DIR / os.environ["RAW_DIR"], date.today()),
            "Search by meaning": lambda: build_vectors(load_chunks(), vectors_folder(MAX_CHARS)),
        }
    )
    print("\n" + describe(before, read_state(load_chunks())))
    if failed:
        sys.exit(f"\nFailed: {', '.join(failed)}. The old data stays there. Run it again to retry.")


if __name__ == "__main__":
    main()

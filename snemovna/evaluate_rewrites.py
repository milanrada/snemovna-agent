"""Measure which way of rewriting the question finds the most right speeches.

Usage (about 3 cents the first time, then free, because the rewrites are saved):
    uv run -m snemovna.evaluate_rewrites
    uv run -m snemovna.evaluate_rewrites --held-out   # the final check, not for tuning
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import cache

from dotenv import load_dotenv

from snemovna.answer import make_client
from snemovna.chunk import Chunk
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import LIMIT, WIDE_LIMIT, load_chunks, load_questions, places, recall
from snemovna.hybrid import DEPTH, combine, load_hybrid
from snemovna.prompt import SOURCES
from snemovna.rewrite import TASKS, SavedRewrites, rewrite

# What each setup searches for. The lists of results are merged.
SETUPS = {
    "original": ["original"],
    "question": ["question"],
    "orig + question": ["original", "question"],
    "searches": ["searches"],
    "orig + searches": ["original", "searches"],
    "speech": ["speech"],
    "orig + speech": ["original", "speech"],
    "question + speech": ["question", "speech"],
}
# Chosen on the everyday questions, before looking at the held-out ones.
FINAL_SETUPS = ["original", "speech", "question + speech"]


def load_rewrites(questions: list[str], ways: list[str]) -> SavedRewrites:
    """Get the missing rewrites from the LLM and save them."""
    rewrites = SavedRewrites(PROJECT_DIR / "data" / "rewrites.json")
    missing = [(q, way) for q in questions for way in ways if rewrites.get(q, way) is None]
    if missing:
        client = make_client()
        with ThreadPoolExecutor(max_workers=12) as pool:
            jobs = [(q, way, pool.submit(rewrite, client, q, way, date.today())) for q, way in missing]
        errors = [job.exception() for _, _, job in jobs if job.exception()]
        for question, way, job in jobs:
            if not job.exception():
                rewrites.add(question, way, job.result())
        rewrites.write()  # keep what we paid for, even if some calls failed
        print(f"{len(missing)} new rewrites, {len(errors)} failed")
        if errors:
            raise errors[0]
    return rewrites


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure ways of rewriting the question.")
    parser.add_argument("--held-out", action="store_true", help="the held-out questions and only the final setups")
    args = parser.parse_args()

    load_dotenv(PROJECT_DIR / ".env")
    names = FINAL_SETUPS if args.held_out else list(SETUPS)
    ways = [way for way in TASKS if any(way in SETUPS[name] for name in names)]
    questions = load_questions(held_out=args.held_out)
    rewrites = load_rewrites([q["question"] for q in questions], ways)
    index = load_hybrid(load_chunks())

    @cache
    def search(text: str) -> list[Chunk]:
        return index.search(text, DEPTH)

    setups: dict[str, list[list[int | None]]] = {name: [] for name in names}
    for question in questions:
        original = question["question"]
        texts = {"original": [original]} | {way: rewrites.get(original, way) for way in ways}
        for name in names:
            results = [search(text) for part in SETUPS[name] for text in texts[part]]
            setups[name].append(places(combine(results), question["links"]))

    print("Place of the best right speech (— means not found):\n")
    print(f"{'':52}" + "".join(f"{name:>19}" for name in setups))
    for number, question in enumerate(questions):
        best = [min((p for p in found[number] if p), default="—") for found in setups.values()]
        print(f"{question['question'][:50]:52}" + "".join(f"{place:>19}" for place in best))

    print(f"\n{'':22}{'in top 5':>10}{f'in top {SOURCES}':>11}{'recall@5':>10}{f'recall@{SOURCES}':>11}{'recall@20':>11}")
    for name, found in setups.items():
        top = [sum(any(p and p <= limit for p in result) for result in found) for limit in (LIMIT, SOURCES)]
        shares = [recall(found, limit) for limit in (LIMIT, SOURCES, WIDE_LIMIT)]
        print(f"{name:22}{top[0]:10}{top[1]:11}{shares[0]:10.0%}{shares[1]:11.0%}{shares[2]:11.0%}")
    print(f"(of {len(questions)} questions)")


if __name__ == "__main__":
    main()

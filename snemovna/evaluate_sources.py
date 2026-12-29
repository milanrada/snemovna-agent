"""Measure the check of sources on saved answers that the judge (Claude Sonnet) has already checked.

Usage (this costs money, less than $0.001 per answer):
    uv run -m snemovna.evaluate_sources --half first
    uv run -m snemovna.evaluate_sources --half second    # both have to pass

We have read all these answers, so they only show if something broke. The final test is a new run of evaluate_agent --all.

It also asks about the real mistakes from evals/source_cases.toml, each 3 times.
Reads data/answers/*/verdicts.json, which only judge_answers.py makes. Writes data/sources/<time>-<half>.md with the reasons.
"""

import argparse
import hashlib
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict

from snemovna.answer import make_client
from snemovna.check_sources import Claim, find_unsupported
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import QUESTIONS
from snemovna.judge_answers import load_judged as load_verdicts

CASES = PROJECT_DIR / "evals" / "source_cases.toml"
REPEAT_CASES = 3
# Good answers in each half. There are many more, but these are enough.
MOST_GOOD = 50


class Judged(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    answer: str
    # The texts of the sources it cites.
    sources: list[str]
    is_good: bool
    # Why the judge failed it, or what is wrong with a real case.
    reason: str


def load_judged() -> list[Judged]:
    """Saved answers with sources, and if the judge found that the sources support them."""
    judged = []
    for path in sorted((PROJECT_DIR / "data" / "answers").glob("*/verdicts.json")):
        for item in load_verdicts(path).values():  # without those that the judge didn't get to
            answer, verdict = item.answer, item.judgement.verdict.source
            if sources := list(answer.cited_sources.values()):
                judged.append(
                    Judged(question=answer.question, answer=answer.answer, sources=sources, is_good=verdict.passed, reason=verdict.reason)
                )
    return judged


def load_cases() -> list[Judged]:
    return [Judged(**case, is_good=False) for case in tomllib.loads(CASES.read_text())["cases"]]


def split_in_halves(judged: list[Judged], held_out: set[str]) -> tuple[list[Judged], list[Judged]]:
    """No question is in both halves, because its answers are alike. Held-out questions are never used for improving."""
    halves: tuple[list[Judged], list[Judged]] = ([], [])
    for question in sorted({one.question for one in judged}, key=lambda text: (text not in held_out, scramble(text))):
        answers = [one for one in judged if one.question == question]
        # The half with fewer bad answers so far gets the question, then the one with fewer answers.
        smaller = min((0, 1), key=lambda half: (sum(not one.is_good for one in halves[half]), len(halves[half])))
        halves[1 if question in held_out else smaller].extend(answers)
    return halves


def pick(half: list[Judged]) -> list[Judged]:
    """All bad answers, and good ones to as many different questions as possible."""
    seen: dict[str, int] = {}
    good = []
    for one in sorted((one for one in half if one.is_good), key=lambda one: scramble(one.answer)):
        seen[one.question] = seen.get(one.question, 0) + 1
        good.append((seen[one.question], len(good), one))
    return [one for one in half if not one.is_good] + [one for _, _, one in sorted(good, key=lambda row: row[:2])[:MOST_GOOD]]


def scramble(text: str) -> str:
    """An order that has nothing to do with the text, but is the same every time."""
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the check of sources on answers we already know.")
    parser.add_argument("--half", choices=["first", "second"], required=True)
    half = parser.parse_args().half

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    held_out = {q["question"] for q in tomllib.loads(QUESTIONS.read_text())["questions"] if q.get("held_out", False)}
    saved = pick(split_in_halves(load_judged(), held_out)[half == "second"])
    cases = [case for case in load_cases() for _ in range(REPEAT_CASES)]

    def run(one: Judged) -> tuple[list[Claim], float, float] | str:
        try:
            found, calls = find_unsupported(client, one.question, one.answer, one.sources)
            return found, sum(call.dollars or 0 for call in calls), sum(call.seconds for call in calls)
        except Exception as error:  # noqa: BLE001
            return f"{type(error).__name__}: {error}"  # one failure shouldn't lose the paid results

    everything = cases + saved
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, everything))

    page = []
    for one, result in zip(everything, results, strict=True):
        if isinstance(result, str):
            mark = "NOT CHECKED"
        else:
            mark = ("STOPPED BY MISTAKE" if result[0] else "ok") if one.is_good else ("found" if result[0] else "MISSED")
        page += [f"# {mark}: {one.question}", one.answer, f"**{'The judge' if one.is_good else 'What is wrong'}:** {one.reason}"]
        page += [result] if isinstance(result, str) else [f"**The check:** „{claim.quote}“ {claim.reason}" for claim in result[0]]
        if mark not in ("ok", "found"):
            print(f"{mark}: {one.question}")
    path = PROJECT_DIR / "data" / "sources" / f"{datetime.now():%Y-%m-%d-%H%M%S}-{half}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(page) + "\n")

    def count(answers: list[Judged], checked: list) -> str:
        done = [result for result in checked if not isinstance(result, str)]
        return f"{sum(bool(result[0]) for result in done)} of {len(done)}"

    rows = list(zip(everything, results, strict=True))
    bad = [(one, result) for one, result in rows[len(cases) :] if not one.is_good]
    good = [(one, result) for one, result in rows[len(cases) :] if one.is_good]
    print(f"\nreal mistakes found: {count(*zip(*rows[: len(cases)]))} (all needed)")
    print(f"other bad answers found: {count(*zip(*bad))} (no limit: small mistakes may get through)")
    print(f"good answers stopped by mistake: {count(*zip(*good))} (at most 3 of 50 allowed)")
    done = [result for result in results if not isinstance(result, str)]
    if done:
        seconds = sorted(result[2] for result in done)
        print(f"seconds: {seconds[len(seconds) // 2]:.1f} usually, {seconds[-1]:.1f} at most")
        print(f"cost: ${sum(result[1] for result in done):.4f}, ${1000 * sum(result[1] for result in done) / len(done):.2f} per 1,000 checks")
    print(f"\nReasons: {path}")


if __name__ == "__main__":
    main()

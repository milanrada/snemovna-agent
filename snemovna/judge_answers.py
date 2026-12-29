"""Let the judge check all answers of a saved run.

Usage (this costs money, about $0.01 per answer):
    uv run -m snemovna.judge_answers data/answers/<time>-agent

Writes to the same folder:
    judged.md       to read, the failed answers first
    verdicts.json   to compare with other runs

If some answers weren't judged, run it again: it asks and pays only for those.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, TypeAdapter

from snemovna.answer import make_client
from snemovna.download import PROJECT_DIR
from snemovna.judge import CHECKS, JUDGE, Judgement, judge
from snemovna.saved_answer import SavedAnswer, load_answers


class JudgedAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: SavedAnswer
    # What our code found, without an LLM.
    problems: list[str]
    # None if the judge didn't answer. Then we don't know, so it's neither passed nor failed.
    judgement: Judgement | None

    @property
    def failed(self) -> list[str]:
        return self.judgement.verdict.failed if self.judgement else []

    @property
    def is_good(self) -> bool:
        return self.judgement is not None and not self.failed and not self.problems


def summary(judged: list[JudgedAnswer]) -> str:
    done = [item for item in judged if item.judgement]
    lines = [f"{name:10} {sum(name not in item.failed for item in done)} of {len(done)}" for name in CHECKS]
    # Also without a problem that our code found.
    lines.append(f"{'good':10} {sum(item.is_good for item in done)} of {len(done)}")
    lines.append(f"\nproblems found by code: {sum(bool(item.problems) for item in judged)}")
    if len(done) < len(judged):
        lines.append(f"NOT JUDGED: {len(judged) - len(done)}")
    return "\n".join(lines)


def report(judged: list[JudgedAnswer]) -> str:
    parts = ["# Summary", f"```\n{summary(judged)}\n```"]
    for item in sorted(judged, key=lambda item: item.is_good):  # keeps the order inside both groups
        mark = "✅" if item.is_good else "❌" if item.judgement else "❓"
        parts += [f"# {mark} {item.answer.question}", item.answer.answer, f"**Expected:** {item.answer.expected}"]
        if item.problems:
            parts.append(f"**Problems found by code:** {', '.join(item.problems)}")
        if item.judgement:
            checks = [(name, getattr(item.judgement.verdict, name)) for name in CHECKS]
            parts.append("\n".join(f"- **{name}: {'pass' if c.passed else 'FAIL'}** {c.reason}" for name, c in checks))
    return "\n\n".join(parts) + "\n"


def load_judged(path: Path) -> dict[str, JudgedAnswer]:
    """What an earlier try already judged, by question."""
    judged = TypeAdapter(list[JudgedAnswer]).validate_json(path.read_bytes()) if path.exists() else []
    return {item.answer.question: item for item in judged if item.judgement}


def main() -> None:
    parser = argparse.ArgumentParser(description="Let the judge check all answers of a saved run.")
    parser.add_argument("folder", type=Path, help="a folder with answers.json")
    parser.add_argument("--at-once", type=int, default=8, help="how many answers to judge at the same time")
    args = parser.parse_args()
    folder = args.folder

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    answers = load_answers(folder / "answers.json")
    known = load_judged(folder / "verdicts.json")

    def run(answer: SavedAnswer) -> JudgedAnswer:
        try:
            earlier = known.get(answer.question)
            judgement = earlier.judgement if earlier and earlier.answer == answer else judge(client, answer)
        except Exception as error:  # noqa: BLE001
            print(f"NOT JUDGED {answer.question}: {type(error).__name__}: {str(error)[:200]}")
            judgement = None  # one failure shouldn't lose the paid verdicts
        return JudgedAnswer(answer=answer, problems=answer.problems(), judgement=judgement)

    # OpenRouter reserves money for each running call, so many at once need more credit than they cost.
    with ThreadPoolExecutor(max_workers=args.at_once) as pool:
        judged = list(pool.map(run, answers))

    (folder / "verdicts.json").write_bytes(TypeAdapter(list[JudgedAnswer]).dump_json(judged, indent=2))
    (folder / "judged.md").write_text(report(judged))

    print(summary(judged) + "\n")
    for item in judged:
        if not item.is_good:
            print(f"{', '.join(item.failed + item.problems) or 'not judged':32} {item.answer.question}")
    print(f"\n{JUDGE}, ${sum(item.judgement.dollars for item in judged if item.judgement):.3f}")
    print(f"Reasons: {folder / 'judged.md'}")


if __name__ == "__main__":
    main()

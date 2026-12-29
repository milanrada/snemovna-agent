"""Test the judge on answers where we already know what is wrong.

Usage (this costs money, about $0.01 per answer):
    uv run -m snemovna.evaluate_judge

The answers and our own verdicts are in evals/judge_cases.json.
Writes data/judge/<time>.md with the judge's reasons.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, TypeAdapter

from snemovna.answer import make_client
from snemovna.download import PROJECT_DIR
from snemovna.judge import CHECKS, JUDGE, Judgement, judge
from snemovna.saved_answer import SavedAnswer

CASES = PROJECT_DIR / "evals" / "judge_cases.json"


class JudgeCase(BaseModel):
    model_config = ConfigDict(frozen=True)

    # What is wrong with the answer. Empty for a good answer.
    mistake: str
    # The checks that have to fail.
    must_fail: list[str]
    # The checks that a careful person could fail too. We don't count them.
    may_fail: list[str]
    answer: SavedAnswer

    def is_right(self, failed: list[str]) -> bool:
        """A mistake counts as caught only for the right reason."""
        return set(self.must_fail) <= set(failed) <= {*self.must_fail, *self.may_fail}


def load_cases() -> list[JudgeCase]:
    return TypeAdapter(list[JudgeCase]).validate_json(CASES.read_bytes())


def main() -> None:
    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    cases = load_cases()

    def run(case: JudgeCase) -> Judgement | str:
        try:
            return judge(client, case.answer)
        except Exception as error:  # noqa: BLE001
            return f"{type(error).__name__}: {error}"  # one failure shouldn't lose the paid verdicts

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(run, cases))

    page = []
    for number, (case, result) in enumerate(zip(cases, results, strict=True), start=1):
        page += [f"# {number}. {case.answer.question}", case.answer.answer]
        page.append(f"**We say:** {case.mistake or 'a good answer'} (has to fail: {', '.join(case.must_fail) or 'nothing'})")
        if isinstance(result, str):
            print(f"{number:2} ERROR  {result[:200]}")
            page.append(f"ERROR {result}")
            continue
        failed = result.verdict.failed
        mark = "ok   " if case.is_right(failed) else "WRONG"
        print(f"{number:2} {mark} we: {', '.join(case.must_fail) or '-':16} judge: {', '.join(failed) or '-':32} {case.answer.question}")
        for name in CHECKS:
            check = getattr(result.verdict, name)
            page.append(f"- **{name}: {'pass' if check.passed else 'FAIL'}** {check.reason}")

    path = PROJECT_DIR / "data" / "judge" / f"{datetime.now():%Y-%m-%d-%H%M%S}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(page) + "\n")

    done = [(case, result) for case, result in zip(cases, results, strict=True) if isinstance(result, Judgement)]
    bad = [(case, result) for case, result in done if case.must_fail]
    good = [(case, result) for case, result in done if not case.must_fail]
    print(f"\n{JUDGE}: {len(done)} of {len(cases)} judged")
    print(f"mistakes caught: {sum(set(c.must_fail) <= set(r.verdict.failed) for c, r in bad)} of {len(bad)}")
    print(f"good answers failed: {sum(bool(r.verdict.failed) for _, r in good)} of {len(good)}")
    print(f"cost: ${sum(r.dollars for _, r in done):.3f}")
    print(f"\nReasons: {path}")


if __name__ == "__main__":
    main()

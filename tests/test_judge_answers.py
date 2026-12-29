"""Run with: uv run -m unittest"""

import tempfile
import unittest
from pathlib import Path

from pydantic import TypeAdapter

from snemovna.judge import CHECKS, Check, Judgement, Verdict
from snemovna.judge_answers import JudgedAnswer, load_judged, report, summary
from tests.test_saved_answer import make_answer


def make_judged(text: str, failed: list[str] | None) -> JudgedAnswer:
    """failed=None means that the judge didn't answer."""
    answer, judgement = make_answer(text), None
    if failed is not None:
        checks = {name: Check(reason=f"why {name}", passed=name not in failed) for name in CHECKS}
        judgement = Judgement(verdict=Verdict(**checks), dollars=0.01)
    return JudgedAnswer(answer=answer, problems=answer.problems(), judgement=judgement)


class JudgeAnswersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.judged = [make_judged("Dobrá [1].", []), make_judged("Špatná [1].", ["source"]), make_judged("Bez [2].", None)]

    def test_summary_leaves_out_what_was_not_judged(self) -> None:
        text = summary(self.judged)
        self.assertRegex(text, r"source +1 of 2")
        self.assertRegex(text, r"fair +2 of 2")
        self.assertRegex(text, r"good +1 of 2")
        self.assertIn("NOT JUDGED: 1", text)

    def test_good_answers_come_last(self) -> None:
        text = report(self.judged)
        self.assertLess(text.index("Špatná"), text.index("Dobrá"))
        self.assertLess(text.index("Bez"), text.index("Dobrá"))
        self.assertIn("**source: FAIL** why source", text)

    def test_keeps_only_what_was_judged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "verdicts.json"
            self.assertEqual(load_judged(path), {})
            path.write_bytes(TypeAdapter(list[JudgedAnswer]).dump_json([self.judged[2]]))
            self.assertEqual(load_judged(path), {})
            path.write_bytes(TypeAdapter(list[JudgedAnswer]).dump_json([self.judged[1]]))
            self.assertEqual(list(load_judged(path).values()), [self.judged[1]])

    def test_a_problem_found_by_code_is_enough(self) -> None:
        self.assertFalse(make_judged("Ano.", []).is_good)


if __name__ == "__main__":
    unittest.main()

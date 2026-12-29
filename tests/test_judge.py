"""Run with: uv run -m unittest"""

import unittest

from snemovna.evaluate_judge import load_cases
from snemovna.judge import CHECKS, Check, Verdict, build_judge_prompt
from tests.test_saved_answer import make_answer


class JudgeTest(unittest.TestCase):
    def test_sends_only_cited_sources(self) -> None:
        prompt = build_judge_prompt(make_answer("Ano [2]."))
        self.assertIn("druhý", prompt)
        self.assertNotIn("první", prompt)
        self.assertIn("cites nothing", build_judge_prompt(make_answer("Nenašel jsem to.")))

    def test_failed_checks(self) -> None:
        good, bad = Check(reason="", passed=True), Check(reason="", passed=False)
        self.assertEqual(Verdict(source=bad, correct=good, complete=good, fair=bad).failed, ["source", "fair"])

    def test_reason_comes_before_the_verdict(self) -> None:
        self.assertEqual(list(Check.model_json_schema()["properties"]), ["reason", "passed"])

    def test_cases(self) -> None:
        cases = load_cases()
        self.assertEqual(len([case for case in cases if case.must_fail]), 9)
        self.assertEqual(len([case for case in cases if not case.must_fail]), 9)
        for case in cases:
            with self.subTest(case.answer.question):
                self.assertLessEqual({*case.must_fail, *case.may_fail}, set(CHECKS))
                self.assertEqual(bool(case.mistake), bool(case.must_fail))
                self.assertEqual(case.answer.problems(), [])


if __name__ == "__main__":
    unittest.main()

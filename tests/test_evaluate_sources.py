"""Run with: uv run -m unittest"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import TypeAdapter

from snemovna.evaluate_sources import MOST_GOOD, Judged, load_cases, load_judged, pick, split_in_halves
from snemovna.judge_answers import JudgedAnswer
from tests.test_judge_answers import make_judged as make_verdict


def make_judged(question: str, is_good: bool, answer: str = "Ano [1].") -> Judged:
    return Judged(question=question, answer=answer, sources=["[1] a"], is_good=is_good, reason="")


class EvaluateSourcesTest(unittest.TestCase):
    def test_halves_have_different_questions(self) -> None:
        """We improve the instructions on one half. The other one would look too good if it had the same questions."""
        judged = [make_judged(f"Otázka {n}?", is_good=m > 0, answer=f"{n} {m}") for n in range(20) for m in range(8)]
        held_out = {"Otázka 3?", "Otázka 4?"}
        first, second = split_in_halves(judged, held_out)
        self.assertEqual(len(first) + len(second), len(judged))
        self.assertFalse({one.question for one in first} & {one.question for one in second})
        self.assertFalse({one.question for one in first} & held_out)
        self.assertEqual([sum(not one.is_good for one in half) for half in (first, second)], [10, 10])

        picked = pick(second)
        self.assertEqual((sum(not one.is_good for one in picked), sum(one.is_good for one in picked)), (10, MOST_GOOD))
        self.assertEqual(len({one.question for one in picked if one.is_good}), 10)

    def test_leaves_out_what_was_not_judged(self) -> None:
        """The credit ran out before the judge finished. The answers it did judge can still be used."""
        verdicts = [make_verdict("Dobrá [1].", []), make_verdict("Bez [1].", None)]
        with tempfile.TemporaryDirectory() as folder, patch("snemovna.evaluate_sources.PROJECT_DIR", Path(folder)):
            path = Path(folder) / "data" / "answers" / "run" / "verdicts.json"
            path.parent.mkdir(parents=True)
            path.write_bytes(TypeAdapter(list[JudgedAnswer]).dump_json(verdicts))
            self.assertEqual([(one.answer, one.is_good, one.reason) for one in load_judged()], [("Dobrá [1].", True, "why source")])

    def test_real_cases_have_their_sources(self) -> None:
        for case in load_cases():
            with self.subTest(question=case.question):
                self.assertFalse(case.is_good)
                for number, source in enumerate(case.sources, 1):
                    self.assertIn(f"[{number}]", case.answer)
                    self.assertTrue(source.startswith(f"[{number}] "))


if __name__ == "__main__":
    unittest.main()

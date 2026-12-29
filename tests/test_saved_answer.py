"""Run with: uv run -m unittest"""

import tempfile
import unittest
from pathlib import Path

from snemovna.saved_answer import SavedAnswer, load_answers, save_answers


def make_answer(text: str, is_complete: bool = True) -> SavedAnswer:
    return SavedAnswer(
        question="?", expected="Ano.", answer=text, is_complete=is_complete, steps=[], sources={1: "první", 2: "druhý"}
    )


class SavedAnswerTest(unittest.TestCase):
    def test_problems(self) -> None:
        for text, problems in [
            ("Ano [1][2].", []),
            ("Nenašel jsem to.", []),
            ("Nepodařilo se mi to dohledat.", []),
            ("Ano.", ["no source"]),
            ("Ano [1][7].", ["cites sources that don't exist: [7]"]),
            ("", ["empty"]),
        ]:
            with self.subTest(text):
                self.assertEqual(make_answer(text).problems(), problems)
        self.assertEqual(make_answer("Ano [1]", is_complete=False).problems(), ["cut off"])

    def test_only_cited_sources(self) -> None:
        self.assertEqual(make_answer("Ano [2].").cited_sources, {2: "druhý"})

    def test_saves_and_loads(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "answers.json"
            save_answers([make_answer("Příliš žluťoučký [1]")], path)
            self.assertEqual(load_answers(path), [make_answer("Příliš žluťoučký [1]")])


if __name__ == "__main__":
    unittest.main()

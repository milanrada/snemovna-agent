"""Run with: uv run -m unittest"""

import unittest

from snemovna.agent import Citation
from snemovna.answer import Answer
from snemovna.ask import format_answer


class AskTest(unittest.TestCase):
    def format(self, text: str, is_complete: bool = True) -> str:
        answer = Answer(
            model="m", text=text, is_complete=is_complete,
            dollars=0.001, seconds=1, input_tokens=1, output_tokens=1, thinking_tokens=0,
        )  # fmt: skip
        return format_answer(answer, [Citation(label="Jan Novák", link="https://a"), Citation(label="Eva Malá, 1. 1. 2026", link="https://b")])

    def test_lists_only_cited_speeches(self) -> None:
        text = self.format("Ano [2].")
        self.assertIn("[2] Eva Malá, 1. 1. 2026: https://b", text)
        self.assertNotIn("Jan Novák", text)

    def test_marks_problems(self) -> None:
        text = self.format("Ano [7].", is_complete=False)
        self.assertIn("[7] NO SUCH SPEECH", text)
        self.assertIn("cut off", text)


if __name__ == "__main__":
    unittest.main()

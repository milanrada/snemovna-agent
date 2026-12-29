"""Run with: uv run -m unittest"""

import unittest

from snemovna.answer import add_links, cited_numbers
from snemovna.prompt import Source
from tests.test_prompt import make_chunks


class AnswerTest(unittest.TestCase):
    def setUp(self) -> None:
        speeches = [make_chunks(order, "Jan Novák", ["a"])[0].speech for order in (1, 2)]
        self.sources = [Source(speech=speech, content="a") for speech in speeches]

    def test_turns_numbers_into_links(self) -> None:
        first, second = "[[1]](https://www.psp.cz/speech1)", "[[2]](https://www.psp.cz/speech2)"
        self.assertEqual(add_links("Ano [1]. Ne [1, 2].", self.sources), f"Ano {first}. Ne {first}{second}.")

    def test_marks_a_number_that_does_not_exist(self) -> None:
        self.assertEqual(add_links("Ano [3].", self.sources), "Ano [3: NO SUCH SPEECH].")

    def test_finds_each_cited_number_once(self) -> None:
        self.assertEqual(cited_numbers("a [2] b [1, 2] c […]"), [2, 1])


if __name__ == "__main__":
    unittest.main()

"""Run with: uv run -m unittest"""

import unittest
from datetime import date

from snemovna.chunk import Chunk
from snemovna.prompt import build_prompt, describe, pick_sources
from snemovna.speaker import Speaker
from snemovna.speech import Speech


def make_chunks(order: int, name: str, pieces: list[str]) -> list[Chunk]:
    speech = Speech(
        session=1,
        order=order,
        speaker=Speaker(name=name, role="Poslanec"),
        topic=None,
        content="\n".join(pieces),
        link=f"https://www.psp.cz/speech{order}",
        spoken_on=date(2026, 1, 1),
        is_draft=False,
    )
    return [Chunk(speech=speech, content=piece) for piece in pieces]


class PromptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.long = make_chunks(1, "Jan Novák", ["a", "b", "c", "d", "e"])
        self.short = make_chunks(2, "Eva Malá", ["x"])
        self.chunks = self.long + self.short

    def test_adds_neighbours_and_marks_cuts(self) -> None:
        [source] = pick_sources([self.long[2]], self.chunks)
        self.assertEqual(source.content, "[…]\nb\nc\nd\n[…]")

    def test_does_not_mark_the_edges_of_a_speech(self) -> None:
        first, whole = pick_sources([self.long[0], self.short[0]], self.chunks)
        self.assertEqual(first.content, "a\nb\n[…]")
        self.assertEqual(whole.content, "x")

    def test_uses_each_speech_once_in_search_order(self) -> None:
        sources = pick_sources([self.short[0], self.long[4], self.long[0]], self.chunks)
        self.assertEqual([source.speech.order for source in sources], [2, 1])
        self.assertIn("e", sources[1].content)

    def test_limits_the_number_of_speeches(self) -> None:
        self.assertEqual(len(pick_sources([self.long[0], self.short[0]], self.chunks, limit=1)), 1)

    def test_marks_proposals_that_are_only_read_out(self) -> None:
        chunks = make_chunks(3, "Petr Les", ["Pořadové číslo 3, návrh podává poslanec Jan Novák."])
        [read_out] = pick_sources(chunks, chunks)
        self.assertIn("NOT Petr Les's own proposals", describe(1, read_out))
        chunks = make_chunks(4, "Eva Malá", ["Pořadové číslo 57 by měl přednést pan poslanec Les, ale máme minutu do konce."])
        [own] = pick_sources(chunks, chunks)
        self.assertNotIn("NOT", describe(1, own))

    def test_prompt_numbers_speeches_and_leaves_out_links(self) -> None:
        prompt = build_prompt("Proč?", pick_sources([self.long[0], self.short[0]], self.chunks), date(2026, 12, 22))
        self.assertIn("[1] Jan Novák, Poslanec, 2026-01-01, session 1", prompt)
        self.assertIn("[2] Eva Malá", prompt)
        self.assertNotIn("https://", prompt)
        self.assertTrue(prompt.endswith("Question: Proč?"))


if __name__ == "__main__":
    unittest.main()

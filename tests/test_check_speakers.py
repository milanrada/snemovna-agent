"""Run with: uv run -m unittest"""

import unittest

from snemovna.check_speakers import wrong_speakers

SPEAKERS = {"a1a": "Eva Malá", "b2b": "Jan Novák", "c3c": "Tomio Okamura"}
PEOPLE = [name.split() for name in [*SPEAKERS.values(), "Hayato Okamura", "Aleš Juchelka"]]


class CheckSpeakersTest(unittest.TestCase):
    def test_finds_the_wrong_speaker(self) -> None:
        for text in [
            "Jan Novák 3. března 2026 uvedl, že ceny klesnou. [a1a]",
            "Podle ministra práce a sociálních věcí **Aleše Juchelky** ceny klesnou [a1a].",
            "Ceny klesnou. Uvedl to ministr práce Aleš Juchelka 3. března 2026. [a1a]",
            "Eva Malá uvedla, že ano. [a1a] Novák namítl, že ne. [a1a]",
            "Nastoupil Tomio Okamura, jak uvedl Jan Novák [a1a].",
            "Hayato Okamura řekl, že ne [c3c].",
            "Aleš Juchelka řekl, že ano [a1a, b2b].",
            "Aleš Juchelka uvedl, že ano; Jan Novák popsal návrh. [a1a][b2b]",  # Eva Malá isn't named at all
        ]:
            with self.subTest(text=text):
                self.assertEqual(len(wrong_speakers(text, SPEAKERS, PEOPLE)), 1)

    def test_leaves_right_answers_alone(self) -> None:
        for text in [
            "Eva Malá 3. března 2026 uvedla, že ceny klesnou. [a1a]",
            "Podle Evy Malé ceny klesnou [a1a].",
            "Eva Malá uvedla, že ano, a Jan Novák namítl, že ne. [a1a][b2b]",
            "Eva Malá uvedla, že ano; Jan Novák namítl, že ne. [a1a][b2b]",
            "Aleš Juchelka řekl, že ne; citovala to Eva Malá. [a1a]",  # quoted in another part
            "Okamura řekl, že ne [c3c].",
            "Eva Malá citovala Jana Nováka: Novák prý řekl, že ne [a1a].",  # the real speaker is named
            "Podle návrhu Jana Nováka ceny klesnou [a1a].",
            "Jan Novák navrhl zákon [a1a].",  # what he did, described by somebody else
            "Ceny klesnou [a1a].",
            "Jan Novák řekl, že ne [v4v].",  # a vote or an office
            "Jan Novák řekl, že ne.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(wrong_speakers(text, SPEAKERS, PEOPLE), [])


if __name__ == "__main__":
    unittest.main()

"""Run with: uv run -m unittest"""

import unittest
from datetime import date

from snemovna.check_dates import wrong_dates

SPEAKERS = {"a1a": "Eva Malá", "b2b": "Jan Novák", "c3c": "Eva Malá"}
DATES = {"a1a": date(2026, 1, 15), "b2b": date(2026, 3, 3), "c3c": date(2026, 9, 8)}
PEOPLE = [name.split() for name in [*SPEAKERS.values(), "Aleš Juchelka"]]


class CheckDatesTest(unittest.TestCase):
    def check(self, text: str) -> list[str]:
        return wrong_dates(text, SPEAKERS, DATES, PEOPLE)

    def test_finds_the_wrong_date(self) -> None:
        for text in [
            "Eva Malá 12. února 2026 tvrdila, že ceny klesnou. [a1a]",
            "**Eva Malá** (12. února 2026) ceny hájila [a1a].",
            "Eva Malá uvedla 12. 2. 2026, že ceny klesnou [a1a].",
            "Ceny klesnou, 12. února ve Sněmovně řekla ministryně Eva Malá [a1a].",
            "Podle Evy Malé z 12. února 2026 ceny klesnou [a1a].",
            "Eva Malá (ODS, 12. února 2026) ceny hájila [a1a].",
            "Pro byli Jan Novák (ANO, 3. 3. 2026) a Aleš Juchelka (ODS, 15. 1. 2026) [a1a][b2b].",  # no source for Juchelka
            "Pro byli Jan Novák (ANO, 2026) a Aleš Juchelka (ODS, 2026) [a1a][b2b].",
            "Eva Malá 15. ledna 2025 řekla, že ano [a1a].",  # the wrong year
            "Eva Malá 3. března 2026 řekla, že ano, a Jan Novák, že ne [a1a][b2b].",  # that day only Novák spoke
        ]:
            with self.subTest(text=text):
                self.assertEqual(len(self.check(text)), 1)
        self.assertIn("[a1a] is from 15. ledna 2026", self.check("Eva Malá 12. února 2026 řekla, že ano [a1a].")[0])

    def test_leaves_right_answers_alone(self) -> None:
        for text in [
            "Eva Malá 15. ledna 2026 tvrdila, že ceny klesnou. [a1a]",
            "Eva Malá (15. ledna a 8. září 2026) ceny hájila [a1a][c3c].",
            "Pro byli Jan Novák (ANO, 3. 3. 2026) a Eva Malá (ODS, 15. 1. 2026) [a1a][b2b].",
            "Pro byli Jan Novák (ANO, 2026) a Eva Malá (ODS, 2026) [a1a][b2b].",
            "Podle Evy Malé to Aleš Juchelka (ANO) odmítl [a1a].",  # quoted, without a date
            "Eva Malá uvedla, že od 1. ledna 2027 ceny klesnou [a1a].",
            "Zákon platí od 1. ledna 2027 [a1a].",
            "Eva Malá 15. ledna uvedla 18. května, Novák řekl 3. března [a1a][b2b].",
            "Aleš Juchelka 1. února řekl, že ano, připomněla Eva Malá [a1a].",  # quoted by the speaker
            "Eva Malá 12. února 2026 řekla, že ano [v4v].",  # a vote or an office
            "Eva Malá 12. února 2026 řekla, že ano.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.check(text), [])


if __name__ == "__main__":
    unittest.main()

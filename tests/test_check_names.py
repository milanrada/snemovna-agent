"""Run with: uv run -m unittest"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from snemovna.check_names import NameCheck, same
from snemovna.offices import SCHEMA as OFFICES
from snemovna.votes import SCHEMA

# Name, office, and the other words for the search.
HELD = [
    ("Tomio Okamura", "Předseda, Poslanecká sněmovna", "PSP10 sněmovna"),
    ("Tomio Okamura", "Předseda strany (hnutí) SPD", "šéf strana"),
    ("Patrik Nacher", "Místopředseda, Poslanecká sněmovna", "PSP10 sněmovna"),
    ("Andrej Babiš", "Předseda vlády, Vláda České republiky", "vláda premiér"),
    ("Petr Fiala", "Předseda vlády, Vláda České republiky", "vláda premiér"),
    ("Radim Fiala", "Předseda, Poslanecký klub SPD", "klub klubu"),
    ("Radim Fiala", "Předseda, Hospodářský výbor", "HV"),
    ("Aleš Juchelka", "Ministr práce a sociálních věcí, Vláda České republiky", ""),
    ("Jan Bartošek", "Ministr obrany, Vláda České republiky", ""),
    ("Jana Pastuchová", "Předseda, Stálá komise pro práci Kanceláře Poslanecké sněmovny", "SKPK"),
]


class CheckNamesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "votes.db"
        database = sqlite3.connect(path)
        database.executescript(SCHEMA + OFFICES)
        database.executemany(
            "INSERT INTO offices VALUES (1, ?, ?, ?, '2025', NULL, '2026', '', '')",
            [(name, office, f"{office} {more}") for name, office, more in HELD],
        )
        database.commit()
        database.close()
        self.check = NameCheck(path, ["Karel Haas", "Filip Turek", "Karel Petr"])

    def test_finds_mistakes(self) -> None:
        for text in [
            "Oznámil to předseda Sněmovny Tomio Nacher.",
            "Premiér Tomio Okamura navrhl zákon [k7f].",
            "Premiérem je **Tomio Okamura**.",
            "Patrik Nacher je předsedou Sněmovny.",
            "Podle ministra obrany Aleše Juchelky ano.",
            "Řekl to premiér Okamura.",
            "Ministrem obrany je od 23. února 2026 Aleš Juchelka.",
            "Předsedou klubu SPD je Tomio Okamura.",
            "Místopředseda Sněmovny Radim Fiala souhlasí.",
            "Předsedkyní Sněmovny je Jana Pastuchová.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(len(self.check.mistakes(text, "")), 1)

    def test_leaves_right_answers_alone(self) -> None:
        for text in [
            "Premiérem je Andrej Babiš od 9. prosince 2025; před ním byl premiérem Petr Fiala.",
            "Podle ministra práce a sociálních věcí Aleše Juchelky ano.",
            "Radim Fiala je předsedou hospodářského výboru a poslaneckého klubu hnutí SPD.",
            "Prezident odmítl jmenovat ministrem obrany Filipa Turka.",
            "Jana Pastuchová je předsedkyní Stálé komise pro práci Kanceláře Poslanecké sněmovny.",
            "Předsedkyně Jana Pastuchová a předseda Radim Fiala souhlasí.",  # of what isn't said
            "Stínový ministr obrany Karel Haas nesouhlasí.",
            "Citoval Karla Haase.",
            "Aleš Juchelka byl ministrem práce ve vládě Petra Fialy.",
            "Premiérem je od 9. prosince 2025 Andrej Babiš, do 15. 12. 2025 byl premiérem Petr Fiala.",
            "Místopředsedou SPD je Radim Fiala.",  # the data has no deputy chairs of parties
            "Prezident USA Donald Trump a předseda mediálního výboru Karel Haas.",  # we don't know these offices
            "Karel Petr Sněmovně vytkl postup.",
            "Prezident Petr Praze poděkoval.",
            "Karel Petr Karlu Haasovi odpověděl.",
            "Hlasování Sněmovny skončilo. Premiér Bartoš není v datech.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.check.mistakes(text, ""), [])

    def test_a_name_from_the_sources_is_fine(self) -> None:
        self.assertEqual(len(self.check.mistakes("Řekl to Karel Omáčka.", "")), 1)
        self.assertEqual(self.check.mistakes("Řekl to Karel Omáčka.", "podle Karla Omáčky"), [])

    def test_czech_endings(self) -> None:
        for word, name in [("Karla", "Karel"), ("Kottovi", "Kott"), ("Havránkovi", "Havránek"), ("Výborného", "Výborný"), ("Zuna", "Zůna")]:
            self.assertTrue(same(word, name), word)
        for word, name in [("Petr", "Pavel"), ("Nacher", "Okamura")]:
            self.assertFalse(same(word, name), word)


if __name__ == "__main__":
    unittest.main()

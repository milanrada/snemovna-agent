"""Run with: uv run -m unittest"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from snemovna.vote_topics import STAGES, add_topics, find_resolution
from snemovna.votes import SCHEMA

CALL = "Zahajuji hlasování. Kdo je pro? Kdo je proti?"
LAW = "Poslanecká sněmovna vyslovuje souhlas s vládním návrhem zákona o cenách, podle sněmovního tisku 163."


class ResolutionTest(unittest.TestCase):
    def test_stages(self) -> None:
        texts = {
            "approved": "Poslanecká sněmovna vyslovuje souhlas s návrhem poslanců Jana Nováka a Evy Malé na vydání zákona o lesích.",
            "original": "Poslanecká sněmovna schvaluje návrh zákona o lesích, ve znění, ve kterém byl postoupen Senátu.",
            "senate": "Poslanecká sněmovna vyslovuje souhlas s návrhem zákona o lesích, ve znění schváleném Senátem.",
            "veto": "Poslanecká sněmovna setrvává na zákonu o lesích.",
        }
        for stage, text in texts.items():
            with self.subTest(stage):
                self.assertEqual(find_resolution(f"Přednesu návrh: „{text}“ {CALL}"), (text, STAGES[stage]))

    def test_law_proposed_by_the_senate(self) -> None:
        self.assertIsNotNone(find_resolution("Poslanecká sněmovna vyslovuje souhlas se senátním návrhem zákona o volbách."))

    def test_only_whole_laws(self) -> None:
        for text in [
            "Poslanecká sněmovna schvaluje zasedací pořádek poslanců.",
            "Poslanecká sněmovna schvaluje základní údaje vládního návrhu zákona o rozpočtu.",
            "Nyní hlasujeme o pozměňovacím návrhu A1.",
        ]:
            self.assertIsNone(find_resolution(f"{text} {CALL}"))


class TopicsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.raw_dir = Path(folder.name)
        self.database = sqlite3.connect(":memory:")
        self.addCleanup(self.database.close)
        self.database.executescript(SCHEMA)

    def add_vote(self, id: int, votes_for: int, page: int | None = 2, cancelled: int = 0) -> None:
        self.database.execute(
            "INSERT INTO votes VALUES (?, 1, ?, '2026-04-15 00:24', 'Novela', ?, 68, 80, 1, ?, ?, NULL, NULL, NULL, NULL, NULL)",
            (id, id, votes_for, cancelled, page),
        )

    def add_page(self, page: int, text: str) -> None:
        path = self.raw_dir / "001" / f"s001{page:03}.htm"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(f"<!-- ex --><p>{text}</p><!-- sy -->".encode("windows-1250"))

    def topics(self) -> list[tuple]:
        add_topics(self.database, self.raw_dir)
        return self.database.execute("SELECT id, bill, repeated_by, said_before FROM votes ORDER BY id").fetchall()

    def test_repeated_vote(self) -> None:
        link = '<a href="/sqw/hlasy.sqw?G={}" id="h1">Hlasování číslo {}</a>, pro {}, proti 68.'
        self.add_page(1, LAW)  # the resolution is on the page before
        self.add_page(2, f"{CALL} {link.format(1, 1, 91)} Námitka. {CALL} {link.format(2, 2, 150)}"
                         f" Budeme znovu hlasovat o zákonu jako celku. {CALL} {link.format(3, 3, 90)}")  # fmt: skip
        self.add_vote(1, 91)
        self.add_vote(2, 150)
        self.add_vote(3, 90)
        first, objection, second = self.topics()
        self.assertEqual(first[:3], (1, 163, 3))
        self.assertEqual(objection, (2, None, None, "Námitka."))
        self.assertEqual(second[:3], (3, 163, None))

    def test_repeated_after_a_void_vote(self) -> None:
        link = '<a href="/sqw/hlasy.sqw?G={0}" id="h1">Hlasování číslo {0}</a>, pro 5, proti 68.'
        self.add_page(2, f"Vyslovuje nesouhlas. {CALL} {link.format(1)} Je zmatečné, ještě jednou. {CALL} {link.format(2)}"
                         f" Další návrh. {CALL} {link.format(3)}")  # fmt: skip
        self.add_vote(1, 5, cancelled=1)
        self.add_vote(2, 5)
        self.add_vote(3, 5)
        _, repeated, other = self.topics()
        self.assertIn("Vyslovuje nesouhlas. [that vote was void", repeated[3])
        self.assertEqual(other[3], "Další návrh.")

    def test_finds_an_unlinked_vote_by_its_totals(self) -> None:
        self.add_page(2, f"{LAW} {CALL} Hlasování číslo 173 (správně 4), pro hlasovalo 104, proti hlasovalo 68.")
        self.add_vote(4, 104, page=None)
        self.assertEqual(self.topics()[0][:3], (4, 163, None))


if __name__ == "__main__":
    unittest.main()

"""Run with: uv run -m unittest"""

import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from snemovna.offices import OfficeSearch, add_offices, party_chairs


def make_tables() -> dict[str, list[list[str]]]:
    return {
        "osoby": [["1", "", "Malá", "Eva"], ["2", "", "Malá", "Jana"], ["3", "", "Dávný", "Jan"], ["4", "", "Les", "Petr"], ["5", "", "Dub", "Jiří"], ["6", "", "Buk", "Ivo"], ["7", "", "Stálý", "Karel"], ["8", "", "Vrátná", "Iva"]],
        "organy": [
            ["172", "", "11", "PSP8", "Poslanecká sněmovna", "", "21.10.2017", "20.10.2021"],
            ["173", "", "11", "PSP9", "Poslanecká sněmovna", "", "09.10.2021", "08.10.2025"],
            ["174", "", "11", "PSP10", "Poslanecká sněmovna", "", "04.10.2025", ""],
            ["50", "", "5", "VládaČR", "Vláda České republiky", "", "17.12.2021", ""],
            ["60", "", "79", "SE", "Senát", "", "", ""],
            ["70", "", "7", "SKPK", "Stálá komise pro práci Kanceláře Poslanecké sněmovny", "", "", ""],
            ["80", "", "1", "ODS", "Poslanecký klub Občanské demokratické strany", "", "", ""],
        ],
        "funkce": [["500", "50", "", "Ministr financí"], ["501", "50", "", "Místopředseda vlády"], ["502", "50", "", "Předseda vlády"], ["503", "173", "", "Předseda"], ["504", "174", "", "Předseda"], ["505", "70", "", "Předseda"], ["506", "80", "", "Předseda"]],
        "zarazeni": [
            ["1", "174", "0", "2025-10-04 00", ""],
            ["1", "50", "0", "2025-12-15 09", ""],
            ["1", "500", "1", "2025-12-15 09", ""],
            ["1", "501", "1", "2025-12-15 09", ""],
            ["2", "500", "1", "2021-12-17 11", "2025-12-15 09"],
            ["5", "504", "1", "2025-11-05 11", ""],
            ["6", "505", "1", "2025-11-27 11", ""],
            ["6", "506", "1", "2025-11-27 11", ""],
            ["2", "503", "1", "2021-11-10 11", "2025-10-08 00"],
            ["3", "500", "1", "2013-01-01 00", "2014-01-01 00"],  # had nothing in this term
            ["4", "60", "0", "2010-01-01 00", ""],
            # A deputy in three terms in a row. The terms overlap for a few days, as on psp.cz.
            ["7", "172", "0", "2017-10-21 00", "2021-10-20 00"],
            ["7", "173", "0", "2021-10-09 00", "2025-10-08 00"],
            ["7", "174", "0", "2025-10-04 00", ""],
            # A deputy who wasn't in the Chamber for one term and came back.
            ["8", "172", "0", "2017-10-21 00", "2021-10-20 00"],
            ["8", "174", "0", "2025-10-04 00", ""],
        ],
    }  # fmt: skip


class OfficesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "votes.db"
        database = sqlite3.connect(path)
        add_offices(database, make_tables(), date(2026, 5, 1))
        database.commit()
        database.close()
        self.offices = OfficeSearch(path)
        self.addCleanup(self.offices.database.close)

    def test_who_holds_an_office_now_and_who_before(self) -> None:
        found, note = self.offices.find(None, "ministryně financí")
        self.assertIn("last FORMER holder", note)
        self.assertEqual(
            [result.text for result in found],
            [
                "Eva Malá\n- NOW (checked 2026-05-01), since 2025-12-15: Ministr financí, Vláda České republiky",
                "Jana Malá\n- FORMER, 2021-12-17 to 2025-12-15: Ministr financí, Vláda České republiky",
            ],
        )

    def test_a_deputy_prime_minister_isnt_the_prime_minister(self) -> None:
        self.assertEqual(self.offices.find(None, "předseda vlády")[0], [])
        self.assertEqual(len(self.offices.find(None, "místopředsedkyně vlády")[0]), 1)

    def test_the_chamber_itself_and_not_its_commission(self) -> None:
        names = [result.text.split("\n")[0] for result in self.offices.find(None, "předsedkyně Sněmovny")[0]]
        self.assertEqual(names, ["Jiří Dub", "Jana Malá"])
        self.assertIn("doesn't say that this person held", self.offices.find("Buk", "předseda Sněmovny")[1])
        self.assertEqual(len(self.offices.find(None, "předseda komise Sněmovny")[0]), 1)

    def test_a_party_and_its_club(self) -> None:
        for office, first, has_club in [("předseda strany ODS", "Martin Kupka", False), ("předseda ODS", "Martin Kupka", True), ("předseda klubu ODS", "Ivo Buk", True)]:
            with self.subTest(office=office):
                names = [result.text.split("\n")[0] for result in self.offices.find(None, office)[0]]
                self.assertEqual((names[0], "Ivo Buk" in names), (first, has_club))

    def test_the_link_shows_the_term_when_the_office_ended(self) -> None:
        found, note = self.offices.find("Jana Malá", None)
        self.assertIn("&o=10", found[0].link)
        self.assertIn("leading offices that ended", note)
        self.assertNotIn("leading offices", self.offices.find("Eva Malá", None)[1])
        self.assertIn("Předseda, Poslanecká sněmovna", found[1].text)
        self.assertIn("&o=9", found[1].link)

    def test_a_deputy_in_more_terms_in_a_row_started_in_the_first_one(self) -> None:
        for office in (None, "poslanec"):
            with self.subTest(office=office):
                self.assertIn("since 2017-10-21", self.line_now("Karel Stálý", office))

    def test_a_deputy_who_came_back_started_again(self) -> None:
        line = self.line_now("Iva Vrátná", None)
        self.assertIn("since 2025-10-04", line)
        self.assertNotIn("2017", line)

    def line_now(self, person: str, office: str | None) -> str:
        """What the LLM reads about the office the person has now"""
        lines = [line for result in self.offices.find(person, office)[0] for line in result.text.split("\n")]
        [now] = [line for line in lines if line.startswith("- NOW")]
        return now

    def test_everybody_with_the_surname(self) -> None:
        found, note = self.offices.find("mala", None)
        self.assertIn("Eva Malá, Jana Malá", note)
        self.assertEqual({result.text.split("\n")[0] for result in found}, {"Eva Malá", "Jana Malá"})

    def test_says_what_it_doesnt_know(self) -> None:
        for person, office, reason in [
            (None, None, "Give a person"),
            ("Les", None, "no senators"),
            ("Dávný", None, "Nobody called"),
            (None, "papež", "No office matches"),
            ("Eva Malá", "prezident", "doesn't say that this person held"),
        ]:
            with self.subTest(person=person, office=office):
                self.assertIn(reason, self.offices.find(person, office)[1])

    def test_former_deputies_as_current_stop_the_build(self) -> None:
        tables = make_tables()
        for id in range(1000, 1200):
            tables["osoby"].append([str(id), "", "X", "Y"])
            tables["zarazeni"].append([str(id), "174", "0", "2025-10-04 00", ""])
        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        with self.assertRaises(ValueError):
            add_offices(database, tables, date(2026, 5, 1))

    def test_list_of_party_chairs(self) -> None:
        """Every party has one chair now, and a new one starts when the old one ends."""
        parties: dict[str, list[tuple]] = {}
        for _, _, office, _, since, until, _, _, link in party_chairs():
            self.assertTrue(link.startswith("https://"))
            parties.setdefault(office, []).append((since, until))
        self.assertEqual(len(parties), 8)
        for office, periods in parties.items():
            with self.subTest(office=office):
                self.assertEqual([until for _, until in periods], [since for since, _ in periods[1:]] + [None])


if __name__ == "__main__":
    unittest.main()

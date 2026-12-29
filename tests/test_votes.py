"""Run with: uv run -m unittest"""

import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from snemovna.votes import build_database, describe, parse_table


def make_tables() -> dict[str, list[list[str]]]:
    """Two votes on one day. Between them Eva Malá leaves the club A for B."""
    vote = ["", "174", "1", "", "0", "05.01.2026", "", "", "", "0", "0", "2", "2", "N", "A", "Zákon**druhé čtení", ""]
    first, second = vote.copy(), vote.copy()
    first[0], first[3], first[6], first[7], first[8] = "10", "1", "10:00", "1", "1"
    second[0], second[3], second[6], second[7], second[8] = "11", "2", "15:00", "1", "0"
    return {
        "hl2025s": [first, second],
        "hl2025h1": [["1", "10", "A"], ["2", "10", "B"], ["1", "11", "@"], ["2", "11", "A"]],
        "hl2025h2": [],
        "hl2025v": [["10", "7", "0"]],
        "zmatecne": [["11"]],
        "omluvy": [["174", "1", "05.01.2026", "14:00", "18:00"]],
        "osoby": [["101", "", "Novák", "Jan"], ["102", "", "Malá", "Eva"]],
        "poslanec": [["1", "101", "", "", "174"], ["2", "102", "", "", "174"], ["3", "102", "", "", "173"]],
        "organy": [["50", "174", "1", "A", "Klub A"], ["51", "174", "1", "B", "Klub B"], ["52", "173", "1", "OLD", "Old"], ["174", "", "11", "PSP10", "Sněmovna", "", "04.10.2025", ""]],
        "funkce": [],
        "zarazeni": [
            ["101", "50", "0", "2025-10-08 00", ""],
            ["102", "52", "0", "2021-10-08 00", ""],
            ["102", "50", "0", "2025-10-08 00", "2026-01-05 12"],
            ["102", "51", "0", "2026-01-05 13", ""],
        ],
    }


class VotesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "votes.db"

    def build(self, tables: dict[str, list[list[str]]]) -> sqlite3.Connection:
        build_database(tables, self.path, self.path.parent, date(2026, 5, 1))
        database = sqlite3.connect(self.path)
        self.addCleanup(database.close)
        return database

    def test_club_and_excuse_at_the_time_of_the_vote(self) -> None:
        rows = self.build(make_tables()).execute("SELECT * FROM ballots ORDER BY vote_id, deputy_id").fetchall()
        self.assertEqual(rows, [(10, 1, "A", "for"), (10, 2, "A", "against"), (11, 1, "A", "excused"), (11, 2, "B", "for")])

    def test_last_day_in_a_club_counts(self) -> None:
        tables = make_tables()
        tables["zarazeni"][0][4] = "2026-01-05 00"
        clubs = self.build(tables).execute("SELECT DISTINCT club FROM ballots WHERE deputy_id = 1").fetchall()
        self.assertEqual(clubs, [("A",)])

    def test_describes_a_vote(self) -> None:
        database = self.build(make_tables())
        text = describe(database, 1, 1)
        self.assertIn("Zákon druhé čtení", text)
        self.assertIn("001schuz/s001007.htm", text)
        self.assertNotIn("CANCELLED", text)
        self.assertIn("CANCELLED", describe(database, 1, 2))
        self.assertIn("no vote 9", describe(database, 1, 9))

    def test_wrong_totals_keep_the_old_database(self) -> None:
        self.build(make_tables())
        old = self.path.read_bytes()
        tables = make_tables()
        tables["hl2025s"][0][7] = "5"
        with self.assertRaises(ValueError):
            build_database(tables, self.path, self.path.parent, date(2026, 5, 1))
        self.assertEqual(self.path.read_bytes(), old)

    def test_parses_czech_letters_and_empty_values(self) -> None:
        self.assertEqual(parse_table("1|Šťastný||\r\n".encode("windows-1250")), [["1", "Šťastný", ""]])


if __name__ == "__main__":
    unittest.main()

"""Who held which office and when: from psp.cz, and the chairs of parties from our own list.

The table is a part of data/votes.db and is built together with it, see votes.py.
"""

import re
import sqlite3
import tomllib
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from snemovna.search import to_words
from snemovna.vote_search import is_in, plain

PARTY_CHAIRS = Path(__file__).parent / "party_chairs.toml"
TERM_START = "2025-10-04"
OLD_TERM_END = "2025-10-08"  # the two terms overlap for a few days
MOST_DEPUTIES = 200
DEPUTY = "Poslanec, Poslanecká sněmovna"
LEADING = ("Předseda", "Ministr", "Místopředseda vlády")

# psp.cz's types of bodies. The Senate (79) is left out: its data still lists many former senators as current.
CHAMBER, GOVERNMENT, PRESIDENT, CLUB = "11", "5", "18", "1"
COMMITTEES = {"3", "2", "7"}  # also commissions and delegations
# In zarazeni: a member of a body, or somebody with a function in it.
MEMBER, FUNCTION = "0", "1"

# With more people than this the LLM has to ask more precisely.
MOST_PEOPLE = 40
# Other words people use for an office, and forms that the search can't connect because the words are short.
ALIASES = {
    CHAMBER: "sněmovna",
    GOVERNMENT: "vláda vlády vládě vládu",
    PRESIDENT: "hlava státu",
    CLUB: "klub klubu",
}
PARTY_ALIASES = {"KDU-ČSL": "lidovci", "STAN": "Starostové a nezávislí", "SPD": "Svoboda a přímá demokracie"}
# The Chamber and the government themselves, not a commission that has the Chamber in its name.
MAIN_BODIES = (", Poslanecká sněmovna", ", Vláda České republiky")
MAIN_WORDS = set(to_words("sněmovna vláda vlády vládě vládu"))
PARTY_CHAIR = "Předseda strany (hnutí)"
PARTY_WORDS = set(to_words("strana strany hnutí"))
IGNORED = set(to_words("a v ve na pro současný současná nynější bývalý bývalá nový nová české republiky ČR"))

SCHEMA = """
CREATE TABLE offices (
    person INTEGER,         -- psp.cz's id; empty for chairs of parties
    name TEXT NOT NULL,
    office TEXT NOT NULL,   -- "Ministr zemědělství, Vláda České republiky"
    words TEXT NOT NULL,    -- for the search
    since TEXT NOT NULL,    -- 2026-04-24, or only 2012 or 2019-04 if we don't know the day
    until TEXT,             -- empty if still in office
    checked TEXT NOT NULL,  -- the day the data is from
    label TEXT NOT NULL,
    link TEXT NOT NULL
);
"""

type Rows = list[list[str]]


def add_offices(database: sqlite3.Connection, tables: dict[str, Rows], downloaded: date) -> None:
    database.executescript(SCHEMA)
    rows = [*psp_offices(tables, downloaded), *party_chairs()]
    database.executemany("INSERT INTO offices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def psp_offices(tables: dict[str, Rows], downloaded: date) -> list[tuple]:
    """Offices of everyone who had one in this term, also their older ones."""
    bodies = {row[0]: row for row in tables["organy"]}
    functions = {row[0]: row for row in tables["funkce"]}
    names = {row[0]: f"{row[3]} {row[2]}" for row in tables["osoby"]}
    # "PSP9" until 2025-10-08: the profile has a separate page for each term.
    chambers = [row for row in bodies.values() if row[2] == CHAMBER and row[3].startswith("PSP")]
    terms = sorted((iso(row[7]) or "9999", int(row[3].removeprefix("PSP"))) for row in chambers)

    found = []
    for person, target, kind, since, until, *_ in tables["zarazeni"]:
        function = functions.get(target) if kind == FUNCTION else None
        body = bodies.get(function[1] if function else target)
        if body is None or (kind == FUNCTION and function is None):
            continue
        since, until = since[:10], until[:10] or None
        type, short, name = body[2:5]
        if type not in {CHAMBER, GOVERNMENT, PRESIDENT, CLUB} | COMMITTEES:
            continue
        if function and function[3].startswith("Ověřovatel"):
            continue
        # Members of the government and the president always have a function too.
        if not function and (type in {GOVERNMENT, PRESIDENT} or (type in COMMITTEES and until and until <= OLD_TERM_END)):
            continue
        role = function[3] if function else "Poslanec" if type == CHAMBER else "Člen"
        words = f"{role} {name} {short} {ALIASES.get(type, '')}" + (" premiér" if role == "Předseda vlády" else "")
        term = next(number for end, number in terms if (until or "9999") <= end)
        found.append((
            int(person), names[person], f"{role}, {name}", words, since, until, downloaded.isoformat(),
            f"{names[person]}, profil na psp.cz ({term}. volební období)",
            f"https://www.psp.cz/sqw/detail.sqw?id={person}&o={term}",
        ))  # fmt: skip
    active = {row[0] for row in found if row[5] is None or row[5] >= TERM_START}
    rows = list(dict.fromkeys(row for row in found if row[0] in active))  # the data has some rows twice
    deputies = {row[0] for row in rows if row[2].startswith("Poslanec,") and row[5] is None}
    if len(deputies) > MOST_DEPUTIES:
        raise ValueError(f"{len(deputies)} current deputies: the data has former ones as current")
    return rows


def party_chairs() -> list[tuple]:
    data = tomllib.loads(PARTY_CHAIRS.read_text())
    return [
        (
            None, chair["name"], f"{PARTY_CHAIR} {chair['party']}",
            f"Předseda šéf strana hnutí {chair['party']} {PARTY_ALIASES.get(chair['party'], '')}",
            chair["since"], chair.get("until"), data["checked"].isoformat(),
            f"{chair['name']}, předseda strany (hnutí) {chair['party']}", chair["link"],
        )
        for chair in data["chairs"]
    ]  # fmt: skip


def iso(day: str) -> str:
    """04.10.2025 → 2025-10-04"""
    return "-".join(reversed(day.split(".")))


class FoundOffices(BaseModel):
    """Offices of one person that one link proves, as text for the LLM"""

    model_config = ConfigDict(frozen=True)

    text: str
    label: str
    link: str


class OfficeSearch:
    def __init__(self, path: Path) -> None:
        self.database = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.database.row_factory = sqlite3.Row

    def find(self, person: str | None, office: str | None) -> tuple[list[FoundOffices], str]:
        """Who held the office, or what offices the person held, and a note for the LLM."""
        if not person and not office:
            return [], "Give a person or an office."
        rows = self.database.execute("SELECT * FROM offices ORDER BY until IS NOT NULL, until DESC, since DESC").fetchall()
        # From everyone's offices, so we know what the words mean before we look at one person.
        meant = {row["office"] for row in meant_offices(office, rows)} if office else set()
        notes = ["The data doesn't have offices in the Senate, so it can't say if somebody is a senator."] if person else []
        if person:
            wanted = set(re.findall(r"\w+", plain(person)))
            rows = [row for row in rows if wanted and wanted <= set(re.findall(r"\w+", plain(row["name"])))]
            if not rows:
                return [], (
                    f"Nobody called {person} is in the data. It has only people with an office in the Chamber or the government, "
                    "the president and chairs of parties since October 2025, no senators. Try search_speeches."
                )
            people = {(row["person"], row["name"]) for row in rows if row["person"]} or {(None, row["name"]) for row in rows}
            if len(people) > 1:
                names = ", ".join(sorted(name for _, name in people))
                notes.append(f"The name fits {len(people)} people: {names}. Answer about each one, or say that there are more.")
        if office:
            matches = [row for row in rows if row["office"] in meant]
            matches.sort(key=lambda row: not row["office"].startswith(PARTY_CHAIR))  # "předseda ODS" is first of all the party's chair
            if not person:  # older holders would be incomplete
                matches = [row for row in matches if row["until"] is None or row["until"] >= TERM_START]
                if not matches:
                    return [], f"No office matches {office}. This doesn't mean it doesn't exist. Offices in the Senate and outside the Chamber and the government aren't here: use search_speeches."
            elif not matches:
                notes.append(f"The data doesn't say that this person held the office {office}. These are the offices it has:")
            rows = matches or rows
            if not person:
                notes.append("These are the holders since October 2025. Earlier ones are not here.")
                if any(row["until"] for row in rows):
                    notes.append("In the answer, also name the last FORMER holder and the date of the change.")
        elif any(row["until"] and row["until"] > OLD_TERM_END and row["office"].startswith(LEADING) for row in rows):
            notes.append("In the answer, also give the leading offices that ended since October 2025, with the dates.")
        if len({row["name"] for row in rows}) > MOST_PEOPLE:
            return [], "Too many people match. Ask for a more precise office."
        if any("strany" in row["office"] for row in rows) and any("klub" in row["office"] and "Předseda" in row["office"] for row in rows):
            notes.append("The chair of a party and the chair of its club of deputies (poslanecký klub) are two different offices.")
        return group(rows), " ".join(notes)


def fits(office: str, words: str) -> bool:
    wanted = set(to_words(office)) - IGNORED
    return bool(wanted) and all(is_in(word, set(to_words(words))) for word in wanted)


def names_main_body(office: str, held: Iterable[tuple[str, str]]) -> bool:
    """True for "předseda Sněmovny", which also fits "Předseda, Stálá komise pro práci Kanceláře Poslanecké sněmovny".

    `held` are offices with their words for the search. If the Chamber's own office has all the words, it's the one that is meant.
    """
    if not MAIN_WORDS & set(to_words(office)):
        return False
    return any(name.endswith(MAIN_BODIES) and fits(office, words) for name, words in held)


def meant_offices(office: str, rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The offices that fit the words, without those that only have the same words in their name."""
    matches = [row for row in rows if fits(office, row["words"])]
    if names_main_body(office, [(row["office"], row["words"]) for row in matches]):
        return [row for row in matches if row["office"].endswith(MAIN_BODIES)]
    parties = [row for row in matches if row["office"].startswith(PARTY_CHAIR)]
    # "předseda strany ODS" isn't the chair of its club, but "předseda ODS" can be both.
    return parties if parties and PARTY_WORDS & set(to_words(office)) else matches


def group(rows: list[sqlite3.Row]) -> list[FoundOffices]:
    """One result for each link, because the reader checks it there."""
    links: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        links.setdefault(row["link"], []).append(row)
    return [
        FoundOffices(
            text="\n".join([same[0]["name"], *(f"- {period(row, rows)}: {row['office']}" for row in same)]),
            label=same[0]["label"],
            link=link,
        )
        for link, same in links.items()
    ]


def period(row: sqlite3.Row, rows: list[sqlite3.Row]) -> str:
    if row["until"]:
        return f"FORMER, {row['since']} to {row['until']}"
    start = unbroken_since(row, rows) if row["office"] == DEPUTY else row["since"]
    if start < row["since"]:
        return f"NOW (checked {row['checked']}), since {start} without a break (in this term since {row['since']})"
    return f"NOW (checked {row['checked']}), since {row['since']}"


def unbroken_since(row: sqlite3.Row, rows: list[sqlite3.Row]) -> str:
    """The start of the first of the terms in a row. psp.cz has one row for each term, and they overlap for a few days or touch."""
    start = row["since"]
    earlier = [old for old in rows if old["person"] == row["person"] and old["office"] == row["office"] and old["until"]]
    for old in sorted(earlier, key=lambda old: old["since"], reverse=True):
        if date.fromisoformat(old["until"]) + timedelta(days=1) >= date.fromisoformat(start):
            start = min(start, old["since"])
    return start

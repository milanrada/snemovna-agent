"""Download votes and offices from psp.cz and put them into a SQLite database.

Usage:
    uv run -m snemovna.votes           # download and build data/votes.db
    uv run -m snemovna.votes 37 428    # how the parties voted: session 37, vote 428

The files are described at https://www.psp.cz/sqw/hp.sqw?k=1302 (votes) and ?k=1301 (people).
"""

import argparse
import io
import os
import sqlite3
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv

from snemovna.download import PROJECT_DIR
from snemovna.offices import add_offices
from snemovna.vote_topics import add_topics

OPEN_DATA_URL = "https://www.psp.cz/eknih/cdrom/opendata"
ARCHIVES = ["hl-2025ps.zip", "poslanci.zip"]  # votes of this term; people and parties
OPEN_DATA_DIR = PROJECT_DIR / "data" / "open"
DATABASE = PROJECT_DIR / "data" / "votes.db"

TERM = "174"  # psp.cz's id of the Chamber elected in 2025
CLUB_TYPE = "1"
MEMBER = "0"

# In this term the data doesn't tell apart who abstained and who didn't press any button.
CHOICES = {"A": "for", "B": "against", "K": "abstained or did not vote", "@": "not logged in"}
EXCUSED = "excused"

SCHEMA = """
CREATE TABLE votes (
    id INTEGER PRIMARY KEY,
    session INTEGER NOT NULL,
    number INTEGER NOT NULL,        -- within the session
    voted_at TEXT NOT NULL,         -- 2026-12-02 20:15
    title TEXT NOT NULL,            -- the agenda item; many votes share one title
    votes_for INTEGER NOT NULL,
    votes_against INTEGER NOT NULL,
    votes_needed INTEGER NOT NULL,
    passed INTEGER NOT NULL,        -- 1 or 0
    cancelled INTEGER NOT NULL,     -- 1 if declared void
    transcript_page INTEGER,        -- where the chair announces it
    -- From the transcript, see vote_topics.py:
    said_before TEXT,               -- the end of what was said before the vote
    resolution TEXT,                -- only for votes on a whole law: the text they voted on
    stage TEXT,                     -- first vote, after the Senate or after a veto
    bill INTEGER,                   -- number of the bill (sněmovní tisk)
    repeated_by INTEGER REFERENCES votes (id),  -- the vote that replaced this one, only for whole laws
    UNIQUE (session, number)
);
CREATE TABLE deputies (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    link TEXT NOT NULL
);
CREATE TABLE ballots (
    vote_id INTEGER NOT NULL REFERENCES votes (id),
    deputy_id INTEGER NOT NULL REFERENCES deputies (id),
    club TEXT NOT NULL,             -- at the time of the vote
    choice TEXT NOT NULL,
    PRIMARY KEY (vote_id, deputy_id)
) WITHOUT ROWID;
CREATE INDEX ballots_by_deputy ON ballots (deputy_id);
"""

type Rows = list[list[str]]


def download_archives() -> None:
    OPEN_DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name in ARCHIVES:
        with urllib.request.urlopen(f"{OPEN_DATA_URL}/{name}", timeout=60) as response:
            (OPEN_DATA_DIR / name).write_bytes(response.read())


def update_votes(raw_dir: Path, today: date) -> None:
    download_archives()
    build_database(read_tables(), DATABASE, raw_dir, today)


def read_tables() -> dict[str, Rows]:
    """All tables in the archives by file name, e.g. "osoby"."""
    tables = {}
    for name in ARCHIVES:
        with zipfile.ZipFile(OPEN_DATA_DIR / name) as archive:
            for member in archive.namelist():
                tables[Path(member).stem] = parse_table(archive.read(member))
    return tables


def parse_table(content: bytes) -> Rows:
    """Each line is one row, and every value ends with "|"."""
    lines = io.StringIO(content.decode("windows-1250"))
    return [line.rstrip("\r\n").split("|")[:-1] for line in lines if line.strip()]


def build_database(tables: dict[str, Rows], path: Path, raw_dir: Path, downloaded: date) -> None:
    """Build a new database and only then replace the old one."""
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    database = sqlite3.connect(temporary)
    try:
        database.executescript(SCHEMA)
        fill(database, tables)
        check(database)
        add_offices(database, tables, downloaded)
        add_topics(database, raw_dir)
        database.commit()
    finally:
        database.close()
    temporary.replace(path)


def fill(database: sqlite3.Connection, tables: dict[str, Rows]) -> None:
    pages = {row[0]: int(row[1]) for row in tables["hl2025v"]}
    cancelled = {row[0] for row in tables["zmatecne"]}
    times: dict[str, datetime] = {}
    for row in tables["hl2025s"]:
        id, _, session, number, _, day, hour, votes_for, against, _, _, _, needed, _, result, title, *_ = row
        times[id] = datetime.strptime(f"{day} {hour}", "%d.%m.%Y %H:%M")
        database.execute(
            "INSERT INTO votes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL)",
            (
                int(id), int(session), int(number), f"{times[id]:%Y-%m-%d %H:%M}", " ".join(title.replace("**", " ").split()),
                int(votes_for), int(against), int(needed), result == "A", id in cancelled, pages.get(id),
            ),
        )  # fmt: skip

    names = {row[0]: f"{row[3]} {row[2]}" for row in tables["osoby"]}
    persons = {row[0]: row[1] for row in tables["poslanec"] if row[4] == TERM}
    database.executemany(
        "INSERT INTO deputies VALUES (?, ?, ?)",
        [(int(id), names[p], f"https://www.psp.cz/sqw/detail.sqw?id={p}") for id, p in persons.items()],
    )

    clubs = Clubs(tables)
    excuses = Excuses(tables["omluvy"])
    ballots = []
    # A term can have several files: hl2025h1, hl2025h2, …
    for name in sorted(name for name in tables if name.startswith("hl2025h")):
        for deputy, vote, letter in (row[:3] for row in tables[name]):
            is_excused = letter == "@" and excuses.covers(deputy, times[vote])
            choice = EXCUSED if is_excused else CHOICES[letter]
            ballots.append((int(vote), int(deputy), clubs.at(persons[deputy], times[vote]), choice))
    database.executemany("INSERT INTO ballots VALUES (?, ?, ?, ?)", ballots)


class Clubs:
    """Knows which club (the deputies of one party) a person belonged to at any time."""

    def __init__(self, tables: dict[str, Rows]) -> None:
        names = {row[0]: row[3] for row in tables["organy"] if row[1] == TERM and row[2] == CLUB_TYPE}
        self.memberships: dict[str, list[tuple[datetime, date, str]]] = defaultdict(list)
        for person, club, kind, start, end, *_ in tables["zarazeni"]:
            if kind == MEMBER and club in names:
                # psp.cz counts the whole last day, even if the time is given.
                last_day = date.fromisoformat(end[:10]) if end else date.max
                self.memberships[person].append((datetime.strptime(start, "%Y-%m-%d %H"), last_day, names[club]))

    def at(self, person: str, time: datetime) -> str:
        current = [(start, club) for start, last_day, club in self.memberships[person] if start <= time and time.date() <= last_day]
        return max(current)[1] if current else "no club"  # on the day of a change, the newer club


class Excuses:
    """Knows when a deputy was excused from the session."""

    def __init__(self, rows: Rows) -> None:
        self.times: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for term, deputy, day, start, end, *_ in rows:
            if term == TERM:
                # Without times the excuse is for the whole day.
                self.times[deputy, day].append((start or "00:00", end or "23:59"))

    def covers(self, deputy: str, time: datetime) -> bool:
        return any(start <= f"{time:%H:%M}" <= end for start, end in self.times[deputy, f"{time:%d.%m.%Y}"])


def check(database: sqlite3.Connection) -> None:
    """The official totals must match the votes of the single deputies."""
    wrong = database.execute("""
        SELECT session, number FROM votes LEFT JOIN ballots ON vote_id = id GROUP BY id
        HAVING votes_for != count(*) FILTER (WHERE choice = 'for')
            OR votes_against != count(*) FILTER (WHERE choice = 'against')
    """).fetchall()
    if wrong:
        raise ValueError(f"totals don't match in {len(wrong)} votes (session, number): {wrong[:5]}")


def describe(database: sqlite3.Connection, session: int, number: int) -> str:
    """One vote and how each club voted, as text."""
    vote = database.execute(
        """SELECT id, voted_at, title, votes_for, votes_against, passed, cancelled, transcript_page, said_before, resolution, stage,
            (SELECT number FROM votes AS later WHERE later.id = votes.repeated_by)
        FROM votes WHERE session = ? AND number = ?""",
        (session, number),
    ).fetchone()
    if vote is None:
        return f"There is no vote {number} in session {session}."
    id, voted_at, title, votes_for, against, passed, cancelled, page, said_before, resolution, stage, repeated_by = vote
    lines = [
        title or "(no title)",
        f"{voted_at}, {votes_for} for, {against} against: {'passed' if passed else 'did not pass'}"
        + (", but later CANCELLED" if cancelled else "")
        + (f", but REPLACED by vote {repeated_by}" if repeated_by else ""),
        f"Whole law, {stage}: {resolution}" if resolution else f"Said before the vote: …{said_before or '(unknown)'}",
        f"https://www.psp.cz/sqw/hlasy.sqw?G={id}",
    ]
    if page:
        lines.append(f"https://www.psp.cz/eknih/2025ps/stenprot/{session:03}schuz/s{session:03}{page:03}.htm")

    clubs: dict[str, Counter[str]] = defaultdict(Counter)
    for club, choice, count in database.execute(
        "SELECT club, choice, count(*) FROM ballots WHERE vote_id = ? GROUP BY club, choice", (id,)
    ):
        clubs[club][choice] = count
    columns = [*CHOICES.values(), EXCUSED]
    lines += ["", f"{'':10}" + "".join(f"{column:>{len(column) + 3}}" for column in columns)]
    for club, counts in sorted(clubs.items(), key=lambda item: -item[1].total()):
        lines.append(f"{club:10}" + "".join(f"{counts[column]:>{len(column) + 3}}" for column in columns))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Votes of the Chamber of Deputies.")
    parser.add_argument("vote", nargs="*", type=int, help="session and vote number, e.g. 37 428")
    args = parser.parse_args()
    if len(args.vote) not in (0, 2):
        parser.error("give a session and a vote number, or nothing")

    if not args.vote:
        load_dotenv(PROJECT_DIR / ".env")
        update_votes(PROJECT_DIR / os.environ["RAW_DIR"], date.today())
    elif not DATABASE.exists():
        parser.error("build the database first: uv run -m snemovna.votes")

    database = sqlite3.connect(DATABASE)
    if args.vote:
        print(describe(database, *args.vote))
    else:
        votes, last = database.execute("SELECT count(*), max(voted_at) FROM votes").fetchone()
        ballots = database.execute("SELECT count(*) FROM ballots").fetchone()[0]
        print(f"{votes:,} votes, {ballots:,} votes of single deputies, last one on {last}")
    database.close()


if __name__ == "__main__":
    main()

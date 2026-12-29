"""Find votes for the LLM: by topic, by date and by deputy.

Votes that were cancelled or repeated never come back as results, so they can't be quoted by mistake.
"""

import re
import sqlite3
import unicodedata
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from snemovna.search import WORD_START, to_words

# With more votes than this the LLM has to ask more precisely.
MOST_VOTES = 12
# How the parties voted is long, so it's left out of longer lists.
MOST_WITH_PARTIES = 5
# How many of the last votes on one agenda item we show if their transcript isn't out yet.
LAST_VOTES = 3

WHOLE_LAWS = "These are votes on whole laws. Check that the name of the law matches the question."
OTHER_VOTES = (
    "No vote on a whole law matches. These are other votes: proposed changes, procedure or resolutions. "
    "Don't present them as votes on the law itself. The agenda item is only the topic: PASSED means that the proposal "
    "described in the words before the vote passed, and that can be the opposite of the topic (a request for consent, "
    "and a proposal to refuse it). If those words don't say what was proposed, don't guess: use search_speeches."
)
NO_TRANSCRIPT = (
    "The transcript of these votes isn't in the data yet, so we don't know what each vote was about: the whole law, a change "
    "or procedure. You get only the last votes on each agenda item. In the answer, give the result of the last one, and say that "
    "without the transcript you can't tell if it was on the whole law. Never say that the law itself passed or didn't pass."
)
NEWER_VOTES = (
    "The votes marked UNKNOWN are newer and their transcript isn't in the data yet. If one is about the same law as the question, "
    "also give its result and say that you can't tell yet if it was on the whole law. Leave out those about something else."
)

CLUB_NAMES = {"ANO2011": "ANO", "MS": "Motoristé sobě", "TOP09": "TOP 09", "Nezařaz": "without a party club"}
# Words in almost every title, or that say nothing about the topic.
COMMON_WORDS = set(to_words("zákon zákona zákoně návrh návrhu novela vládní vlády hlasování sněmovna sněmovny o a na v ve z ze s se k pro proti do"))
# "návrhem poslanců Jana Nováka a Evy Malé na vydání": who proposed the law isn't its topic.
PROPOSERS = re.compile(r"návrhem poslan.*? na vydání", re.DOTALL)


class FoundVote(BaseModel):
    """One vote as text for the LLM, with a link for the reader"""

    model_config = ConfigDict(frozen=True)

    text: str
    label: str
    link: str


class VoteSearch:
    def __init__(self, path: Path) -> None:
        self.database = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.database.row_factory = sqlite3.Row
        # The time of the last vote, and of the last one we have a transcript for. Transcripts come out days after votes.
        self.last_vote, self.last_with_transcript = self.database.execute(
            "SELECT coalesce(max(voted_at), ''), coalesce(max(CASE WHEN said_before IS NOT NULL THEN voted_at END), '') FROM votes"
        ).fetchone()

    def find(
        self, topic: str | None, date_from: str | None, date_to: str | None, deputy: str | None
    ) -> tuple[list[FoundVote], str]:
        """The votes, and a note for the LLM: what they are, or why there are none."""
        if not topic and not date_from and not date_to:
            return [], "Give a topic or a date."
        deputies = self.find_deputies(deputy) if deputy else []
        if deputy and not deputies:
            return [], f"No deputy is called {deputy}."

        rows = self.database.execute(
            """SELECT * FROM votes WHERE cancelled = 0 AND repeated_by IS NULL
                AND substr(voted_at, 1, 10) BETWEEN ? AND ? ORDER BY voted_at, number""",
            (date_from or "0000", date_to or "9999"),
        ).fetchall()
        laws = best_matches([row for row in rows if row["resolution"]], topic)
        found = laws or best_matches([row for row in rows if not row["resolution"]], topic)
        note = WHOLE_LAWS if laws else OTHER_VOTES
        if waiting := [row for row in found if self.is_waiting(row)]:
            found, note = last_votes(waiting, LAST_VOTES), NO_TRANSCRIPT
        if not found:
            return [], "No vote matches. This doesn't mean there was none: try other words, or say that you didn't find it."
        if len(found) > MOST_VOTES:
            return [], f"{len(found)} votes match, which is too many. Add a more precise topic or a date."
        if not waiting and (newer := best_matches([row for row in rows if self.is_waiting(row)], topic)):
            found, note = found + last_votes(newer, 1), f"{note} {NEWER_VOTES}"
        bills = {row["bill"]: row["title"] for row in found if row["bill"]}
        if len(bills) > 1:
            names = "; ".join(f"bill {bill}: {title}" for bill, title in bills.items())
            note += f" They are about {len(bills)} different bills, so answer about each one that fits the question: {names}."
        if len(deputies) > 1:
            names = ", ".join(row["name"] for row in deputies)
            note += f" The name fits {len(deputies)} deputies: {names}. Answer about each one and say that there are more."
        with_parties = len(found) <= MOST_WITH_PARTIES
        return [self.describe(row, [d["id"] for d in deputies], with_parties) for row in found], note

    def is_waiting(self, row: sqlite3.Row) -> bool:
        """True if the vote is newer than our transcripts."""
        return row["voted_at"] > self.last_with_transcript

    def find_deputies(self, name: str) -> list[sqlite3.Row]:
        wanted = plain(name).split()
        everyone = self.database.execute("SELECT id, name FROM deputies").fetchall()
        return [row for row in everyone if wanted and set(wanted) <= set(plain(row["name"]).split())]

    def describe(self, row: sqlite3.Row, deputy_ids: list[int], with_parties: bool) -> FoundVote:
        result = "PASSED" if row["passed"] else "DID NOT PASS"
        lines = [
            f"Vote {row['number']} of session {row['session']}, {row['voted_at']}: {result}, "
            f"{row['votes_for']} for, {row['votes_against']} against ({row['votes_needed']} votes needed)",
            f"Agenda item: {row['title'] or 'unknown'}",
        ]
        if row["resolution"]:
            lines.append(f"Vote on the whole law ({row['stage']}): {row['resolution']}")
        elif self.is_waiting(row):
            lines.append("What it was about: UNKNOWN, the transcript isn't in the data yet")
        else:
            lines.append(f"Said just before the vote: …{row['said_before'] or '(unknown)'}")
        for old in self.database.execute("SELECT * FROM votes WHERE repeated_by = ?", (row["id"],)):
            lines.append(
                f"It replaced vote {old['number']} ({old['votes_for']} for, {old['votes_against']} against), which doesn't count."
            )
        if with_parties:
            lines.append(f"By party: {self.by_party(row['id'])}")
        lines += [f"Deputy {self.by_deputy(row['id'], id)}" for id in deputy_ids]
        day = "{2:d}. {1:d}. {0:d}".format(*map(int, row["voted_at"][:10].split("-")))
        return FoundVote(
            text="\n".join(lines),
            label=f"Hlasování č. {row['number']}, {row['session']}. schůze, {day}",
            link=f"https://www.psp.cz/sqw/hlasy.sqw?G={row['id']}",
        )

    def parties(self) -> dict[str, str]:
        """The party club of each deputy in the last vote they were a deputy for."""
        rows = self.database.execute(
            # Newer votes have higher ids.
            """SELECT name, club FROM ballots JOIN deputies ON deputies.id = deputy_id
            JOIN (SELECT deputy_id AS who, max(vote_id) AS last FROM ballots GROUP BY deputy_id) ON who = deputy_id AND last = vote_id"""
        )
        return {row["name"]: CLUB_NAMES.get(row["club"], row["club"]) for row in rows}

    def by_party(self, vote_id: int) -> str:
        parties: dict[str, list[str]] = defaultdict(list)
        for club, choice, count in self.database.execute(
            "SELECT club, choice, count(*) FROM ballots WHERE vote_id = ? GROUP BY club, choice ORDER BY club, count(*) DESC",
            (vote_id,),
        ):
            parties[CLUB_NAMES.get(club, club)].append(f"{count} {choice}")
        return "; ".join(f"{party}: {', '.join(counts)}" for party, counts in parties.items())

    def by_deputy(self, vote_id: int, deputy_id: int) -> str:
        ballot = self.database.execute(
            """SELECT name, club, choice FROM deputies
            LEFT JOIN ballots ON deputy_id = id AND vote_id = ? WHERE id = ?""",
            (vote_id, deputy_id),
        ).fetchone()
        if ballot["choice"] is None:
            return f"{ballot['name']}: was not a deputy at that time"
        return f"{ballot['name']} ({CLUB_NAMES.get(ballot['club'], ballot['club'])}): {ballot['choice']}"


def last_votes(rows: list[sqlite3.Row], most: int) -> list[sqlite3.Row]:
    """The last votes on one agenda item, or the last vote on each if there are more items. The rows go from the oldest."""
    items: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        items[row["title"]].append(row)
    if len(items) == 1:
        return rows[-most:]
    return sorted((votes[-1] for votes in items.values()), key=lambda row: row["voted_at"])


def best_matches(rows: list[sqlite3.Row], topic: str | None) -> list[sqlite3.Row]:
    """The votes that share the most words with the topic, and at least half of them."""
    words = set(to_words(topic or "")) - COMMON_WORDS
    if not words:
        return [] if topic else rows
    shares = []
    for row in rows:
        about = f"{row['title']} {PROPOSERS.sub('', row['resolution'] or row['said_before'] or '')}"
        about_words = set(to_words(about))
        shares.append(sum(is_in(word, about_words) for word in words) / len(words))
    best = max(shares, default=0)
    return [row for row, share in zip(rows, shares) if share == best and share >= 0.5]


def is_in(word: str, words: set[str]) -> bool:
    """Short words change their endings too (ceny, cenách), so their last letter doesn't have to match."""
    if len(word) >= WORD_START or word.isdigit():
        return word in words
    start = word[:-1] if len(word) == WORD_START - 1 else word
    return any(other.startswith(start) for other in words)


def plain(text: str) -> str:
    """Lower case without accents, so "vyborny" finds "Výborný"."""
    letters = unicodedata.normalize("NFD", text.lower())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))

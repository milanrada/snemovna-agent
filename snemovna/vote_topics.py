"""Find out what each vote was about, from what was said just before it.

The voting data only has the title of the agenda item, and many votes share one title.
Before the final vote on a law the chair reads a resolution, for example:
"Poslanecká sněmovna vyslovuje souhlas s vládním návrhem zákona o evidenci tržeb …, podle sněmovního tisku 189".
"""

import re
import sqlite3
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from snemovna.download import decode
from snemovna.page import BODY, to_text

SAID_BEFORE_LENGTH = 600
# The same resolution read again this soon means that the vote was repeated.
REPEATED_WITHIN = 5

VOTE_LINK = re.compile(r'<a href="/sqw/hlasy\.sqw\?G=(\d+)"[^>]*>')
VOTE_MARK = re.compile(r"⟦\d*⟧")
# The end of what is said before each vote: "Zahajuji hlasování. Kdo je pro? …"
CALL = re.compile(r"\s*(?:Zahajuji hlasování|(?:Takže |A )?(?:[Pp]tám se, )?[Kk]do je pro\b).*$", re.DOTALL)
# What is left of the previous vote: "Hlasování číslo 46, přihlášeno 147 poslanců, pro 58, proti 77."
PREVIOUS_RESULT = re.compile(r"^hlasování číslo \d+[^⟦]{0,200}?\bproti\b[^.]{0,40}\.\s*", re.IGNORECASE)

LAW = r"(?:návrh\w* )?(?:[^.;]{0,400}? na vydání )?(?:ústavní\w* )?zákon"
RESOLUTION = re.compile(
    r"Poslanecká sněmovna\s+(?:"
    rf"(?P<approved>vyslovuje souhlas (?:se? )?(?:vládním |senátním )?{LAW})"
    rf"|(?P<returned>schvaluje (?:vládní )?{LAW})"
    rf"|(?P<veto>setrvává na (?:\w+ )?{LAW})"
    r")[^“”\"]*",
    re.IGNORECASE,
)
AGAIN = re.compile(r"znovu[^.]{0,60}hlasov\w+[^.]{0,40}zákon\w* jako celk|znovu[^.]{0,40}zákon\w* jako celk", re.IGNORECASE)
BILL = re.compile(r"sněmovní(?:ho|m) tisku? (\d+)")

STAGES = {
    "approved": "first vote on the whole law",
    "senate": "version changed by the Senate",
    "original": "original version, again after the Senate",
    "veto": "again after the president's veto",
}


class Transcripts:
    """Finds what was said before a vote. Every vote in the text is marked with its id: ⟦89456⟧."""

    def __init__(self, raw_dir: Path) -> None:
        self.raw_dir = raw_dir
        self.page = lru_cache(maxsize=20)(self._read_page)

    def _read_page(self, session: int, page: int) -> str:
        path = self.raw_dir / f"{session:03}" / f"s{session:03}{page:03}.htm"
        body = BODY.search(decode(path.read_bytes()).replace("&nbsp;", " ")) if page > 0 and path.exists() else None
        return to_text(VOTE_LINK.sub(r"⟦\1⟧", body[1])).removesuffix("***").strip() if body else ""

    def find_page(self, session: int, announced: re.Pattern[str], first: int, last: int) -> int | None:
        """The page of a vote that the data doesn't link to a page."""
        return next((page for page in range(first, last + 1) if announced.search(self.page(session, page))), None)

    def before(self, vote_id: int, session: int, page: int, announced: re.Pattern[str]) -> str | None:
        """What was said between the previous vote and this one, at most since the previous page."""
        text = self.page(session, page)
        position = text.find(f"⟦{vote_id}⟧")
        if position < 0:
            match = announced.search(text)
            if match is None:
                return None
            position = match.start()
        said = f"{self.page(session, page - 1)} {text[:position]}"
        return PREVIOUS_RESULT.sub("", VOTE_MARK.split(said)[-1].strip())


def announcement(votes_for: int, against: int) -> re.Pattern[str]:
    """How the chair announces a result. By the totals, because the chair sometimes misreads the number of the vote."""
    return re.compile(rf"hlasování číslo \d+[^⟦]{{0,120}}?\bpro\b\D{{0,20}}{votes_for}\b\D{{0,20}}proti\D{{0,20}}{against}\b", re.IGNORECASE)


def find_resolution(said: str) -> tuple[str, str] | None:
    """The resolution about a whole law and its stage. The last one counts."""
    matches = list(RESOLUTION.finditer(said))
    if not matches:
        return None
    resolution = CALL.sub("", matches[-1][0]).strip()
    stage = matches[-1].lastgroup or ""
    if "ve znění schváleném Senátem" in resolution:
        stage = "senate"
    elif stage == "returned":
        stage = "original"
    return resolution, STAGES[stage]


def add_topics(database: sqlite3.Connection, raw_dir: Path) -> None:
    """Fill in said_before, resolution, stage, bill and repeated_by."""
    transcripts = Transcripts(raw_dir)
    sessions: dict[int, list[tuple[int, int, str, str, int, int, int, int | None]]] = defaultdict(list)
    for id, session, *rest in database.execute(
        "SELECT id, session, number, voted_at, title, votes_for, votes_against, cancelled, transcript_page FROM votes ORDER BY session, number"
    ).fetchall():
        sessions[session].append((id, *rest))

    for session, votes in sessions.items():
        pages = [page for *_, page in votes]
        # The last votes with a resolution: number → (id, day, title, resolution, stage, bill)
        recent: dict[int, tuple[int, str, str, str, str, int | None]] = {}
        void: tuple[str, str] | None = None  # (title, said before) of the vote just before, if it was declared void
        for index, (id, number, voted_at, title, votes_for, against, cancelled, page) in enumerate(votes):
            announced = announcement(votes_for, against)
            if page is None:
                first = next((p for p in reversed(pages[:index]) if p), 1)
                last = next((p for p in pages[index + 1 :] if p), first + 30)
                page = transcripts.find_page(session, announced, first, last)
            said = transcripts.before(id, session, page, announced) if page else None
            if said is None:
                void = None
                continue
            said_before = CALL.sub("", said)[-SAID_BEFORE_LENGTH:]
            if void and void[0] == title:  # the chair usually doesn't read the proposal again
                said_before = f"{void[1]} [that vote was void and is repeated] {said_before}"
            void = (title, said_before) if cancelled else None

            day = voted_at[:10]
            earlier = [
                (n, old) for n, old in recent.items() if number - n <= REPEATED_WITHIN and old[1] == day and old[2] == title
            ]
            found = find_resolution(said)
            if found:
                resolution, stage = found
                bill = int(match[1]) if (match := BILL.search(said, said.rfind(resolution))) else None
                repeated = [old for _, old in earlier if old[4:] == (stage, bill) and bill is not None]
            elif earlier and AGAIN.search(said):  # the chair didn't read it again
                repeated = [earlier[-1][1]]
                resolution, stage, bill = repeated[0][3:]
            else:
                repeated, resolution, stage, bill = [], None, None, None

            if resolution and stage:
                recent[number] = (id, day, title, resolution, stage, bill)
            for old in repeated:
                database.execute("UPDATE votes SET repeated_by = ? WHERE id = ?", (id, old[0]))
            database.execute(
                "UPDATE votes SET transcript_page = ?, said_before = ?, resolution = ?, stage = ?, bill = ? WHERE id = ?",
                (page, said_before, resolution, stage, bill, id),
            )

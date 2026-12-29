"""Check that a speech is from the day the answer says, and that everybody with a date has a source. No LLM, so it's free and always gives the same result.

"Oto Klempíř 12. února 2026 tvrdil… [k7f]" is wrong if k7f is his speech from 15 January.

It checks only dates that clearly say when somebody spoke: next to a word for speaking, or right after the speaker's name.
Other dates, such as "od 1. ledna 2027", are about something else, so it leaves them alone.
"""

import re
from datetime import date

from snemovna.check_speakers import SAID, find_claims, find_names, is_same_person

MONTHS = ["ledna", "února", "března", "dubna", "května", "června", "července", "srpna", "září", "října", "listopadu", "prosince"]
DATE = re.compile(rf"(?<!\d)(\d{{1,2}})\.\s*(?:({'|'.join(MONTHS)})|(\d{{1,2}})\.)(?:\s*(\d{{4}}))?", re.IGNORECASE)
# Up to four words without punctuation: "3. března 2026 ve Sněmovně řekl".
SAID_AFTER = re.compile(rf"(?:\s+\w+){{0,4}}?\s+(?:{SAID.pattern})\b", re.IGNORECASE)
SAID_BEFORE = re.compile(rf"\b(?:{SAID.pattern})(?:\s+(?:to|ve|v|na|Sněmovně|schůzi|dne|už|také))*\s+$", re.IGNORECASE)
# "Zdeněk Hřib (6. března a 8. září 2026)", "Jan Novák 3. března 2026", "podle Jana Nováka z 3. března"
NAME_BEFORE = re.compile(rf"\s*\(?(?:ze?\s+)?(?:dne\s+)?(?:{DATE.pattern}(?:\s+a\s+|,\s*))*", re.IGNORECASE)

# "Jan Novák (ANO, 2026), Eva Malá (8. září 2026)": in such a list nobody is quoted, so everybody needs a source.
WITH_YEAR = re.compile(r"\s*\([^()]*\b20\d\d\s*\)")


def wrong_dates(answer: str, speakers: dict[str, str], dates: dict[str, date], people: list[list[str]]) -> list[str]:
    """What is wrong, as text for the LLM. `speakers` and `dates` have the code of each speech, `people` are all names we know."""
    found = []
    for claim, codes in find_claims(answer):
        if not all(code in dates for code in codes):
            continue
        tokens = list(re.finditer(r"\w+|[^\w\s]", claim))
        names = [(tokens[start].start(), tokens[end - 1].end()) for start, end in find_names([token[0] for token in tokens], people)]
        matches = list(DATE.finditer(claim))
        for start, end in names:
            name = claim[start:end].split()
            if WITH_YEAR.match(claim, end) and not any(is_same_person(name, speakers[code].split()) for code in codes):
                sources = ", ".join(f"[{code}] is a speech by {speakers[code]}" for code in codes)
                found.append(f'"{" ".join(name)}" has a date but no source: {sources}. Give the right source, or leave this person out.')
        for match in matches:
            before = [(start, end) for start, end in names if end <= match.start()]
            is_after_name = bool(before) and bool(
                NAME_BEFORE.fullmatch(claim[before[-1][1] : match.start()]) or is_in_brackets(claim[before[-1][1] : match.end() + 1])
            )
            if not (is_after_name or SAID_AFTER.match(claim, match.end()) or SAID_BEFORE.search(claim[: match.start()])):
                continue
            theirs = codes
            if near := before[-1:] or names[:1]:
                name = claim[near[0][0] : near[0][1]].split()
                # Somebody else's words, quoted by the speaker, can be from another day.
                theirs = [code for code in codes if is_same_person(name, speakers[code].split())]
            # If the right day is there too, this one can be what they said: "Novák téhož dne řekl 18. června".
            if theirs and not any(is_same_day(other, dates[code]) for other in matches for code in theirs):
                sources = ", ".join(f"[{code}] is from {to_czech(dates[code])}" for code in theirs)
                found.append(f'"{match[0].strip()}" isn\'t the date of the source you gave: {sources}. Give the right date, or the right source.')
    return list(dict.fromkeys(found))


def is_in_brackets(text: str) -> bool:
    """ " (STAN, 27. 11. 2026)" right after a name"""
    return re.fullmatch(r"\s*\([^()]*\)", text) is not None


def is_same_day(match: re.Match, day: date) -> bool:
    """The year can be missing."""
    month = MONTHS.index(match[2].lower()) + 1 if match[2] else int(match[3])
    return (int(match[1]), month) == (day.day, day.month) and (not match[4] or int(match[4]) == day.year)


def to_czech(day: date) -> str:
    return f"{day.day}. {MONTHS[day.month - 1]} {day.year}"

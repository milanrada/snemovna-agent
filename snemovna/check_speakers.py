"""Check that a statement is by the person who really said it. No LLM, so it's free and always gives the same result.

"Marian Jurečka uvedl… [k7f]" is wrong if k7f is a speech by Monika Brzesková. Both people are real, so the check
of names can't find it.

It looks only at the last person who says something before the code of a source. If it doesn't understand the sentence,
or the source is a vote or an office, it says nothing.
"""

import re
from collections.abc import Iterator

from snemovna.check_names import is_name, same

# One or more codes in a row, such as [k7f][m2x] or [k7f, m2x].
CODE_GROUP = re.compile(r"(?:\s*\[[a-z0-9]{1,3}(?:\s*,\s*[a-z0-9]{1,3})*\])+")
# Only words for speaking. "Navrhl" or "odmítl" can be about somebody's acts, described by another speaker.
SAID = re.compile(
    r"(řek|uved|prohlás|vysvětl|zdůvodn|zdůrazn|upozorn|připom[ně]|namít|dodal|doplnil|popsal|argumentoval|odpověděl|tvrdil|zmínil"
    r"|říkal|ptal|zeptal|žádal|mluvil|přednes|zpochyb|kritizoval|vyslovil|vyjádřil|obhajoval|považoval|označil|slíbil)\w*"
    r"|tvrdí|říká|uvádí|namítá|ptá|žádá|považuje|kritizuje",
    re.IGNORECASE,
)
# "podle ministra práce Aleše Juchelky", but not "podle návrhu Aleše Juchelky"
TITLE = re.compile(r"(minist|poslan|předsed|místopředsed|premiér|vicepremiér|prezident|senát|slov|vyjádření)\w*", re.IGNORECASE)
# How many words can stand between the person and the word for speaking: "Jan Novák 3. března 2026 ve Sněmovně řekl".
MOST_BETWEEN = 7


def wrong_speakers(answer: str, speakers: dict[str, str], people: list[list[str]]) -> list[str]:
    """What is wrong, as text for the LLM. `speakers` has the code of each speech, `people` are all names we know."""
    found = []
    for claim, codes in find_claims(answer):
        if not all(code in speakers for code in codes):
            continue
        # The speakers of the sources that the claim names, and the sources whose speaker it doesn't name at all.
        words = to_words(claim)
        everybody = [words[first:end] for first, end in find_names(words, people)]
        unnamed = [code for code in codes if not any(is_same_person(name, speakers[code].split()) for name in everybody)]
        # "Novák uvedl…; Malá namítla… [k7f][m2x]": each part has its own speaker.
        for part in claim.split(";"):
            words = to_words(part)
            name = last_speaker(words, people)
            named = [words[first:end] for first, end in find_names(words, people)]
            # It's fine if the real speaker is named too, because then somebody is quoted: "Podle Dvořáka Babiš řekl".
            if name and unnamed and not any(is_same_person(one, speakers[code].split()) for one in named for code in codes):
                sources = ", ".join(f"[{code}] is a speech by {speakers[code]}" for code in codes)
                found.append(f'"{" ".join(name)}" didn\'t say this in the source you gave: {sources}. Say who really said it, or give the right source.')
    return list(dict.fromkeys(found))


def to_words(text: str) -> list[str]:
    return re.findall(r"\w+|[^\w\s]", text)


def find_claims(answer: str) -> Iterator[tuple[str, list[str]]]:
    """Each piece of text before the codes of its sources, and those codes."""
    for paragraph in answer.replace("*", "").split("\n"):
        start = 0
        for group in CODE_GROUP.finditer(paragraph):
            yield paragraph[start : group.start()], re.findall(r"[a-z0-9]+", group[0])
            start = group.end()


def last_speaker(words: list[str], people: list[list[str]]) -> list[str]:
    """The name of the last person who says something, or nothing."""
    names = find_names(words, people)
    last: tuple[int, list[str]] = (-1, [])
    for place, word in enumerate(words):
        if SAID.fullmatch(word):
            before = [(start, end) for start, end in names if end <= place and place - end <= MOST_BETWEEN and ";" not in words[end:place]]
            after = [(start, end) for start, end in names if start > place and is_title(words[place + 1 : start])]
            # "nastoupil Josef Nerušil, jak uvedla Helena Válková": the name right after the word is the speaker.
            for start, end in after[:1] or before[-1:]:
                last = max(last, (start, words[start:end]))
        elif word.lower() == "podle":
            for start, end in names:
                if start > place and is_title(words[place + 1 : start]):
                    last = max(last, (start, words[start:end]))
                    break
    return last[1]


def find_names(words: list[str], people: list[list[str]]) -> list[tuple[int, int]]:
    """Where the names of known people start and end. Also a surname alone."""
    found, place = [], 0
    while place < len(words):
        end = place
        while end < len(words) and is_name(words[end]):
            end += 1
        for start in range(place, end):
            if any(same(words[end - 1], person[-1]) and all(any(same(w, part) for part in person) for w in words[start:end]) for person in people):
                found.append((start, end))
                break
        place = max(end, place + 1)
    return found


def is_title(words: list[str]) -> bool:
    """Nothing, or a title such as "ministr práce a sociálních věcí". Also after "to": "Uvedl to ministr"."""
    if words and words[0] in {"to", "ho", "ji", "je"}:
        words = words[1:]
    return not words or (len(words) <= MOST_BETWEEN and bool(TITLE.fullmatch(words[0])) and all(word.isalpha() for word in words))


def is_same_person(name: list[str], person: list[str]) -> bool:
    return all(any(same(word, part) for part in person) for word in name)

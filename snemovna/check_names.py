"""Check names and offices in an answer against the official data. No LLM, so it's free and always gives the same result.

It finds two kinds of mistakes:
- a person who doesn't exist: "Tomio Nacher", mixed from Tomio Okamura and Patrik Nacher
- an office the person never had: "premiér Tomio Okamura"

It only reports what is wrong for sure. If it doesn't understand the words or know the person, it says nothing.
"""

import re
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from snemovna.offices import IGNORED, MAIN_BODIES, PARTY_WORDS, fits, names_main_body
from snemovna.search import to_words
from snemovna.vote_search import is_in, plain

TITLE = re.compile(
    r"(místo)?předsed(a|y|ou|ovi|o|ové|ů|kyn\w+)|premiér(a|em|ovi|e|k\w+)?|minist(r|ra|rem|rovi|ře|ři|rů|ry|ryn\w+)|prezident(a|em|ovi|e|k\w+)?",
    re.IGNORECASE,
)
IS = {"je", "byl", "byla", "jsou", "byli"}
# "odmítl jmenovat ministrem Filipa Turka", "kandidát na ministra": the person only might get the office.
MIGHT_GET_IT = re.compile(r"\b(jmenov|navrh|navrž|kandid|nesta|stát se|nebyl|není|kdyby|měl být|měla být|chtěl)", re.IGNORECASE)
TO_BE_SOMETHING = re.compile(r"\w+(em|ou|kyní)", re.IGNORECASE)
NOT_THE_OFFICE = re.compile(r"na|stínov\w+", re.IGNORECASE)
CITATIONS = re.compile(r"\s*\[[^\]]*\]")
# "Premiérem je od 9. prosince 2025 Andrej Babiš": without the date, the name follows the office.
DATE = re.compile(r"\s+(?:od|do) (?:\d{1,2}\. ?)?(?:\d{1,2}\. ?|[a-záčďéěíňóřšťúůýž]+ )?\d{4}\b")
# A dot after a number ("15. prosince") doesn't end a sentence.
SENTENCE_END = re.compile(r"(?<!\d)[.!?](?=\s)|\n")
MOST_OFFICE_WORDS = 10
# The data has only the chairs of parties, so a deputy chair counts only in one of these.
DEPUTY_CHAIR = re.compile(r"místopředs.*\b(vlád|sněmov|klub|výbor|komis|deleg)", re.IGNORECASE)
AND = {"a", "i"}
# Words with a capital that can follow a name: "Petr Pavel Sněmovně vytkl", where Pavel is a surname.
NOT_SURNAMES = set(to_words(
    "Sněmovna Sněmovně Senát Vláda Vládě Parlament Ústava Praha Praze Brno Ostrava Plzeň Česko Česká České Evropa Evropská Unie Ukrajina Rusko Slovensko "
    "Německo Polsko Izrael Piráti Pirátská Motoristé Starostové Občanská Hnutí Strana Ministerstvo Ústavní Nejvyšší Poslanecká"
))  # fmt: skip
# These words don't change which office it is.
EXTRA_WORDS = set(to_words("vládní koaliční opoziční parlamentní poslanec poslankyně"))


class NameCheck:
    """Loads everything at the start, so it can be used for many questions at once."""

    def __init__(self, database: Path, speakers: Iterable[str]) -> None:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        # Everything each person has held: the office and its words for the search.
        self.offices: dict[str, list[tuple[str, str]]] = {}
        for name, office, words in connection.execute("SELECT name, office, words FROM offices"):
            self.offices.setdefault(name, []).append((office, words))
        self.main_offices = {held for all_held in self.offices.values() for held in all_held if held[0].endswith(MAIN_BODIES)}
        deputies = [name for (name,) in connection.execute("SELECT name FROM deputies")]
        connection.close()
        self.people = [name.split() for name in {*self.offices, *deputies, *speakers}]
        self.first_names = {name[0] for name in self.people if len(name) > 1}
        self.office_words = {word for all_held in self.offices.values() for _, words in all_held for word in to_words(words)}

    def mistakes(self, answer: str, read: str) -> list[str]:
        """What is wrong, as text for the LLM. `read` is the question and everything the LLM got."""
        text = DATE.sub("", CITATIONS.sub("", answer).replace("*", ""))
        read_words = re.findall(r"\w+", read)
        found = []
        for sentence in SENTENCE_END.split(text):
            words = re.findall(r"\w+|[^\w\s]", sentence)
            found += self.unknown_names(words, read_words)
            found += self.wrong_offices(words, might_get_it=bool(MIGHT_GET_IT.search(sentence)))
        return list(dict.fromkeys(found))

    def unknown_names(self, words: list[str], read: list[str]) -> list[str]:
        found = []
        for before, first, last in zip(["", *words], words, words[1:]):
            if to_words(last) and to_words(last)[0] in NOT_SURNAMES:
                continue
            # "Adam Vojtěch Janu Novákovi odpověděl": Vojtěch is already the surname of Adam.
            if is_name(before) and any(follows(before, first, name) for name in self.people):
                continue
            if not is_name(first) or not is_name(last) or not self.is_first_name(first):
                continue
            is_known = any(follows(first, last, name) for name in self.people) or follows(first, last, read)
            if not is_known:
                found.append(f'"{first} {last}": nobody with this name is in the data or in your sources.')
        return found

    def wrong_offices(self, words: list[str], might_get_it: bool) -> list[str]:
        found = []
        for place, word in enumerate(words):
            if not TITLE.fullmatch(word) or (might_get_it and TO_BE_SOMETHING.fullmatch(word)):
                continue
            if place and NOT_THE_OFFICE.fullmatch(words[place - 1]):
                continue
            # "ministr práce Aleš Juchelka", "předsedou ODS je Martin Kupka"
            office, end = self.read_office(words, place)
            name = self.read_name(words, end)
            if not name and place and words[place - 1].lower() in IS:  # "Martin Kupka je předsedou ODS"
                start = place - 1
                while start > 0 and is_name(words[start - 1]) and not self.is_office_word(words[start - 1]):
                    start -= 1
                name = words[start : place - 1]
            if not name:
                continue
            if office.lower().startswith("místo") and not DEPUTY_CHAIR.match(office):
                continue
            if re.match(r"minist.*\bvlád\w+$", office, re.IGNORECASE):  # "ministr kultury ve vládě Petra Fialy"
                continue
            people = [person for person in self.offices if fits_name(name, person.split())]
            # If nobody has held it, we don't know the office: "předseda mediálního výboru".
            if not people or office.split()[-1] in AND:
                continue
            variants = self.variants(office)
            if not any(self.has_held(person, variants) for person in self.offices):
                continue
            if not any(self.has_held(person, variants) for person in people):
                found.append(f'"{office}: {" ".join(name)}": by the official data, this person has never held this office.')
        return found

    def variants(self, office: str) -> dict[str, bool]:
        """The words that prove the office, and if they mean the Chamber or the government itself.

        For "předseda výboru a klubu" the first one is enough. In "ministr práce a sociálních věcí", "a" is a part of the office."""
        words = [word for word in office.split() if to_words(word)[0] not in EXTRA_WORDS]
        if any(word.lower().startswith("klub") for word in words):  # "předseda klubu hnutí ANO"
            words = [word for word in words if to_words(word)[0] not in PARTY_WORDS]
        office = " ".join(words)
        first = re.split(r" (?:a|i) ", office)[0]
        return {words: names_main_body(words, self.main_offices) for words in (office, first)}

    def has_held(self, person: str, variants: dict[str, bool]) -> bool:
        return any(
            fits(words, held_words) and (office.endswith(MAIN_BODIES) or not is_main)
            for words, is_main in variants.items()
            for office, held_words in self.offices[person]
        )

    def read_office(self, words: list[str], start: int) -> tuple[str, int]:
        """The words of the office from its title on, and where they end."""
        end = start + 1
        while end < len(words) and end - start < MOST_OFFICE_WORDS and (words[end].lower() in IS or self.is_office_word(words[end])):
            end += 1
        # A hyphen is a part of KDU-ČSL.
        return " ".join(word for word in words[start:end] if word.lower() not in IS and word != "-"), end

    def read_name(self, words: list[str], start: int) -> list[str]:
        end = start
        while end < len(words) and is_name(words[end]):
            end += 1
        return words[start:end]

    def is_office_word(self, word: str) -> bool:
        if word == "-" or word in AND:
            return True
        if not word[0].isalnum() or (is_name(word) and self.is_first_name(word)):
            return False
        stem = to_words(word)[0]
        if stem in IGNORED or stem in self.office_words:
            return True
        return len(stem) > 2 and is_in(stem, self.office_words)

    def is_first_name(self, word: str) -> bool:
        return any(same(word, name) for name in self.first_names)


def is_name(word: str) -> bool:
    return len(word) > 2 and word[0].isupper() and word[1:].islower()


def same(word: str, name: str) -> bool:
    """The same name with another ending: Karla and Karel, Havránkovi and Havránek, Výborného and Výborný."""
    word, name = plain(word), plain(name)
    start = 0
    while start < min(len(word), len(name)) and word[start] == name[start]:
        start += 1
    return start >= max(3, min(len(word), len(name)) - 2) and max(len(word), len(name)) - start <= (4 if word.endswith("ovi") else 3)


def follows(first: str, last: str, words: list[str]) -> bool:
    return any(same(first, one) and same(last, two) for one, two in zip(words, words[1:]))


def fits_name(name: list[str], person: list[str]) -> bool:
    """Also only a surname, but then without another ending: Bartoš isn't Bartošek."""
    if len(name) == 1:
        return plain(name[0]) == plain(person[-1])
    return same(name[-1], person[-1]) and all(any(same(word, part) for part in person) for word in name)

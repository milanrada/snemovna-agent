"""Find everybody who said a word. For questions such as "who is for the legalization of cannabis?".

The search by meaning ranks whole parts of speeches by what they are about. So it misses somebody who says one important
sentence in a long speech about something else. This goes through all speeches and shows each person's best sentences.
"""

import re
from collections import Counter, defaultdict

from pydantic import BaseModel, ConfigDict

from snemovna.chunk import Chunk
from snemovna.search import WORD_START
from snemovna.vote_search import plain

MOST_SPEAKERS = 25
# Each party gets at least this many people, also above the limit. Otherwise the party that talks about a topic the most
# hides the others, and the answer has only one side.
LEAST_FOR_PARTY = 3
# How many passages of one person we show.
MOST_FOR_SPEAKER = 2
MOST_CHARACTERS = 450
# Czech words appear with other accents too (daň, daní), so every letter also matches its forms with an accent.
ACCENTS = {"a": "aá", "c": "cč", "d": "dď", "e": "eéě", "i": "ií", "n": "nň", "o": "oó", "r": "rř", "s": "sš", "t": "tť", "u": "uúů", "y": "yý", "z": "zž"}
SENTENCE = re.compile(r"[^.!?\n]+(?:[.!?]+(?!\s|$)[^.!?\n]*|(?<=\d)\.\s[^.!?\n]*)*[.!?]*")


class Mention(BaseModel):
    """What one person said, with the sentences around it"""

    model_config = ConfigDict(frozen=True)

    chunk: Chunk
    text: str
    # How many different words from the question it has.
    score: int
    # How many characters are between the topic and the nearest other word. "Kratom bych zakázal" says more than
    # a long sentence with both words far apart.
    distance: int

    @property
    def rank(self) -> tuple[int, int]:
        return self.score, -self.distance


class MentionSearch:
    """Loads everything at the start, so it can be used for many questions."""

    def __init__(self, chunks: list[Chunk], parties: dict[str, str] | None = None) -> None:
        """`parties` has the party of each deputy."""
        self.parties = parties or {}
        self.chunks = [chunk for chunk in chunks if chunk.is_searchable]

    def find(self, topic: str, about: str = "") -> tuple[list[Mention], str]:
        """The best sentences of each person, and a note for the LLM. One word of the topic is enough."""
        topics, others = to_patterns(topic), to_patterns(about)
        if not topics:
            return [], "Give at least one word of the topic."
        any_topic = to_regex(topics)
        # The topic's own words can say something about it too: "legalizace konopí".
        wanted = [to_regex([pattern]) for pattern in dict.fromkeys([*topics, *others])]

        by_speaker: dict[str, list[Mention]] = defaultdict(list)
        for chunk in self.chunks:
            if any_topic.search(chunk.content):
                by_speaker[chunk.speech.speaker.name].append(best_part(chunk, any_topic, wanted))
        for mentions in by_speaker.values():
            mentions.sort(key=lambda mention: (mention.rank, mention.chunk.speech.spoken_on), reverse=True)
        speakers = sorted(by_speaker, key=lambda name: by_speaker[name][0].rank, reverse=True)

        shown = self.pick(speakers)
        found = [mention for name in shown for mention in by_speaker[name][:MOST_FOR_SPEAKER]]
        if not found:
            return [], "Nobody said any of these words. Try others with the same meaning."
        note = (
            f"{len(speakers)} people said it. Below are the best sentences of each, not everything they said. "
            "Saying a word doesn't mean being for or against it: decide by what the sentence says, and use read_more if it isn't clear."
        )
        if left := len(speakers) - len(shown):
            note += f" {left} more people aren't shown because they match less. Use rarer words to see them."
        return found, note

    def pick(self, speakers: list[str]) -> list[str]:
        """The best speakers, and then the best ones of each party that has too few."""
        shown = speakers[:MOST_SPEAKERS]
        count = Counter(self.parties.get(name) for name in shown)
        for name in speakers[MOST_SPEAKERS:]:
            party = self.parties.get(name)
            if party and count[party] < LEAST_FOR_PARTY:
                count[party] += 1
                shown.append(name)
        return shown


def to_patterns(text: str) -> list[str]:
    """Each word as a pattern that also finds its other endings: "legalizace" finds "legalizovat"."""
    patterns = []
    for word in re.findall(r"\w+", plain(text)):
        if len(word) < 3:
            continue
        # The same rule as in the search of votes: the last letter of a short word doesn't have to match.
        start = word[:WORD_START] if len(word) >= WORD_START else word[: max(3, len(word) - 1)]
        patterns.append(r"\b" + "".join(f"[{ACCENTS.get(letter, letter)}]" for letter in start))
    return list(dict.fromkeys(patterns))


def to_regex(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(patterns), re.IGNORECASE)


def best_part(chunk: Chunk, topic: re.Pattern, wanted: list[re.Pattern]) -> Mention:
    """The sentence with the topic, and the ones next to it, that has the most of the wanted words, close together."""
    sentences = [part.strip() for part in SENTENCE.findall(chunk.content) if part.strip()]
    best: Mention | None = None
    for place, sentence in enumerate(sentences):
        before = " ".join(sentences[max(0, place - 1) : place])
        text = " ".join(sentences[max(0, place - 1) : place + 2])
        start = len(before) + 1 if before else 0
        for match in topic.finditer(sentence):
            here = start + match.start()
            part = text if len(text) <= MOST_CHARACTERS else around(text, here)
            others = [other.start() for pattern in wanted for other in pattern.finditer(text) if other.start() != here]
            mention = Mention(
                chunk=chunk,
                text=part,
                score=sum(bool(pattern.search(part)) for pattern in wanted),
                distance=min((abs(other - here) for other in others), default=MOST_CHARACTERS),
            )
            if best is None or mention.rank > best.rank:
                best = mention
    # The topic was found in the whole text, so it's in one of its sentences.
    assert best is not None
    return best


def around(text: str, place: int) -> str:
    """The part of a long text around a place in it."""
    start = max(0, place - MOST_CHARACTERS // 2)
    end = start + MOST_CHARACTERS
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")

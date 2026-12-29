"""Find chunks that share words with a question (BM25)."""

import re
from collections import Counter, defaultdict
from math import log

from snemovna.chunk import Chunk

# Usual BM25 values: how fast repeating a word stops helping, and how much long texts are penalized.
K1 = 1.5
B = 0.75
# Czech changes word endings (nedůvěra, nedůvěře), so we compare only the start of each word.
WORD_START = 5


class KeywordIndex:
    """Knows which chunks contain which word."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self.lengths: list[int] = []
        # word → [(number of the chunk, how many times it's there)]
        self.places: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for number, chunk in enumerate(chunks):
            words = to_words(chunk.search_text)
            self.lengths.append(len(words))
            for word, count in Counter(words).items():
                self.places[word].append((number, count))
        self.average_length = sum(self.lengths) / len(chunks)

    def search(self, question: str, limit: int = 5) -> list[Chunk]:
        """Return the best chunks, best first."""
        scores: dict[int, float] = defaultdict(float)
        for word in set(to_words(question)):
            places = self.places.get(word, [])
            # A rare word says more about what the chunk is about than a common one.
            rarity = log(1 + (len(self.chunks) - len(places) + 0.5) / (len(places) + 0.5))
            for number, count in places:
                length = self.lengths[number] / self.average_length
                scores[number] += rarity * count * (K1 + 1) / (count + K1 * (1 - B + B * length))
        best = sorted(scores, key=lambda number: scores[number], reverse=True)
        return [self.chunks[number] for number in best[:limit]]


def to_words(text: str) -> list[str]:
    return [word[:WORD_START] for word in re.findall(r"\w+", text.lower())]

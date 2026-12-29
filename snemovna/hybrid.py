"""Combine keyword search and search by meaning into one list (Reciprocal Rank Fusion, RRF).

Keyword search is strong on names, numbers and rare words; embeddings on meaning and synonyms.
RRF looks only at positions: a chunk gets 1 / (K + place) from each list, and the scores are added.
So a chunk that's 2nd in one list and 4th in the other beats one that's 3rd in just one.
"""

import sys
from collections import defaultdict

from snemovna.chunk import MAX_CHARS, Chunk
from snemovna.embed import EmbeddingIndex, load_model, load_vectors, vectors_folder
from snemovna.search import KeywordIndex

# The usual value. A bigger K makes the difference between 1st and 10th place smaller.
K = 60
# How many results to take from each search before combining.
DEPTH = 200


def combine(rankings: list[list[Chunk]]) -> list[Chunk]:
    """Merge several lists of results, best first. The lists must share the same Chunk objects."""
    scores: dict[int, float] = defaultdict(float)
    chunks: dict[int, Chunk] = {}
    for ranking in rankings:
        for place, chunk in enumerate(ranking, 1):
            scores[id(chunk)] += 1 / (K + place)
            chunks[id(chunk)] = chunk
    best = sorted(scores, key=lambda key: scores[key], reverse=True)
    return [chunks[key] for key in best]


class HybridIndex:
    """Searches both ways and combines the results."""

    def __init__(self, keyword: KeywordIndex, embedding: EmbeddingIndex) -> None:
        self.keyword = keyword
        self.embedding = embedding

    def search(self, question: str, limit: int = 5) -> list[Chunk]:
        rankings = [self.keyword.search(question, DEPTH), self.embedding.search(question, DEPTH)]
        return combine(rankings)[:limit]


def load_hybrid(chunks: list[Chunk], max_chars: int = MAX_CHARS) -> HybridIndex:
    """Prepare both searches. The vectors for this chunk size must exist."""
    if not chunks:
        sys.exit("There is no data yet. Download it first: uv run -m snemovna.update")
    vectors = load_vectors(chunks, vectors_folder(max_chars))
    numbers = [number for number, chunk in enumerate(chunks) if chunk.is_searchable]
    searchable = [chunks[number] for number in numbers]
    return HybridIndex(KeywordIndex(searchable), EmbeddingIndex(searchable, vectors[numbers], load_model()))

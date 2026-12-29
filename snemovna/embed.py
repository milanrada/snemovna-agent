"""Find chunks by meaning: an embedding model turns every text into a vector (a list of numbers).

Texts with similar meaning get vectors pointing in a similar direction, so search means
finding the chunk vectors closest to the question's vector.

Usage:
    uv run -m snemovna.embed                # vectors for chunks of 2,000 characters
    uv run -m snemovna.embed --chars 600    # vectors for smaller chunks

Every vector is saved under a hash of its text. So after new speeches are downloaded, only new or corrected texts
are computed. The first run takes about 2 hours; it saves its work in blocks and continues where it stopped.
"""

import argparse
import hashlib
import os
import random
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import numpy as np
import torch
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from snemovna.chunk import MAX_CHARS, Chunk
from snemovna.download import PROJECT_DIR

# Chosen by comparing three models on our questions, see notebooks/embeddings.ipynb.
MODEL = "microsoft/harrier-oss-v1-0.6b"
# The model was trained with an instruction in front of each question, but not of each text.
QUESTION_PROMPT = "web_search_query"
# The longest text the model reads; the rest is cut off (only a few long paragraphs are longer).
MAX_TOKENS = 1024
# How many chunks are saved together. Each block takes about a minute.
BLOCK_SIZE = 256
VECTORS_DIR = PROJECT_DIR / "data" / "vectors"


def load_model() -> SentenceTransformer:
    """Load the model, on the Mac's graphics chip (MPS) when there is one."""
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    # float16 uses half the memory of the default float32 and gives practically the same vectors.
    model = SentenceTransformer(MODEL, device=device, model_kwargs={"dtype": torch.float16})
    model.max_seq_length = MAX_TOKENS
    return model


def vectors_folder(max_chars: int) -> Path:
    """Vectors from another model or with other chunks don't fit together, so each has its own folder."""
    return VECTORS_DIR / f"harrier-0.6b-{max_chars}-by-text"


def text_hash(text: str) -> str:
    """The same text always has the same hash, and a changed one gets another."""
    return hashlib.sha256(text.encode()).hexdigest()


def build_vectors(chunks: list[Chunk], folder: Path, load: Callable[[], SentenceTransformer] = load_model) -> None:
    """Make vectors for the texts that don't have one yet, and save them in blocks."""
    folder.mkdir(parents=True, exist_ok=True)
    texts = {text_hash(chunk.search_text): chunk.search_text for chunk in chunks}
    known = saved_hashes(folder)
    # Similar lengths in one block waste less work on padding (short texts are filled up to the longest one).
    todo = sorted(texts.keys() - known, key=lambda key: (len(texts[key]), key))
    print(f"{len(texts) - len(todo)} of {len(texts)} texts already have a vector", flush=True)
    if not todo:
        return
    blocks = [todo[start : start + BLOCK_SIZE] for start in range(0, len(todo), BLOCK_SIZE)]
    # Mixed order of blocks, so the time left is a fair estimate.
    random.Random(1).shuffle(blocks)

    model = load()
    started = time.time()
    for done, hashes in enumerate(blocks, 1):
        block_texts = [texts[key] for key in hashes]
        # Short texts fit more at once into the graphics chip's memory.
        batch_size = 32 if len(block_texts[-1]) < 600 else 8
        vectors = model.encode(block_texts, batch_size=batch_size, normalize_embeddings=True)
        if not np.isfinite(vectors).all():
            raise ValueError(f"the block with {hashes[0]} has broken vectors")
        save_block(folder, hashes, vectors)
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()

        minutes_left = (time.time() - started) / done * (len(blocks) - done) / 60
        print(f"{time.strftime('%H:%M')}  {done}/{len(blocks)} blocks, about {minutes_left:.0f} min left", flush=True)


def save_block(folder: Path, hashes: list[str], vectors: np.ndarray) -> None:
    # Write to a temporary name first, so a stopped run never leaves half a file behind.
    temporary = folder / f"{hashes[0]}.tmp"
    with temporary.open("wb") as file:
        np.savez(file, hashes=np.array(hashes), vectors=vectors.astype(np.float32))
    temporary.rename(folder / f"{hashes[0]}.npz")


def saved_hashes(folder: Path) -> set[str]:
    found: set[str] = set()
    for path in folder.glob("*.npz"):
        with np.load(path) as block:
            found.update(block["hashes"].tolist())
    return found


def load_vectors(chunks: list[Chunk], folder: Path) -> np.ndarray:
    """Read the saved vectors, one row per chunk, in the same order as the chunks."""
    rows: dict[str, list[int]] = defaultdict(list)  # the same text can be in more chunks
    for number, chunk in enumerate(chunks):
        rows[text_hash(chunk.search_text)].append(number)
    result = np.zeros((len(chunks), 0), np.float32)
    for path in folder.glob("*.npz"):
        with np.load(path) as block:
            hashes, vectors = block["hashes"].tolist(), block["vectors"]
        if result.shape[1] == 0:
            result = np.zeros((len(chunks), vectors.shape[1]), np.float32)
        for key, vector in zip(hashes, vectors):
            # Texts that aren't in the data any more, such as old drafts, are skipped.
            for number in rows.pop(key, []):
                result[number] = vector
    if rows:
        raise ValueError(f"{len(rows)} texts have no vector yet, run: uv run -m snemovna.embed")
    return result


class EmbeddingIndex:
    """Finds the chunks whose meaning is closest to the question."""

    def __init__(
        self,
        chunks: list[Chunk],
        vectors: np.ndarray,
        model: SentenceTransformer,
        question_prompt: str | None = QUESTION_PROMPT,
    ) -> None:
        self.chunks = chunks
        self.vectors = vectors
        self.model = model
        # Other models expect other instructions, or none (used when comparing models).
        self.question_prompt = question_prompt

    def search(self, question: str, limit: int = 5) -> list[Chunk]:
        """Return the best chunks, best first."""
        vector = self.model.encode(question, prompt_name=self.question_prompt, normalize_embeddings=True)
        # All vectors have length 1, so multiplying gives the cosine similarity: 1 means the same direction.
        similarities = self.vectors @ vector.astype(np.float32)
        best = np.argsort(-similarities)[:limit]
        return [self.chunks[number] for number in best]


def keep_awake() -> None:
    """Keep the Mac awake until this program ends."""
    if sys.platform == "darwin":
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def main() -> None:
    from snemovna.evaluate import load_chunks  # here, because evaluate also imports this file

    parser = argparse.ArgumentParser(description="Make vectors for all chunks.")
    parser.add_argument("--chars", type=int, default=MAX_CHARS, help="the longest chunk, in characters")
    chars = parser.parse_args().chars

    load_dotenv(PROJECT_DIR / ".env")
    keep_awake()
    build_vectors(load_chunks(chars), vectors_folder(chars))


if __name__ == "__main__":
    main()

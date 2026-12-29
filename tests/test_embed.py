"""Run with: uv run -m unittest"""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from snemovna.embed import build_vectors, load_vectors
from tests.test_prompt import make_chunks


class FakeModel:
    """Turns a text into two numbers, and remembers what it was asked for."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def encode(self, texts: list[str], **_) -> np.ndarray:
        self.seen += [text.split("\n")[-1] for text in texts]
        return np.array([[len(text), ord(text[-1])] for text in texts], np.float32)


class EmbedTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "vectors"

    def build(self, contents: list[str]) -> tuple[list[str], list[str]]:
        """What had to be computed, and the last letter that each chunk's vector stands for."""
        model, chunks = FakeModel(), make_chunks(1, "Jan Novák", contents)
        with redirect_stdout(io.StringIO()):  # the progress would mix with the test results
            build_vectors(chunks, self.folder, lambda: model)
        return sorted(model.seen), [chr(int(row[1])) for row in load_vectors(chunks, self.folder)]

    def test_computes_only_new_and_changed_texts(self) -> None:
        self.assertEqual(self.build(["a", "b", "c"]), (["a", "b", "c"], ["a", "b", "c"]))
        self.assertEqual(self.build(["a", "b", "c"]), ([], ["a", "b", "c"]))
        # A new text in the middle moves the others, and "c" was corrected to "x".
        self.assertEqual(self.build(["a", "n", "b", "x"]), (["n", "x"], ["a", "n", "b", "x"]))
        self.assertEqual(self.build(["b"]), ([], ["b"]))

    def test_the_same_text_is_computed_once(self) -> None:
        self.assertEqual(self.build(["a", "b", "a"]), (["a", "b"], ["a", "b", "a"]))

    def test_says_when_a_vector_is_missing(self) -> None:
        self.build(["a"])
        with self.assertRaisesRegex(ValueError, "2 texts have no vector"):
            load_vectors(make_chunks(1, "Jan Novák", ["a", "b", "c"]), self.folder)


if __name__ == "__main__":
    unittest.main()

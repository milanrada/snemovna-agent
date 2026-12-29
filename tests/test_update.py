"""Run with: uv run -m unittest"""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from snemovna import update
from snemovna.update import read_state, run_steps
from tests.test_prompt import make_chunks


class UpdateTest(unittest.TestCase):
    def test_one_failed_step_does_not_stop_the_others(self) -> None:
        done: list[str] = []

        def fail() -> None:
            raise OSError("psp.cz is down")

        with redirect_stdout(io.StringIO()) as output:
            failed = run_steps({"a": lambda: done.append("a"), "b": fail, "c": lambda: done.append("c")})
        self.assertEqual((failed, done), (["b"], ["a", "c"]))
        self.assertIn("psp.cz is down", output.getvalue())

    def test_state_without_votes(self) -> None:
        chunks = make_chunks(1, "Jan Novák", ["a", "b"])
        with tempfile.TemporaryDirectory() as folder, patch.object(update, "DATABASE", Path(folder) / "votes.db"):
            state = read_state(chunks)
            self.assertEqual((state.speeches, state.votes, state.last_vote), (1, 0, "none"))
            self.assertEqual(state.last_speech, chunks[0].speech.spoken_on.isoformat())
            self.assertEqual(read_state([]).last_speech, "none")


if __name__ == "__main__":
    unittest.main()

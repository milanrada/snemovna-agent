"""Run with: uv run -m unittest"""

import tempfile
import unittest
from pathlib import Path

from snemovna.judge import CHECKS, Judgement
from snemovna.judge_answers import JudgedAnswer
from snemovna.report import compare, measure, worth_a_look
from snemovna.saved_answer import SavedAnswer
from snemovna.trace import ModelCall, Trace, TraceStore


def make_trace(question: str = "Kdo?", dollars: float | None = 0.002, **changes) -> Trace:
    call = ModelCall(
        seconds=2, input_tokens=10_000, cached_tokens=5000, cache_write_tokens=0, output_tokens=900, thinking_tokens=0, dollars=dollars
    )
    values = dict(
        run="a", version="v1", model="openai/gpt-6-luna", question=question, answer="Eva [1].", error=None, is_complete=True,
        gave_up=False, seconds=3, calls=[call], lookups=[], mistakes=[], read=["x", "y"], cited=["x"],
    )  # fmt: skip
    return Trace(**(values | changes))


def make_judged(question: str, failed: str | None) -> JudgedAnswer:
    answer = SavedAnswer(question=question, expected="Eva", answer="Eva [1].", is_complete=True, steps=[], sources={1: "x"})
    verdict = {name: {"reason": "", "passed": name != failed} for name in CHECKS}
    return JudgedAnswer(answer=answer, problems=[], judgement=Judgement.model_validate({"verdict": verdict, "dollars": 0.01}))


class ReportTest(unittest.TestCase):
    def test_measures_a_run(self) -> None:
        traces = [
            make_trace(),
            make_trace(dollars=0.004, seconds=5, mistakes=["x"]),
            make_trace(seconds=10, mistakes=["x"], gave_up=True),
            make_trace(answer=None, error="TimeoutError: late", is_complete=False, seconds=120),
        ]
        rows = measure(traces, [make_judged("Kdo?", None), make_judged("Kdo?", "correct")])
        self.assertEqual(rows["per 1,000 answers"], "$2.50")
        self.assertEqual([rows[f"  {name}"] for name in ("new text", "from cache", "writing")], ["50%", "5%", "45%"])
        self.assertEqual((rows["typical answer"], rows["slowest answer"]), ("7.5 s", "120.0 s"))
        self.assertEqual([rows[name] for name in ("mistake corrected", "gave up", "cut off", "failed")], ["1 of 4", "1 of 4", "0 of 4", "1 of 4"])
        self.assertEqual((rows["good"], rows["  correct"], rows["  fair"]), ("1 of 2", "1 of 2", "2 of 2"))
        self.assertIn("late", worth_a_look(traces))

    def test_counts_refused_questions(self) -> None:
        """S9: refused questions are counted and listed, and records from before the gatekeeper can be read."""
        old = Trace.model_validate(make_trace().model_dump(exclude={"refused"}))
        traces = [old, make_trace("Kdy?"), make_trace("Napiš mi script kalkulačky", refused=True)]
        self.assertEqual(measure(traces, [])["refused"], "1 of 3")
        self.assertRegex(worth_a_look(traces), r"Refused:\n  Napiš mi script kalkulačky")
        self.assertNotIn("Refused", worth_a_look(traces[:2]))
        self.assertIs(old.refused, False)

    def test_an_unknown_price_isnt_zero(self) -> None:
        rows = measure([make_trace(), make_trace(dollars=None, model="new")], [])
        self.assertEqual((rows["per 1,000 answers"], rows["  writing"], rows["QUALITY (judge)"]), ("unknown", "unknown", "not judged"))

    def test_compares_only_shared_questions(self) -> None:
        before, after = [make_trace("Kdo?"), make_trace("Kdy?", dollars=1)], [make_trace("Kdo?", dollars=0.001)]
        text = compare(["a", "b"], [before, after], [[], []])
        self.assertIn("1 shared questions, 1 left out", text)
        self.assertRegex(text, r"per 1,000 answers +\$2\.00 +\$1\.00")
        self.assertIn("can't be compared", compare(["a", "b"], [before, [make_trace("Proč?")]], [[], []]))

    def test_lists_runs(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = TraceStore(Path(folder) / "traces.db")
            self.assertEqual(store.runs(), {})
            for run in ("b", "a", "a"):
                store.save(make_trace(run=run))
            self.assertEqual(list(store.runs().items()), [("b", 1), ("a", 2)])


if __name__ == "__main__":
    unittest.main()

"""Run with: uv run -m unittest"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from snemovna.trace import Trace, TraceStore, record_call


def make_usage(**more) -> SimpleNamespace:
    details = SimpleNamespace(cached_tokens=6000, cache_write_tokens=2000)
    return SimpleNamespace(prompt_tokens=10_000, completion_tokens=1000, prompt_tokens_details=details, **more)


class TraceTest(unittest.TestCase):
    def test_calculates_the_price_only_if_nobody_sent_it(self) -> None:
        # 2,000 normal + 6,000 cached + 2,000 written + 1,000 out
        self.assertAlmostEqual(record_call("openai/gpt-6-luna", make_usage(), 1).dollars, 0.0002 + 0.00006 + 0.00025 + 0.0005)
        self.assertEqual(record_call("openai/gpt-6-luna", make_usage(cost=0.5), 1).dollars, 0.5)
        self.assertIsNone(record_call("unknown", make_usage(), 1).dollars)

    def test_saves_and_loads_one_run(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = TraceStore(Path(folder) / "new" / "traces.db")
            traces = [
                Trace(
                    run=run, version="v", model="m", question="Kdo?", answer="Eva", error=None, is_complete=True, gave_up=False,
                    seconds=1, calls=[record_call("m", make_usage(), 1)], lookups=[], mistakes=[], read=[], cited=[],
                )
                for run in ("a", "b")
            ]  # fmt: skip
            for trace in traces:
                store.save(trace)
            self.assertEqual(store.load("a"), traces[:1])

    def test_a_broken_store_doesnt_raise(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = TraceStore(Path(folder))  # a folder, not a file
            store.save(Trace(run="a", version="v", model="m", question="?", answer=None, error="x", is_complete=False,
                             gave_up=False, seconds=1, calls=[], lookups=[], mistakes=[], read=[], cited=[]))  # fmt: skip


if __name__ == "__main__":
    unittest.main()

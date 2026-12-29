"""Run with: uv run -m unittest"""

import tempfile
import unittest
from collections.abc import Iterator
from contextlib import closing
from datetime import date
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

from fastapi.testclient import TestClient

from snemovna.agent import Citation
from snemovna.answer import Answer
from snemovna.check_question import QuestionNotChecked
from snemovna.hybrid import load_hybrid
from snemovna.server import MOST_AT_ONCE, MOST_BYTES, DataState, create_app
from snemovna.spending import MOST_FOR_ANSWER, SpendingLimit

KEY = {"X-Access-Key": "secret"}
CITATIONS = [Citation(label="Jan Novák", link="https://www.psp.cz/a"), Citation(label="Eva Malá", link="https://www.psp.cz/b")]


class ServerTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "spending.db"
        self.asked: list[str] = []
        self.result: Answer | Exception = Answer(
            model="m", text="Ano [2].", is_complete=True, dollars=0.002, seconds=1, input_tokens=1, output_tokens=1, thinking_tokens=0
        )  # fmt: skip
        self.limit = SpendingLimit(1, self.path)
        self.client = self.make_client()

    def make_client(self) -> TestClient:
        def ask(question: str):
            self.asked.append(question)
            return SimpleNamespace(citations=CITATIONS, calls=[SimpleNamespace(dollars=0.002)]), self.result

        return TestClient(create_app(ask, DataState(last_speech=date(2026, 12, 18), last_vote=date(2026, 12, 17)), "secret", self.limit))

    def ask(self, question: str = "Kdo je kdo?"):
        return self.client.post("/api/ask", json={"question": question}, headers=KEY)

    def spent(self) -> float:
        with closing(self.limit.connect()) as database:
            return database.execute("SELECT coalesce(sum(dollars), 0) FROM spending").fetchone()[0]

    def test_answers_with_the_cited_sources(self) -> None:
        reply = self.ask("  Kdo je kdo?  ")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["sources"], [{"number": 2, "label": "Eva Malá", "link": "https://www.psp.cz/b"}])
        self.assertEqual(self.asked, ["Kdo je kdo?"])
        self.assertAlmostEqual(self.spent(), 0.002)

    def test_needs_the_key(self) -> None:
        for headers in ({}, {"X-Access-Key": "wrong"}, {"X-Access-Key": "ž".encode()}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.get("/api/state", headers=headers).status_code, 401)
                self.assertEqual(self.client.post("/api/ask", json={"question": "Kdo?"}, headers=headers).status_code, 401)
        self.assertEqual((self.asked, self.spent()), ([], 0))

    def test_refuses_empty_and_long_questions(self) -> None:
        for question in ("", "   ", "a" * 501):
            self.assertEqual(self.ask(question).status_code, 422)
        self.assertEqual(self.asked, [])

    def test_refuses_huge_requests_without_reading_them(self) -> None:
        """Somebody without the key sends gigabytes. The server must not read them into memory."""
        read = []

        def body() -> Iterator[bytes]:
            for _ in range(3):
                read.append(1)
                yield b"a" * MOST_BYTES

        size = {"Content-Length": str(3 * MOST_BYTES)}
        self.assertEqual(self.client.post("/api/ask", content=body(), headers=size).status_code, 413)
        self.assertEqual(self.client.post("/api/ask", content=body()).status_code, 411)  # it doesn't say how long it is
        self.assertEqual(self.client.post("/api/ask", content=b"{}", headers={"Content-Length": "-1"}).status_code, 411)
        self.assertEqual(read, [])
        # The longest allowed question, with every letter written as \u017e, still fits.
        self.assertEqual(self.ask("ž" * 500).status_code, 200)

    def test_stops_at_the_daily_limit(self) -> None:
        self.limit.dollars_a_day = MOST_FOR_ANSWER + 0.003
        self.assertEqual([self.ask().status_code for _ in range(4)], [200, 200, 429, 429])
        self.assertEqual(len(self.asked), 2)

    def test_a_new_day_starts_from_zero(self) -> None:
        with closing(self.limit.connect()) as database:
            database.execute("INSERT INTO spending VALUES ('old', '2020-01-01', 100)")
        self.assertEqual(self.ask().status_code, 200)

    def test_a_failed_answer_keeps_the_money_aside(self) -> None:
        self.result = OSError("secret details")
        reply = self.ask()
        self.assertEqual(reply.status_code, 502)
        self.assertNotIn("secret", reply.text)
        self.assertAlmostEqual(self.spent(), MOST_FOR_ANSWER)

    def test_a_failed_gatekeeper_costs_little(self) -> None:
        """S8: a short outage of the gatekeeper doesn't use up the daily limit."""
        for error, spent in [
            (QuestionNotChecked("secret details"), 0.001),
            (QuestionNotChecked("nonsense", dollars=0.0002), 0.0012),
            (OSError("something else"), 0.0012 + MOST_FOR_ANSWER),
        ]:
            with self.subTest(error=error):
                self.result = error
                reply = self.ask()
                self.assertEqual((reply.status_code, reply.json()["detail"]), (502, "Odpověď se nepodařilo získat. Zkuste to prosím znovu."))
                self.assertAlmostEqual(self.spent(), spent)

    def test_too_many_at_once(self) -> None:
        arrived, go_on = [Event() for _ in range(MOST_AT_ONCE)], Event()
        waiting = iter(arrived)

        def ask(question: str):
            next(waiting).set()
            go_on.wait(5)
            return SimpleNamespace(citations=CITATIONS, calls=[]), self.result

        client = TestClient(create_app(ask, DataState(last_speech=date(2026, 1, 1), last_vote=date(2026, 1, 1)), "secret", self.limit))
        threads = [Thread(target=client.post, args=("/api/ask",), kwargs={"json": {"question": "Kdo?"}, "headers": KEY}) for _ in arrived]
        for thread in threads:
            thread.start()
        try:
            self.assertTrue(all(event.wait(5) for event in arrived))
            self.assertEqual(client.post("/api/ask", json={"question": "Kdo?"}, headers=KEY).status_code, 503)
        finally:
            go_on.set()
            for thread in threads:
                thread.join()

    def test_page(self) -> None:
        for path in ("/", "/app.js", "/style.css", "/icon.svg"):
            reply = self.client.get(path)
            self.assertEqual(reply.status_code, 200)
            self.assertIn("script-src 'self'", reply.headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/../.env").status_code, 404)
        self.assertEqual(self.client.get("/docs").status_code, 404)
        self.assertEqual(self.client.get("/api/state", headers=KEY).json(), {"last_speech": "2026-12-18", "last_vote": "2026-12-17"})


class FirstStartTest(unittest.TestCase):
    def test_says_what_to_do_without_data(self) -> None:
        """Somebody downloaded the project and started the chat before the update."""
        with self.assertRaises(SystemExit) as stopped:
            load_hybrid([])
        self.assertIn("uv run -m snemovna.update", str(stopped.exception))


if __name__ == "__main__":
    unittest.main()

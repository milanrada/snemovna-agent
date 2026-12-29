"""Run with: uv run -m unittest"""

import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from openai import OpenAIError
from openai.types.chat import ChatCompletionMessage

from snemovna.agent import DONT_KNOW, MOST_LOOKUPS, Toolbox, answer_question, make_code, make_trace
from snemovna.check_names import NameCheck
from snemovna.offices import SCHEMA as OFFICES, OfficeSearch
from snemovna.vote_search import LAST_VOTES, MOST_VOTES, VoteSearch, is_in
from snemovna.votes import SCHEMA
from tests.test_prompt import make_chunks

# The pause before the second try of the check of sources.
PAUSE = "snemovna.check_sources.time.sleep"


class FakeLLM:
    """Gives prepared replies: a string is an answer, a list is function calls."""

    def __init__(self, replies: list) -> None:
        self.replies = replies
        self.requests: list[dict] = []
        # What the check of verdicts finds in each answer; nothing if the list is empty.
        self.judgements: list[list[str]] = []
        # What the check of sources finds in each answer or raises; nothing if the list is empty. A string is its whole reply.
        self.unsupported: list = []
        self.source_checks: list[dict] = []
        # What the gatekeeper replies or raises; it allows everything if the list is empty.
        # A number is a reply after so many seconds. Anything else comes back instead of the usual object.
        self.decisions: list = []
        self.checks: list[dict] = []
        # Settings of the client for some requests, such as max_retries.
        self.options: list[dict] = []
        self.chat = SimpleNamespace(completions=self)

    def with_options(self, **options) -> "FakeLLM":
        self.options.append(options)
        return self

    def create(self, **request) -> SimpleNamespace:
        if "response_format" in request and request["response_format"]["json_schema"]["name"] == "question":  # the gatekeeper
            self.checks.append({**request, "agent_requests_before": len(self.requests)})
            decision = self.decisions.pop(0) if self.decisions else '{"is_allowed": true}'
            if isinstance(decision, Exception):
                raise decision
            if isinstance(decision, float):
                Event().wait(decision)  # not time.sleep, which the tests of the gatekeeper replace
                decision = '{"is_allowed": true}'
            if not isinstance(decision, str):
                return decision.reply
            usage = SimpleNamespace(cost=0.001, prompt_tokens=10, completion_tokens=5)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=decision))], usage=usage)
        if "response_format" in request and request["response_format"]["json_schema"]["name"] == "claims":  # the check of sources
            self.source_checks.append(request)
            unsupported = self.unsupported.pop(0) if self.unsupported else []
            if isinstance(unsupported, Exception):
                raise unsupported
            content = unsupported if isinstance(unsupported, str) else json.dumps({"unsupported": unsupported})
            usage = SimpleNamespace(cost=0.001, prompt_tokens=10, completion_tokens=5)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))], usage=usage)
        if "response_format" in request:  # the check of verdicts
            found = json.dumps({"judgements": self.judgements.pop(0) if self.judgements else []})
            usage = SimpleNamespace(cost=0.001, prompt_tokens=10, completion_tokens=5)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=found))], usage=usage)
        self.requests.append({**request, "messages": list(request["messages"])})
        reply = self.replies.pop(0)
        calls = [
            {"id": str(number), "type": "function", "function": {"name": name, "arguments": arguments}}
            for number, (name, arguments) in enumerate(reply if isinstance(reply, list) else [])
        ]
        message = ChatCompletionMessage(
            role="assistant", content=reply if isinstance(reply, str) else None, tool_calls=calls or None
        )
        usage = SimpleNamespace(cost=0.001, prompt_tokens=10, completion_tokens=5, completion_tokens_details=None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls" if calls else "stop")], usage=usage
        )


class AgentTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "votes.db"
        database = sqlite3.connect(self.path)
        database.executescript(SCHEMA)
        law = "Poslanecká sněmovna vyslovuje souhlas s návrhem poslance Jana Lesa na vydání zákona o cenách."
        votes = [
            (1, "Novela z. o cenách", 91, 0, law, 2),  # repeated by the next one
            (2, "Novela z. o cenách", 90, 0, law, None),
            (3, "Novela z. o lesích", 70, 1, "Poslanecká sněmovna schvaluje zákon o lesích.", None),  # cancelled
            (4, "Novela z. o cenách", 5, 0, None, None),
            (5, "Volba předsedy", 100, 0, None, None),
        ]
        for id, title, votes_for, cancelled, resolution, repeated_by in votes:
            database.execute(
                "INSERT INTO votes VALUES (?, 1, ?, '2026-04-15 00:24', ?, ?, 60, 80, 1, ?, 2, 'said', ?, 'first vote', 7, ?)",
                (id, id, title, votes_for, cancelled, resolution, repeated_by),
            )
        for number in range(10, 11 + MOST_VOTES):
            database.execute(
                "INSERT INTO votes VALUES (?, 1, ?, '2026-05-01 10:00', 'Rozpočet', 1, 1, 1, 1, 0, 2, 'said', NULL, NULL, NULL, NULL)",
                (number, number),
            )
        database.executemany("INSERT INTO deputies VALUES (?, ?, '')", [(1, "Eva Malá"), (2, "Petr Fiala"), (3, "Radim Fiala")])
        database.execute("INSERT INTO ballots VALUES (2, 1, 'ANO2011', 'against')")
        database.executescript(OFFICES)
        database.execute(
            "INSERT INTO offices VALUES (1, 'Eva Malá', 'Ministr financí, Vláda', 'Ministr financí', '2025-12-15', NULL, '2026-05-01', 'Eva Malá, profil', 'https://www.psp.cz/eva')"
        )
        database.commit()
        database.close()
        self.votes = VoteSearch(self.path)
        self.addCleanup(self.votes.database.close)
        self.offices = OfficeSearch(self.path)
        self.addCleanup(self.offices.database.close)
        self.names = NameCheck(self.path, ["Jan Novák"])
        self.chunks = make_chunks(1, "Jan Novák", ["a"])
        self.toolbox = Toolbox(lambda text: self.chunks, self.chunks, self.votes, self.offices)

    def find(self, topic: str | None = None, deputy: str | None = None) -> tuple[list[str], str]:
        found, note = self.votes.find(topic, None, None, deputy)
        return [vote.text for vote in found], note

    def test_only_the_valid_vote_on_the_law(self) -> None:
        texts, _ = self.find("ceny", "mala eva")
        self.assertEqual(len(texts), 1)
        self.assertIn("90 for", texts[0])
        self.assertIn("replaced vote 1", texts[0])
        self.assertIn("ANO: 1 against", texts[0])
        self.assertIn("Eva Malá (ANO): against", texts[0])

    def test_votes_newer_than_the_transcripts(self) -> None:
        database = sqlite3.connect(self.path)
        for id, day, title in [(50, 1, "Novela z. o cenách"), (51, 2, "Novela z. o cenách"), *((60 + n, 3, "Novela z. o lesích") for n in range(20))]:
            database.execute(
                "INSERT INTO votes VALUES (?, 2, ?, ?, ?, 95, 1, 74, 1, 0, 2, NULL, NULL, NULL, NULL, NULL)",
                (id, id, f"2026-06-0{day} 10:00", title),
            )
        database.commit()
        database.close()
        self.votes = VoteSearch(self.path)
        self.addCleanup(self.votes.database.close)
        self.assertEqual(self.votes.last_vote, "2026-06-03 10:00")

        texts, note = self.find("lesy")  # 20 votes aren't too many: only the last ones matter
        self.assertEqual(len(texts), LAST_VOTES)
        self.assertIn("Vote 79", texts[-1])
        self.assertIn("UNKNOWN", texts[-1])
        self.assertIn("Never say that the law itself passed", note)

        texts, note = self.find("ceny")  # the older vote on the whole law, and the last of the newer ones
        self.assertEqual(["UNKNOWN" in text for text in texts], [False, True])
        self.assertIn("Vote 51", texts[1])
        self.assertIn("marked UNKNOWN are newer", note)

    def test_shows_every_deputy_with_the_name(self) -> None:
        texts, note = self.find("ceny", "Fiala")
        self.assertIn("Petr Fiala, Radim Fiala", note)
        self.assertIn("Petr Fiala: was not a deputy", texts[0])
        self.assertIn("Radim Fiala: was not a deputy", texts[0])

    def test_years_match_exactly(self) -> None:
        self.assertTrue(is_in("ceny", {"cenác"}))
        self.assertFalse(is_in("2027", {"2026"}))

    def test_says_why_nothing_was_found(self) -> None:
        for topic, deputy, reason in [
            ("lesy", None, "No vote matches"),  # the only vote was cancelled; Jan Les is a proposer, not a topic
            ("ceny", "Jan Nikdo", "No deputy"),
            ("rozpočet", None, "too many"),
            ("zákon", None, "No vote matches"),
            (None, None, "Give a topic"),
        ]:
            with self.subTest(topic=topic, deputy=deputy):
                texts, note = self.find(topic, deputy)
                self.assertEqual(texts, [])
                self.assertIn(reason, note)

    def test_looks_up_and_answers(self) -> None:
        vote, speech = make_code("https://www.psp.cz/sqw/hlasy.sqw?G=2"), make_code("https://www.psp.cz/speech1")
        llm = FakeLLM([[("find_votes", '{"topic": "ceny"}'), ("search_speeches", '{"text": "ceny"}')], f"Ano [{speech}][{vote}], [{vote}]."])
        answer = answer_question(llm, "m", "Prošlo to?", self.toolbox, self.names, date(2026, 5, 1))
        self.assertEqual(answer.text, "Ano [1][2], [2].")  # numbered in the order of the text
        self.assertAlmostEqual(answer.dollars, 0.005)  # the gatekeeper, two requests, and the checks of verdicts and sources
        self.assertEqual([c.link for c in self.toolbox.citations], ["https://www.psp.cz/speech1", "https://www.psp.cz/sqw/hlasy.sqw?G=2"])
        self.assertEqual([request["tool_choice"] for request in llm.requests], ["required", "auto"])
        self.assertIn("votes to 2026-05-01", llm.requests[0]["messages"][0]["content"])
        self.assertTrue(self.toolbox.sources[1].startswith("[1] Jan Novák"))
        self.assertIn("90 for", self.toolbox.sources[2])

    def test_a_code_we_never_gave(self) -> None:
        self.toolbox.search_speeches("a")
        code = make_code("https://www.psp.cz/speech1")
        self.assertEqual(self.toolbox.number(f"Ano [1], [{code}, z9z] […]."), "Ano [0], [1][0] […].")

    def test_two_sources_with_the_same_code(self) -> None:
        with patch("snemovna.agent.make_code", side_effect=["a1a", "a1a", "b2b", "a1a"]):
            codes = [self.toolbox.cite("x", link) for link in ("one", "two", "one")]
        self.assertEqual(codes, ["a1a", "b2b", "a1a"])

    def test_reads_more_of_a_cut_speech(self) -> None:
        chunks = make_chunks(1, "Jan Novák", list("abcdefgh"))
        toolbox = Toolbox(lambda text: [chunks[3]], chunks, self.votes, self.offices)
        code = make_code("https://www.psp.cz/speech1")
        self.assertIn(f"(cut speech {code}: 2 characters are missing before this part and 3 after it)", toolbox.search_speeches("d"))
        after = toolbox.run("read_more", f'{{"code": "[{code}]", "direction": "after"}}')
        self.assertIn("\nf\ng\n", after)
        self.assertIn("2 characters are missing before this part and 1 after it", after)
        self.assertIn("\na\nb\n", toolbox.read_more(code, "before"))
        self.assertTrue(toolbox.read_more(code, "after").endswith("\nh"))  # the whole speech now, so no note
        self.assertIn("Nothing is missing", toolbox.read_more(code, "after"))
        self.assertIn("no speech", toolbox.read_more("z9z", "after"))
        toolbox.number(f"[{code}]")
        self.assertIn("f\ng", toolbox.sources[1])  # the judge sees it too
        self.assertNotIn("missing", toolbox.sources[1])

    def test_finds_who_is_who(self) -> None:
        code = make_code("https://www.psp.cz/eva")
        self.assertIn(f"[{code}] Eva Malá\n- NOW", self.toolbox.run("find_offices", '{"office": "ministryně financí"}'))
        self.toolbox.number(f"[{code}]")
        self.assertIn("since 2025-12-15", self.toolbox.sources[1])

    def test_corrects_a_mistake_once(self) -> None:
        search = [("search_speeches", '{"text": "a"}')]
        code = make_code("https://www.psp.cz/speech1")
        right, wrong = f"Eva Malá [{code}].", f"Eva Nováková [{code}]."
        for replies, text in [([search, wrong, right], "Eva Malá [1]."), ([search, wrong, "Eva [z9z]."], DONT_KNOW)]:
            with self.subTest(text=text):
                llm = FakeLLM(replies)
                answer = answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1))
                self.assertEqual(answer.text, text)
                self.assertEqual(len(llm.requests), 3)
                self.assertIn("Eva Nováková", llm.requests[-1]["messages"][-1]["content"])
                self.assertIn("Eva Nováková", self.toolbox.mistakes[0])

    def test_finds_mentions_and_reads_around_them(self) -> None:
        long = "Mluvil jsem o rozpočtu. " * 20
        chunks = make_chunks(1, "Jan Novák", [long, f"{long}Chceme legalizovat konopí.", long]) + make_chunks(2, "Eva Malá", [long])
        toolbox = Toolbox(lambda text: [], chunks, self.votes, self.offices)
        code = make_code("https://www.psp.cz/speech1")
        text = toolbox.run("find_mentions", '{"topic": "konopí", "about": "legalizace"}')
        self.assertIn("1 people said it", text)
        self.assertIn(f"[{code}] Jan Novák, Poslanec", text)
        self.assertEqual(toolbox.speakers, {code: "Jan Novák"})
        # The part with the sentence comes first, not the one after it.
        self.assertIn("Chceme legalizovat", toolbox.run("read_more", f'{{"code": "{code}", "direction": "after"}}'))
        self.assertIn("Nobody said", toolbox.run("find_mentions", '{"topic": "kratom", "about": ""}'))

    def test_corrects_a_wrong_speaker(self) -> None:
        code = make_code("https://www.psp.cz/speech1")
        llm = FakeLLM([[("search_speeches", '{"text": "a"}')], f"Eva Malá řekla, že ano [{code}].", f"Jan Novák řekl, že ano [{code}]."])
        answer = answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1))
        self.assertEqual(answer.text, "Jan Novák řekl, že ano [1].")
        self.assertIn("is a speech by Jan Novák", llm.requests[-1]["messages"][-1]["content"])

    def test_corrects_a_verdict(self) -> None:
        code = make_code("https://www.psp.cz/speech1")
        for judgements, text in [([["lhal"], []], "Eva Malá [1]."), ([["lhal"], ["lhal"]], DONT_KNOW)]:
            with self.subTest(text=text):
                llm = FakeLLM([[("search_speeches", '{"text": "a"}')], f"Eva Malá lhala [{code}].", f"Eva Malá [{code}]."])
                llm.judgements = judgements
                self.assertEqual(answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1)).text, text)
                self.assertIn("your own verdict", llm.requests[-1]["messages"][-1]["content"])

    def test_corrects_what_the_source_doesnt_say(self) -> None:
        """A visitor asked if Tomio Okamura is against alcohol. The answer said yes, but the cited speech only lists who is absent."""
        chunks = make_chunks(1, "Jan Novák", ["Přečtu čtyři omluvy."])
        code = make_code("https://www.psp.cz/speech1")
        claim = "Jan Novák řekl, že alkohol do Sněmovny nepatří"
        wrong = f"Ano, {claim} [{code}]."
        found = [{"quote": claim, "reason": "He only reads who is absent."}]
        for second, unsupported, text in [("Nenašel jsem to.", [found], "Nenašel jsem to."), (wrong, [found, found], DONT_KNOW)]:
            with self.subTest(text=text):
                toolbox = Toolbox(lambda text: chunks, chunks, self.votes, self.offices)
                llm = FakeLLM([[("search_speeches", '{"text": "alkohol"}')], wrong, second])
                llm.unsupported = list(unsupported)
                answer = answer_question(llm, "m", "Je Novák proti alkoholu?", toolbox, self.names, date(2026, 5, 1))
                self.assertEqual(answer.text, text)
                self.assertIn("He only reads who is absent.", llm.requests[-1]["messages"][-1]["content"])
                # "Yes" can be wrong only together with the question, and whose words they are only with the speaker.
                read = llm.source_checks[0]["messages"][-1]["content"]
                for part in ("Je Novák proti alkoholu?", claim, "Jan Novák, Poslanec", "Přečtu čtyři omluvy."):
                    self.assertIn(part, read)

    def test_an_answer_without_the_check_of_sources(self) -> None:
        """The LLM is down for a moment. Then nobody can say if the sources fit, so the visitor doesn't get the answer."""
        code = make_code("https://www.psp.cz/speech1")
        replies = [[("search_speeches", '{"text": "a"}')], f"Jan Novák řekl, že ano [{code}]."]
        llm = FakeLLM(list(replies))
        llm.unsupported = [OpenAIError("down"), "nonsense"]
        with patch(PAUSE) as sleep, self.assertRaises(OpenAIError):  # the server shows it as a failed answer
            answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1))
        self.assertEqual(len(llm.source_checks), 2)
        sleep.assert_called_once_with(1)  # a rejection takes no time, so without a pause both tries would fail together

        # The second try works. A useless first reply was paid for too, so the daily limit has to count it.
        for first, dollars in [(OpenAIError("down"), 0.005), ("nonsense", 0.006)]:
            with self.subTest(first=first), patch(PAUSE):
                llm = FakeLLM(list(replies))
                llm.unsupported = [first]
                toolbox = Toolbox(self.toolbox.search, self.toolbox.chunks, self.votes, self.offices)
                answer = answer_question(llm, "m", "Kdo?", toolbox, self.names, date(2026, 5, 1))
                self.assertEqual(answer.text, "Jan Novák řekl, že ano [1].")
                self.assertAlmostEqual(answer.dollars, dollars)

    def test_corrects_program_code(self) -> None:
        """S4: a script next to a good answer goes back once."""
        code = make_code("https://www.psp.cz/speech1")
        good = f"Eva Malá [{code}]."
        script = f"{good}\n```python\nprint(1 + 1)\n```"
        for second, text in [(good, "Eva Malá [1]."), (script, DONT_KNOW)]:
            with self.subTest(text=text):
                llm = FakeLLM([[("search_speeches", '{"text": "a"}')], script, second])
                self.assertEqual(answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1)).text, text)
                self.assertIn("program code", llm.requests[-1]["messages"][-1]["content"])

    def test_corrects_a_long_answer_without_a_source(self) -> None:
        """S5: more than 500 characters need a source, a short "I didn't find it" doesn't."""
        for length, text, requests in [(501, "Nevím.", 3), (500, "a" * 500, 2)]:
            with self.subTest(length=length):
                llm = FakeLLM([[("search_speeches", '{"text": "a"}')], "a" * length, "Nevím."])
                self.assertEqual(answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1)).text, text)
                self.assertEqual(len(llm.requests), requests)
                if requests == 3:
                    self.assertIn("without any source", llm.requests[-1]["messages"][-1]["content"])

    def test_stops_after_the_last_lookup(self) -> None:
        llm = FakeLLM([[("search_speeches", '{"text": "a"}')] * (MOST_LOOKUPS + 1), "Nevím."])
        answer_question(llm, "m", "?", self.toolbox, self.names, date(2026, 5, 1))
        self.assertEqual(len(self.toolbox.steps), MOST_LOOKUPS)
        self.assertEqual(len(self.toolbox.citations), 1)  # the same speech keeps its number
        self.assertEqual(llm.requests[-1]["tool_choice"], "none")
        self.assertIn("No lookups left", llm.requests[-1]["messages"][-1]["content"])

    def test_traces_an_answer_and_a_failure(self) -> None:
        code = make_code("https://www.psp.cz/speech1")
        llm = FakeLLM([[("search_speeches", '{"text": "a"}')], f"Ano [{code}]."])
        answer = answer_question(llm, "m", "Kdo?", self.toolbox, self.names, date(2026, 5, 1))
        trace = make_trace("test", "m", "Kdo?", self.toolbox, answer, 1.5)
        self.assertEqual((len(trace.calls), trace.lookups[0].name, trace.cited), (5, "search_speeches", ["https://www.psp.cz/speech1"]))
        self.assertGreater(trace.lookups[0].characters, 0)
        failed = make_trace("test", "m", "Kdo?", self.toolbox, TimeoutError("late"), 1.5)
        self.assertEqual((failed.answer, failed.error, len(failed.calls)), (None, "TimeoutError: late", 5))

    def test_wrong_arguments_dont_crash(self) -> None:
        for name, arguments in [("search_speeches", "{}"), ("find_votes", "not json"), ("find_votes", "[]"), ("delete", "{}"), ("read_more", "{}")]:
            self.assertRegex(self.toolbox.run(name, arguments), "Wrong arguments|no function")


if __name__ == "__main__":
    unittest.main()

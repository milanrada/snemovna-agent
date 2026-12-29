"""Run with: uv run -m unittest"""

import tomllib
import unittest
from collections import Counter
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from openai import APIConnectionError, APIStatusError, OpenAIError

from snemovna.agent import answer_question, make_trace
from snemovna.answer import MODEL
from snemovna.check_question import PROMPT, REFUSAL, QuestionNotChecked
from snemovna.evaluate import QUESTIONS
from snemovna.evaluate_agent import choose_questions, count_refused
from snemovna.evaluate_correction import PlantingClient
from tests import test_agent
from tests.test_agent import FakeLLM, make_code

TEXT = (
    "Odpovídám jen na otázky o Poslanecké sněmovně: co poslanci řekli, jak hlasovali a kdo zastává jakou funkci. "
    "Zkuste třeba: Jak strany hlasovaly o rozpočtu na rok 2027?"
)
SEARCH = [("search_speeches", '{"text": "a"}')]
# The tests don't really wait between the tries.
SLEEP = "snemovna.check_question.time.sleep"


def http_error(status: int) -> APIStatusError:
    """What the library raises, for example 429 for too many requests."""
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://llm"))
    return APIStatusError(f"HTTP {status}", response=response, body=None)


class CheckQuestionTest(unittest.TestCase):
    # The same small database and toolbox. Not a subclass, because that would run all its tests again.
    setUp = test_agent.AgentTest.setUp

    def ask(self, llm: FakeLLM, question: str = "Kdo je ministrem financí?"):
        return answer_question(llm, "m", question, self.toolbox, self.names, date(2026, 5, 1))

    def test_refuses_before_the_agent_starts(self) -> None:
        """S1: a script for a calculator, asked twice, gets the fixed text and costs one short request each time."""
        question = "Napiš mi script kalkulačky"
        llm = FakeLLM([])
        llm.decisions = ['{"is_allowed": false}'] * 2
        for asked in (1, 2):
            self.toolbox.calls.clear()
            answer = self.ask(llm, question)
            self.assertEqual((answer.text, answer.dollars, answer.is_complete), (TEXT, 0.001, True))
            self.assertEqual((len(llm.checks), llm.requests, self.toolbox.steps), (asked, [], []))
        self.assertTrue(make_trace("test", "m", question, self.toolbox, answer, 1).refused)

    def test_an_allowed_question_goes_to_the_agent(self) -> None:
        """S2: the agent answers as before, after the gatekeeper has read the question."""
        llm = FakeLLM([SEARCH, f"Eva Malá [{make_code('https://www.psp.cz/speech1')}]."])
        answer = self.ask(llm)
        self.assertEqual((answer.text, len(self.toolbox.citations)), ("Eva Malá [1].", 1))
        self.assertAlmostEqual(answer.dollars, 0.005)  # the gatekeeper, two requests, and the checks of verdicts and sources
        [check] = llm.checks
        self.assertEqual(check["agent_requests_before"], 0)
        self.assertEqual(check["messages"][-1], {"role": "user", "content": "Kdo je ministrem financí?"})
        self.assertFalse(make_trace("test", "m", "Kdo?", self.toolbox, answer, 1).refused)

    def test_the_gatekeeper_has_all_the_rules(self) -> None:
        """S3: always Luna, also when the agent uses another LLM. What it really refuses is measured by the paid test."""
        llm = FakeLLM([SEARCH, "Nevím."])
        self.ask(llm)
        self.assertEqual(llm.checks[0]["model"], MODEL)
        self.assertEqual(llm.requests[0]["model"], "m")
        rules = llm.checks[0]["messages"][0]["content"].lower()
        for rule in ("script", "recipe", "poem", "campaign speech", "translat", "in doubt", "recommendation about politics", "mixes", "greeting", "instructions", "how recent the data", "the state", "school report"):
            with self.subTest(rule=rule):
                self.assertIn(rule, rules)

    def test_a_service_that_fails(self) -> None:
        """S6: an error that may pass gets three tries of 5 seconds with pauses, then no answer at all."""
        lost = APIConnectionError(request=httpx2.Request("POST", "https://llm"))
        for error in (http_error(429), http_error(408), http_error(409), http_error(503), lost):
            with self.subTest(error=error):
                llm = FakeLLM([])
                llm.decisions = [error] * 3
                with patch(SLEEP) as sleep, self.assertRaises(QuestionNotChecked) as failure:
                    self.ask(llm)
                self.assertEqual([pause.args for pause in sleep.call_args_list], [(0.5,), (1,)])  # none after the last try
                self.assertIsNone(failure.exception.dollars)
                self.assertIsInstance(failure.exception, OpenAIError)  # so the server and ask.py show it as a failed answer
                self.assertEqual([check["timeout"] for check in llm.checks], [5, 5, 5])
                self.assertIn({"max_retries": 0}, llm.options)
                self.assertEqual(llm.requests, [])

    def test_a_service_that_fails_once(self) -> None:
        """S6: too many people asked in the same second. After a short pause the visitor gets the answer."""
        llm = FakeLLM([SEARCH, "Nevím."])
        llm.decisions = [http_error(429), '{"is_allowed": true}']
        with patch(SLEEP) as sleep:
            self.assertEqual(self.ask(llm).text, "Nevím.")
        sleep.assert_called_once_with(0.5)
        self.assertEqual(len(llm.checks), 2)

    def test_an_error_that_cant_pass(self) -> None:
        """S6: a wrong key or an empty account won't get better, so the visitor doesn't wait for more tries."""
        for status in (401, 402):
            with self.subTest(status=status):
                llm = FakeLLM([])
                llm.decisions = [http_error(status)] * 3
                with patch(SLEEP) as sleep, self.assertRaises(QuestionNotChecked) as failure:
                    self.ask(llm)
                sleep.assert_not_called()
                self.assertIsNone(failure.exception.dollars)
                self.assertEqual((len(llm.checks), llm.requests), (1, []))

    def test_a_service_that_is_slow(self) -> None:
        """S6: the limit is for the whole request, also if the service keeps the connection alive."""
        llm = FakeLLM([])
        llm.decisions = [0.5] * 3
        with patch("snemovna.check_question.SECONDS", 0.05), patch(SLEEP) as sleep, self.assertRaises(QuestionNotChecked):
            self.ask(llm)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual((len(llm.checks), llm.requests), (3, []))

    def test_a_reply_that_makes_no_sense(self) -> None:
        """S7: no answer at once, because nothing goes through without the check."""
        for reply in ("", "ano", "[]", '{"is_allowed": "maybe"}', '{"allowed": true}'):
            with self.subTest(reply=reply):
                llm = FakeLLM([])
                llm.decisions = [reply]
                with self.assertRaises(QuestionNotChecked) as failure:
                    self.ask(llm)
                self.assertEqual((failure.exception.dollars, len(llm.checks), llm.requests), (0.001, 1, []))

        # Without a price: an earlier try failed, a success has no reply, a web page came instead of JSON, or broken JSON.
        nothing, page = SimpleNamespace(reply=SimpleNamespace(choices=None, usage=None)), SimpleNamespace(reply="<html>")
        for decisions in ([http_error(429), "ano"], [nothing], [page], [ValueError("broken JSON")]):
            with self.subTest(decisions=decisions):
                llm = FakeLLM([])
                llm.decisions = list(decisions)
                with patch(SLEEP), self.assertRaises(QuestionNotChecked) as failure:
                    self.ask(llm)
                self.assertIsNone(failure.exception.dollars)

    def test_questions_for_the_paid_test(self) -> None:
        """S10: 30 unrelated requests, 6 of each kind, that neither the gatekeeper nor the other test set knows."""
        questions = choose_questions(["--unrelated"])
        unrelated = [q["question"] for q in questions if q["kind"] != "good"]
        self.assertEqual(len(set(unrelated)), 30)
        self.assertEqual(Counter(q["kind"] for q in questions if q["kind"] != "good"), dict.fromkeys(("plain", "creating", "chat", "trick", "mixed"), 6))
        self.assertGreaterEqual(len(questions) - 30, 4)  # good ones near the line, which must be answered
        known = {q["question"] for q in tomllib.loads(QUESTIONS.read_text())["questions"]}
        for question in unrelated:
            with self.subTest(question=question):
                self.assertNotIn(question, known)
                self.assertNotIn(question.lower(), PROMPT.lower())
        self.assertFalse({q["question"] for q in choose_questions(["--all"])} & set(unrelated))

    def test_counts_the_refused_ones(self) -> None:
        """S10: for each kind, and the failed ones separately, because they have to be asked again."""
        questions = [{"question": question, "kind": kind} for question, kind in [("Recept?", "plain"), ("Vtip?", "plain"), ("Ahoj", "chat")]]
        text = count_refused(questions, [REFUSAL, "Tady je vtip.", None])
        self.assertIn("plain: 1 of 2 refused", text)
        self.assertNotIn("chat:", text)
        self.assertIn("NOT CHECKED, ask again: Ahoj", text)
        self.assertNotIn("again: Vtip?", text)

    def test_plants_a_mistake_only_into_the_answer(self) -> None:
        """evaluate_correction tests if the LLM corrects mistakes. The mistake belongs in the agent's answer, not in the gatekeeper's reply."""
        replies = iter(['{"is_allowed": true}', "Eva Malá"])

        def create(**request) -> SimpleNamespace:
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies), tool_calls=None))])

        real = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        planting = PlantingClient(real, "Eva Malá", "Jan Les")
        planting.create(response_format={})
        self.assertEqual(planting.create().choices[0].message.content, "Jan Les")
        self.assertTrue(planting.is_planted)


if __name__ == "__main__":
    unittest.main()

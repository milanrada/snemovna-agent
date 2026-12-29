"""Test if the LLM corrects a mistake that our check sends back.

The LLM makes such mistakes too rarely to wait for them. So we take its own right answer, put a wrong name in it,
and let it go on as if it had written that.

Usage (this costs money, about $0.002 per answer):
    uv run -m snemovna.evaluate_correction --repeat 3
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Lock
from types import SimpleNamespace

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError

from snemovna.agent import DONT_KNOW, Toolbox, answer_question
from snemovna.answer import MODEL, make_client
from snemovna.check_names import NameCheck
from snemovna.chunk import Chunk
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import load_chunks
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.offices import OfficeSearch
from snemovna.vote_search import VoteSearch
from snemovna.votes import DATABASE

# Question, what is right in the answer, and what we put there instead.
CASES = [
    ("Kdo je premiér?", "Andrej Babiš", "Tomio Okamura"),
    ("Kdo vede Sněmovnu?", "Tomio Okamura", "Tomio Nacher"),
    ("Kdo je ministrem životního prostředí?", "Igor Červený", "Aleš Juchelka"),
    ("Kdo vede poslanecký klub KDU-ČSL?", "Marian Jurečka", "Jan Grolich"),
    ("Kdo je šéfem ODS?", "Martin Kupka", "Martin Kupka [z9z]"),  # a source that doesn't exist
]


class PlantingClient:
    """Works like the real client, but changes the first finished answer of the agent."""

    def __init__(self, client: OpenAI, right: str, wrong: str) -> None:
        self.client, self.right, self.wrong = client, right, wrong
        self.is_planted = False
        self.is_first = True
        self.chat = SimpleNamespace(completions=self)

    def with_options(self, **options) -> OpenAI:
        return self.client.with_options(**options)

    def create(self, **request):
        response = self.client.chat.completions.create(**request)
        message = response.choices[0].message
        # Requests with a fixed format are our checks, not the answer.
        if self.is_first and not message.tool_calls and "response_format" not in request:
            self.is_first = False
            self.is_planted = self.right in (message.content or "")
            message.content = (message.content or "").replace(self.right, self.wrong)
        return response


def main() -> None:
    parser = argparse.ArgumentParser(description="Test if the LLM corrects planted mistakes.")
    parser.add_argument("--repeat", type=int, default=1, help="how many times to try each mistake")
    args = parser.parse_args()

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    chunks = load_chunks()
    index = load_hybrid(chunks)
    names = NameCheck(DATABASE, {chunk.speech.speaker.name for chunk in chunks})
    lock = Lock()

    def search(text: str) -> list[Chunk]:
        with lock:  # the embedding model takes one question at a time
            return index.search(text, DEPTH)

    def run(case: tuple[str, str, str]) -> tuple[str, str, float]:
        question, right, wrong = case
        planting = PlantingClient(client, right, wrong)
        toolbox = Toolbox(search, chunks, VoteSearch(DATABASE), OfficeSearch(DATABASE))
        try:
            answer = answer_question(planting, MODEL, question, toolbox, names, date.today())
        except OpenAIError as error:
            return "FAILED", str(error), 0  # one failure shouldn't lose the paid answers
        if not planting.is_planted:
            result = "NOT PLANTED"
        elif not toolbox.mistakes:
            result = "NOT NOTICED"
        elif answer.text == DONT_KNOW:
            result = "gave up"
        else:
            result = "corrected" if right in answer.text else "CHANGED"
        return result, answer.text, answer.dollars

    cases = CASES * args.repeat
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, cases))
    for (question, right, wrong), (result, text, _) in sorted(zip(cases, results)):
        print(f"\n{result}: {question} ({right} → {wrong})\n  {text}")
    print(f"\n{sum(result == 'corrected' for result, _, _ in results)} of {len(cases)} corrected, ${sum(d for _, _, d in results):.4f}")


if __name__ == "__main__":
    main()

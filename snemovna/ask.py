"""Ask a question about the Chamber of Deputies and get an answer with links. An LLM looks up speeches and votes.

Usage (each question costs about $0.0015):
    uv run -m snemovna.ask "Co říkal Babiš o důchodech?"
    uv run -m snemovna.ask        # stays open for more questions; an empty line ends it
"""

import argparse
import time
from collections.abc import Iterator
from datetime import date

from dotenv import load_dotenv
from openai import OpenAIError

from snemovna.agent import Citation, Toolbox, answer_question, make_trace
from snemovna.answer import MODEL, Answer, cited_numbers, make_client
from snemovna.check_names import NameCheck
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import load_chunks
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.offices import OfficeSearch
from snemovna.trace import TraceStore
from snemovna.vote_search import VoteSearch
from snemovna.votes import DATABASE


def format_answer(answer: Answer, citations: list[Citation]) -> str:
    """The answer, and below it only the speeches and votes it cites."""
    lines = [answer.text, ""]
    for number in sorted(cited_numbers(answer.text)):
        if 1 <= number <= len(citations):
            citation = citations[number - 1]
            lines.append(f"[{number}] {citation.label}: {citation.link}")
        else:
            lines.append(f"[{number}] NO SUCH SPEECH")
    if not answer.is_complete:
        lines.append("(The answer was cut off.)")
    lines.append(f"\n{answer.model}, {answer.seconds:.1f} s, ${answer.dollars:.4f}")
    return "\n".join(lines)


def typed_questions() -> Iterator[str]:
    while question := input("\nQuestion: ").strip():
        yield question


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask about the Chamber of Deputies.")
    parser.add_argument("questions", nargs="*", help="leave out to type questions one by one")
    parser.add_argument("--model", default=MODEL, help="a name from openrouter.ai/models")
    args = parser.parse_args()

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    chunks = load_chunks()
    index = load_hybrid(chunks)
    names = NameCheck(DATABASE, {chunk.speech.speaker.name for chunk in chunks})

    for question in args.questions or typed_questions():
        toolbox = Toolbox(lambda text: index.search(text, DEPTH), chunks, VoteSearch(DATABASE), OfficeSearch(DATABASE))
        print(f"\n{question}\n")
        start = time.monotonic()
        try:
            answer = answer_question(client, args.model, question, toolbox, names, date.today())
        except OpenAIError as error:
            TraceStore().save(make_trace("ask", args.model, question, toolbox, error, time.monotonic() - start))
            print(f"The model didn't answer: {error}")
            continue
        TraceStore().save(make_trace("ask", args.model, question, toolbox, answer, answer.seconds))
        print("\n".join(f"→ {step}" for step in toolbox.steps) + "\n")
        for mistake in toolbox.mistakes:
            print(f"✗ {mistake}")
        print(format_answer(answer, toolbox.citations))


if __name__ == "__main__":
    main()

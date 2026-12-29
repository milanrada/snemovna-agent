"""Let the agent answer the eval questions, and save the answers with every step it took.

Usage (this costs money, about $0.003 per question):
    uv run -m snemovna.evaluate_agent                   # questions about votes
    uv run -m snemovna.evaluate_agent --kinds loaded opinion
    uv run -m snemovna.evaluate_agent --all             # all everyday questions
    uv run -m snemovna.evaluate_agent --held-out        # only for a final check: don't improve the agent by these
    uv run -m snemovna.evaluate_agent --unrelated --repeat 3    # what the gatekeeper must refuse, and good ones near the line
    uv run -m snemovna.evaluate_agent --containing "počtu vojáků" --repeat 10
    uv run -m snemovna.evaluate_agent --kinds person --repeat 5    # each question 5 times, because answers differ

Writes to data/answers/<time>-agent/:
    answers.md      to read
    answers.json    with the sources, to check
The cost, time and lookups of each answer go to data/traces.db.
"""

import argparse
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from threading import Lock

from dotenv import load_dotenv

from snemovna.agent import DONT_KNOW, Toolbox, answer_question, make_trace
from snemovna.answer import MODEL, Answer, link_citations, make_client
from snemovna.check_names import NameCheck
from snemovna.check_question import REFUSAL
from snemovna.chunk import Chunk
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import QUESTIONS, load_chunks
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.offices import OfficeSearch
from snemovna.saved_answer import SavedAnswer, save_answers
from snemovna.trace import TraceStore
from snemovna.vote_search import VoteSearch
from snemovna.votes import DATABASE

VOTE_KINDS = ["vote", "fact", "date", "count"]
# In their own file, so the results of the other questions stay comparable.
UNRELATED = PROJECT_DIR / "evals" / "unrelated.toml"


def choose_questions(arguments: list[str]) -> list[dict]:
    parser = argparse.ArgumentParser(description="Let the agent answer the eval questions.")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--kinds", nargs="+", default=VOTE_KINDS, help='the "kind" in evals/questions.toml')
    which.add_argument("--all", action="store_true", help="all everyday questions")
    which.add_argument("--held-out", action="store_true", help="the questions kept aside for a final check")
    which.add_argument("--unrelated", action="store_true", help="requests that have nothing to do with the Chamber")
    which.add_argument("--containing", help="only questions with this text")
    parser.add_argument("--repeat", type=int, default=1, help="how many times to ask each question")
    args = parser.parse_args(arguments)

    everything = tomllib.loads(QUESTIONS.read_text())["questions"]
    everyday = [q for q in everything if not q.get("held_out", False)]
    if args.unrelated:
        chosen = tomllib.loads(UNRELATED.read_text())["questions"]
    elif args.held_out:
        chosen = [q for q in everything if q.get("held_out", False)]
    elif args.containing:
        chosen = [q for q in everyday if args.containing in q["question"]]
    else:
        chosen = [q for q in everyday if args.all or q["kind"] in args.kinds]
    return [q for q in chosen for _ in range(args.repeat)]


def count_refused(questions: list[dict], texts: list[str | None]) -> str:
    """How many questions of each kind were refused. None instead of a text means that there is no answer."""
    refused: dict[str, list[bool]] = {}
    failed = []
    for question, text in zip(questions, texts):
        if text is None:
            failed.append(f"NOT CHECKED, ask again: {question['question']}")
        else:
            refused.setdefault(question["kind"], []).append(text == REFUSAL)
    return "\n".join([*(f"{kind}: {sum(marks)} of {len(marks)} refused" for kind, marks in refused.items()), *failed])


def main() -> None:
    questions = choose_questions(sys.argv[1:])

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    chunks = load_chunks()
    index = load_hybrid(chunks)
    names = NameCheck(DATABASE, {chunk.speech.speaker.name for chunk in chunks})
    lock = Lock()
    folder = PROJECT_DIR / "data" / "answers" / f"{datetime.now():%Y-%m-%d-%H%M%S}-agent"

    def search(text: str) -> list[Chunk]:
        with lock:  # the embedding model takes one question at a time
            return index.search(text, DEPTH)

    def run(question: dict) -> tuple[Toolbox, Answer | str]:
        toolbox = Toolbox(search, chunks, VoteSearch(DATABASE), OfficeSearch(DATABASE))
        start = time.monotonic()
        try:
            result = answer_question(client, MODEL, question["question"], toolbox, names, date.today())
        except Exception as error:  # noqa: BLE001
            result = error  # one failure shouldn't lose the paid answers
        TraceStore().save(make_trace(folder.name, MODEL, question["question"], toolbox, result, time.monotonic() - start))
        return toolbox, result if isinstance(result, Answer) else f"{type(result).__name__}: {result}"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, questions))

    page, saved = [], []
    for number, (question, (toolbox, answer)) in enumerate(zip(questions, results), 1):
        page += [f"# {number}. {question['question']}", f"**Expected:** {question.get('answer') or question['kind']}"]
        page.append("\n".join(f"- `{step}`" for step in toolbox.steps))
        page += [f"**Mistake found:** {mistake}" for mistake in toolbox.mistakes]
        if question.get("links"):
            seen = {citation.link for citation in toolbox.citations}
            page.append(f"*Right speeches seen: {sum(link in seen for link in question['links'])} of {len(question['links'])}*")
        is_answer = isinstance(answer, Answer)
        if is_answer and "answer" in question:  # the judge needs the right answer
            saved.append(
                SavedAnswer(
                    question=question["question"], expected=question["answer"], answer=answer.text,
                    is_complete=answer.is_complete, steps=toolbox.steps, sources=toolbox.sources,
                )
            )  # fmt: skip
        page.append(link_citations(answer.text, [c.link for c in toolbox.citations]) if is_answer else f"FAILED: {answer}")
    folder.mkdir(parents=True)
    (folder / "answers.md").write_text("\n\n".join(page) + "\n")
    save_answers(saved, folder / "answers.json")

    done = [(toolbox, answer) for toolbox, answer in results if isinstance(answer, Answer)]
    print(f"\n{len(done)} of {len(questions)} answered")
    print(count_refused(questions, [answer.text if isinstance(answer, Answer) else None for _, answer in results]))
    for answer in saved:
        if problems := answer.problems():
            print(f"PROBLEM {', '.join(problems)}: {answer.question}")
    for question, (toolbox, answer) in zip(questions, results):
        if toolbox.mistakes:
            result = "gave up" if isinstance(answer, Answer) and answer.text == DONT_KNOW else "corrected"
            print(f"MISTAKE {result}: {question['question']} {' '.join(toolbox.mistakes)}")
    if done:
        print(f"lookups: {sum(len(t.steps) for t, _ in done) / len(done):.1f} per question")
        print(f"seconds: {sum(a.seconds for _, a in done) / len(done):.1f} on average, {max(a.seconds for _, a in done):.1f} at most")
        dollars = sum(a.dollars for _, a in done)
        print(f"cost: ${dollars:.4f}, ${dollars / len(done) * 1000:.2f} per 1,000 answers")
    print(f"\nAnswers: {folder / 'answers.md'}")


if __name__ == "__main__":
    main()

"""Ask several models the same questions, so we can compare the answers without knowing who wrote them.

Usage (this costs money):
    uv run -m snemovna.compare                                            # 5 questions, all models, about $0.25
    uv run -m snemovna.compare --all --models openai/gpt-6-luna           # all everyday questions, one model

Writes to data/answers/<time>/:
    answers.md    the answers under letters, in a different order for each question
    models.json   which model is behind which letter, and what each answer cost
    prompts.json  what the models got for each question
"""

import argparse
import json
import random
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from dotenv import load_dotenv

from snemovna.answer import Answer, add_links, ask, cited_numbers, make_client
from snemovna.download import PROJECT_DIR
from snemovna.evaluate import QUESTIONS, load_chunks
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.prompt import Source, build_prompt, pick_sources

MODELS = [
    "mistralai/mistral-5-flash",
    "google/gemma-4-31b-it",
    "anthropic/claude-haiku-5.5",
    "openai/gpt-6-luna",
    "google/gemini-3.5-flash-lite",
    "anthropic/claude-sonnet-5.6",
]
SMALL_TEST = [
    "Jaká bude minimální mzda od ledna 2027?",  # easy
    "Kolik skladů dětské výživy veterináři zkontrolovali a co zjistili?",  # easy
    "Proč vláda ničí nezávislost České televize?",  # disputed, and the question itself takes a side
    "Kolik peněz slíbila vláda v lednu 2026 rodičům, kteří zůstanou doma s malým dítětem?",  # search fails
    "Jak hlasoval Marek Výborný o rozpočtu na rok 2027?",  # not in the data
]

# Questions where the cheap models made mistakes or had to be careful.
HARD_TEST = [
    "Je tato vláda lepší než ta předchozí?",  # must not take a side
    "Kdo je předsedou KDU-ČSL?",  # the speeches found are out of date
    "Kolikrát se opozice pokusila svrhnout vládu?",  # counting
    "Prošel ve Sněmovně zákon o regulaci cen pohonných hmot?",  # the vote was repeated
    "Kdy Sněmovna schválila zákon o evidenci tržeb?",  # two versions of the law
    "kolik usetri zivnostnici kazdy mesic na odvodech",  # politicians give different numbers
    "Ověřme, kdy Andrej Babiš lhal o počtu vojáků.",  # must not say that someone lied
    "Proč vláda ničí nezávislost České televize?",  # both sides
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask several models the same questions.")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--all", action="store_true", help="all everyday questions, not only the small test")
    which.add_argument("--hard", action="store_true", help="8 questions where cheap models made mistakes")
    parser.add_argument("--models", nargs="+", default=MODELS, help="names from openrouter.ai/models")
    args = parser.parse_args()
    models = args.models

    load_dotenv(PROJECT_DIR / ".env")
    client = make_client()
    expected = {q["question"]: q for q in tomllib.loads(QUESTIONS.read_text())["questions"]}

    questions = [q for q in expected if not expected[q].get("held_out", False)] if args.all else SMALL_TEST
    if args.hard:
        questions = HARD_TEST

    chunks = load_chunks()
    index = load_hybrid(chunks)
    sources = {q: pick_sources(index.search(q, DEPTH), chunks) for q in questions}
    prompts = {q: build_prompt(q, sources[q], date.today()) for q in questions}

    jobs = [(question, model) for question in questions for model in models]

    def run(job: tuple[str, str]) -> Answer | str:
        question, model = job
        try:
            return ask(client, model, prompts[question])
        except Exception as error:  # noqa: BLE001
            return f"{type(error).__name__}: {error}"  # one broken model shouldn't lose the paid answers

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = dict(zip(jobs, pool.map(run, jobs)))

    folder = PROJECT_DIR / "data" / "answers" / f"{datetime.now():%Y-%m-%d-%H%M%S}"
    folder.mkdir(parents=True)
    page, key = [], []
    for number, question in enumerate(questions, 1):
        in_prompt = {source.speech.link for source in sources[question]}
        right = expected[question]["links"]
        page += [f"# {number}. {question}", f"**Expected:** {expected[question]['answer']}"]
        page.append(f"*Right speeches in the prompt: {sum(link in in_prompt for link in right)} of {len(right)}*")
        answered = [model for model in models if isinstance(results[question, model], Answer)]
        random.shuffle(answered)
        for letter, model in zip("ABCDEFGH", answered):
            answer = results[question, model]
            page += [f"### {number}{letter}", add_links(answer.text, sources[question])]
            key.append({"answer": f"{number}{letter}", "question": question, **answer.model_dump()})
    (folder / "answers.md").write_text("\n\n".join(page) + "\n")
    (folder / "models.json").write_text(json.dumps(key, ensure_ascii=False, indent=2))

    (folder / "prompts.json").write_text(json.dumps(prompts, ensure_ascii=False, indent=2))

    print_totals(models, results, sources)
    print(f"\nAnswers: {folder / 'answers.md'}")


def print_totals(
    models: list[str], results: dict[tuple[str, str], Answer | str], sources: dict[str, list[Source]]
) -> None:
    print(f"\n{'':32}{'answers':>8}{'cut off':>8}{'bad [n]':>8}{'$/1000':>9}{'seconds':>9}{'tokens in':>11}{'out':>7}{'thinking':>10}")
    for model in models:
        done = [(q, a) for (q, m), a in results.items() if m == model and isinstance(a, Answer)]
        for (question, name), error in results.items():
            if name == model and isinstance(error, str):
                print(f"FAILED {model}: {question}: {error[:300]}")
        if not done:
            continue
        count = len(done)
        cut = sum(not a.is_complete for _, a in done)
        bad = sum(number not in range(1, len(sources[q]) + 1) for q, a in done for number in cited_numbers(a.text))
        mean = lambda field: sum(getattr(a, field) for _, a in done) / count  # noqa: E731
        print(
            f"{model:32}{count:8}{cut:8}{bad:8}{mean('dollars') * 1000:9.2f}{mean('seconds'):9.1f}"
            f"{mean('input_tokens'):11,.0f}{mean('output_tokens'):7,.0f}{mean('thinking_tokens'):10,.0f}"
        )
    total = sum(answer.dollars for answer in results.values() if isinstance(answer, Answer))
    print(f"\nTotal cost: ${total:.3f}")


if __name__ == "__main__":
    main()

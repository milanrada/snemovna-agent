"""Let an LLM answer from the speeches we found.

All models go through OpenRouter: one key and one API for models from many companies.
Needs OPENROUTER_API_KEY in .env.
"""

import os
import re
import time

from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from snemovna.prompt import Source

OPENROUTER_URL = "https://openrouter.ai/api/v1"
# Few mistakes, short answers and about $1.30 per 1,000 answers. See RESULTS.md.
MODEL = "openai/gpt-6-luna"
# Stops a model that would "think" or write for too long. We pay for every token.
MAX_TOKENS = 4000
# [1], and also [1, 2], which some models write instead of [1][2].
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


class Answer(BaseModel):
    """What a model wrote, and what it cost"""

    model_config = ConfigDict(frozen=True)

    model: str
    text: str
    # False if the model ran out of tokens or stopped early for another reason.
    is_complete: bool
    dollars: float
    seconds: float
    input_tokens: int
    output_tokens: int
    # The part of the output tokens spent on thinking, which we pay for but don't see.
    thinking_tokens: int


def make_client() -> OpenAI:
    return OpenAI(base_url=OPENROUTER_URL, api_key=os.environ["OPENROUTER_API_KEY"], timeout=120)


def ask(client: OpenAI, model: str, prompt: str) -> Answer:
    start = time.monotonic()
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=MAX_TOKENS,
        # Only companies that don't keep our prompts or train on them.
        extra_body={"provider": {"data_collection": "deny"}},
    )
    choice, usage = response.choices[0], response.usage
    details = usage.completion_tokens_details
    return Answer(
        model=model,
        text=(choice.message.content or "").strip(),
        is_complete=choice.finish_reason == "stop",
        dollars=usage.cost,  # added by OpenRouter
        seconds=time.monotonic() - start,
        input_tokens=usage.prompt_tokens,
        output_tokens=usage.completion_tokens,
        thinking_tokens=(details and details.reasoning_tokens) or 0,
    )


def cited_numbers(text: str) -> list[int]:
    """The speech numbers used in the answer, each once."""
    numbers = [int(number) for group in CITATION.findall(text) for number in group.split(",")]
    return list(dict.fromkeys(numbers))


def add_links(text: str, sources: list[Source]) -> str:
    return link_citations(text, [source.speech.link for source in sources])


def link_citations(text: str, links: list[str]) -> str:
    """Turn [1] into a link to its source. A number we never gave the model is marked, not linked."""

    def link(number: int) -> str:
        if 1 <= number <= len(links):
            return f"[[{number}]]({links[number - 1]})"
        return f"[{number}: NO SUCH SPEECH]"

    return CITATION.sub(lambda match: "".join(link(int(number)) for number in match[1].split(",")), text)

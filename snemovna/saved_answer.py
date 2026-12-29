"""An answer saved with everything needed to check it, and the checks that don't need an LLM."""

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from snemovna.answer import cited_numbers

# An answer without a source is fine only if it says that it found nothing or gives no recommendation.
NO_ANSWER = re.compile(r"\b(nenašel|nenašla|nenalez|nepodařilo|nelze|nemohu|nemůžu|nevím|neobsahuj)", re.IGNORECASE)


class SavedAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    expected: str
    answer: str
    is_complete: bool
    steps: list[str]
    # Everything the LLM read, by the numbers it cites.
    sources: dict[int, str]

    @property
    def cited_sources(self) -> dict[int, str]:
        return {number: self.sources[number] for number in sorted(cited_numbers(self.answer)) if number in self.sources}

    def problems(self) -> list[str]:
        """What is wrong for sure. Free, and always the same result."""
        found = []
        if not self.answer:
            found.append("empty")
        if not self.is_complete:
            found.append("cut off")
        if missing := [number for number in cited_numbers(self.answer) if number not in self.sources]:
            found.append(f"cites sources that don't exist: {missing}")
        if self.answer and not cited_numbers(self.answer) and not NO_ANSWER.search(self.answer):
            found.append("no source")
        return found


ANSWERS = TypeAdapter(list[SavedAnswer])


def save_answers(answers: list[SavedAnswer], path: Path) -> None:
    path.write_bytes(ANSWERS.dump_json(answers, indent=2))


def load_answers(path: Path) -> list[SavedAnswer]:
    return ANSWERS.validate_json(path.read_bytes())

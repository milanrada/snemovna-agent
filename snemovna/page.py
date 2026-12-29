"""Turn one transcript page from psp.cz into data. See docs/data.md for the format."""

import html
import re
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from snemovna.download import DRAFT_MARK
from snemovna.speaker import Speaker

MONTHS = [
    "ledna", "února", "března", "dubna", "května", "června",
    "července", "srpna", "září", "října", "listopadu", "prosince",
]  # fmt: skip

DATE = re.compile(r'<p class="date">.*?(\d+)\. (\w+) (\d{4})')
BODY = re.compile(r"<!-- ex -->(.*?)<!-- sy -->", re.DOTALL)
PARAGRAPH = re.compile(r"<p\b([^>]*)>(.*?)(?=<p\b|$)", re.DOTALL)
SPEAKER = re.compile(r'<a [^>]*id="(r\d+)"[^>]*>(.*?)</a>(.*)', re.DOTALL)


class SpeechPart(BaseModel):
    """What one person says on one page. A long speech has parts on several pages."""

    model_config = ConfigDict(frozen=True)

    speaker: Speaker | None  # None: continues the last speech of the previous page
    anchor: str | None  # e.g. "r1", links to this speaker on the page
    content: str = Field(min_length=1)
    # Agenda item announced in this part, the last one if there are more.
    # The speeches that follow are about it.
    new_topic: str | None


class Page(BaseModel):
    """One transcript page"""

    model_config = ConfigDict(frozen=True)

    spoken_on: date
    is_draft: bool
    parts: list[SpeechPart]

    @classmethod
    def from_html(cls, source: str) -> Self:
        source = source.replace("&nbsp;", " ")
        body = BODY.search(source)
        if body is None:
            raise ValueError("page has no transcript")
        return cls(
            spoken_on=find_date(source),
            is_draft=DRAFT_MARK in source,
            parts=find_parts(body[1]),
        )


def find_date(source: str) -> date:
    """Read the date from the page header, e.g. "Pátek 14. listopadu 2025"."""
    match = DATE.search(source)
    if match is None:
        raise ValueError("page has no date")
    day, month, year = match.groups()
    return date(int(year), MONTHS.index(month) + 1, int(day))


def find_parts(body: str) -> list[SpeechPart]:
    """Split the transcript whenever the speaker changes."""
    parts: list[SpeechPart] = []
    speaker, anchor, topic = None, None, None
    lines: list[str] = []
    # Text before the first name is either the rest of a speech from the previous page,
    # or a note such as "(Jednání zahájeno v 9.00 hodin.)", which nobody said.
    is_speech = "(pokračuje " in body

    def finish_part() -> None:
        if is_speech and lines:
            content = "\n".join(lines)
            parts.append(
                SpeechPart(speaker=speaker, anchor=anchor, content=content, new_topic=topic)
            )

    for attributes, paragraph in PARAGRAPH.findall(body):
        if match := SPEAKER.search(paragraph):
            finish_part()
            speaker, anchor, topic = Speaker.from_label(to_text(match[2])), match[1], None
            lines, is_speech = [], True
            paragraph = match[3].replace("</b>:", "", 1)

        text = to_text(paragraph).removesuffix("***").strip()  # *** marks the end of the page
        if text:
            lines.append(text)
            if "align=center" in attributes:
                topic = text

    finish_part()
    return parts


def to_text(fragment: str) -> str:
    """Remove tags and extra spaces."""
    fragment = re.sub(r"<br\s*/?>", " ", fragment)
    fragment = re.sub(r"<!--.*?-->|<[^>]+>", "", fragment, flags=re.DOTALL)
    return " ".join(html.unescape(fragment).split())

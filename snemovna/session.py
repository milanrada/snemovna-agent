"""Join the pages of one session into speeches."""

from pathlib import Path

from snemovna.download import decode, is_published
from snemovna.page import Page
from snemovna.speech import Speech


def read_session(folder: Path, base_url: str) -> list[Speech]:
    """Read the downloaded pages of one session, e.g. data/raw/001, in order."""
    session = folder.name
    speeches: list[dict] = []
    topic: str | None = None
    previous: Page | None = None

    for path in sorted(folder.glob("s*.htm")):
        source = decode(path.read_bytes())
        if not is_published(source):
            previous = None
            continue
        page = Page.from_html(source)
        continues = bool(page.parts) and page.parts[0].speaker is None

        # A new day starts without a topic, but a debate can also run past midnight.
        if previous and page.spoken_on != previous.spoken_on and not continues:
            topic = None

        for part in page.parts:
            if part.speaker:
                speeches.append(
                    {
                        "session": int(session),
                        "order": len(speeches) + 1,
                        "speaker": part.speaker,
                        "topic": topic,
                        "content": part.content,
                        "link": f"{base_url}/{session}schuz/{path.name}#{part.anchor}",
                        "spoken_on": page.spoken_on,
                        "is_draft": page.is_draft,
                    }
                )
            elif previous:
                speeches[-1]["content"] += "\n" + part.content
                speeches[-1]["is_draft"] |= page.is_draft
            # Otherwise the page before isn't published yet, so we don't know who is speaking.
            topic = part.new_topic or topic

        previous = page

    return [Speech(**speech) for speech in speeches]

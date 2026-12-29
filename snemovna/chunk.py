"""Cut speeches into pieces that search can work with."""

from pydantic import BaseModel, ConfigDict

from snemovna.speech import Speech

MAX_CHARS = 2000
# Speeches this short are mostly the chair's procedure ("Děkuji, prosím pana ministra.").
# They say little, but their few words often match a question better than a real speech.
MIN_SPEECH_CHARS = 300


class Chunk(BaseModel):
    """A whole short speech, or a part of a long one"""

    model_config = ConfigDict(frozen=True)

    speech: Speech
    content: str

    @property
    def search_text(self) -> str:
        """The text with who said it and the topic, which the text alone often doesn't say."""
        speaker = self.speech.speaker
        return "\n".join([speaker.role or "", speaker.name, self.speech.topic or "", self.content])

    @property
    def is_searchable(self) -> bool:
        return len(self.speech.content) >= MIN_SPEECH_CHARS


def split_speech(speech: Speech, max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Split a speech between paragraphs. A single longer paragraph stays whole."""
    pieces: list[str] = []
    for paragraph in speech.content.split("\n"):
        if pieces and len(pieces[-1]) + len(paragraph) < max_chars:
            pieces[-1] += "\n" + paragraph
        else:
            pieces.append(paragraph)
    return [Chunk(speech=speech, content=piece) for piece in pieces]

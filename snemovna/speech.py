from datetime import date

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator

from snemovna.speaker import Speaker


class Speech(BaseModel):
    """Object representing one speech"""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    session: PositiveInt
    order: PositiveInt
    speaker: Speaker
    topic: str | None
    content: str = Field(min_length=1)
    link: str = Field(pattern=r"^https://www\.psp\.cz/")
    spoken_on: date
    is_draft: bool

    @field_validator("spoken_on")
    @classmethod
    def date_is_not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("must not be in the future")
        return value

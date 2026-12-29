from typing import Self

from pydantic import BaseModel, ConfigDict, Field

ONE_WORD_ROLES = {"Poslanec", "Poslankyně", "Senátor", "Senátorka", "Předsedající"}
# Longer roles end with one of these words, e.g. "Ministr zemědělství ČR".
ROLE_ENDINGS = {"PSP", "ČR", "republiky"}


class Speaker(BaseModel):
    """Person who gave a speech, and the role they spoke in"""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    name: str = Field(min_length=1)
    role: str | None = Field(min_length=1)

    @classmethod
    def from_label(cls, label: str) -> Self:
        """Split a label like "Poslanec Richard Brabec" into role and name.

        The role is None if the label contains only a name.
        """
        words = label.split()
        for i, word in enumerate(words):
            is_one_word_role = i == 0 and word in ONE_WORD_ROLES
            if is_one_word_role or word in ROLE_ENDINGS:
                return cls(role=" ".join(words[: i + 1]), name=" ".join(words[i + 1 :]))
        return cls(name=label, role=None)

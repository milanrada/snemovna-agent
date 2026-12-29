"""Find sentences where the answer itself judges a politician: that somebody lied, was wrong or contradicted themselves.

We only show what people said, with dates and links, and the reader decides. A verdict that somebody else said
is fine ("Hřib řekl, že premiér lhal", or a quotation), and so is saying that it can't be proved ("nelze potvrdit, že lhal").

An LLM reads the finished answer and copies such sentences. On 60 new sentences it caught all 30 verdicts, while word patterns
caught 10 and had more false alarms. The patterns are only a backup for when the LLM doesn't answer.
"""

import re
import time

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ConfigDict, ValidationError

from snemovna.answer import MODEL
from snemovna.trace import ModelCall, record_call

# Usually it takes 1-2 seconds. The visitor is waiting, so then the patterns are better than more waiting.
MOST_SECONDS = 15
MAX_TOKENS = 2000
PROMPT = """\
You check answers of a neutral chatbot about the Czech Chamber of Deputies. The chatbot may only report. It must never judge in its own voice that somebody lied, was wrong, contradicted themselves, or changed their opinion or story, however politely or indirectly it is said.

Copy every part of the answer that is such a judgement, exactly as it is written. Return an empty list if there is none.

It is a judgement if the answer itself says it, also when it gives reasons or a source for it.
It is not a judgement if:
- somebody else says it and the answer names who, or it is a quotation
- the answer says that somebody denied it, or that it can't be proved
- two statements stand side by side with their dates and no comment
- it is about something else than what a person said, for example a conflict between laws or the wording of a law

Examples:
"Premiér v červnu lhal." → judgement
"Podle poslance Nováka premiér v červnu lhal." → not a judgement
"V červnu řekl 10, v září 12." → not a judgement
"V červnu řekl 10, v září 12, takže si protiřečí." → judgement

The answer to check:
"""

# What a verdict about contradictions compares. "Rozpor" between other things, such as laws, is fine.
STATEMENTS = r"(?:výro\w+|tvrzení\w*|vyjádření\w*|prohlášení\w*|slov(?:a|y|ech|ům)?\b|slib\w*|údaj\w*|čísl\w*|co \w*(?:řík|řek|tvrd|uved|uvád|slíb|slib)\w*)"
CONTRADICTS = re.compile(
    # "v rozporu s tím, co říkal", but not "v rozporu s ústavou" or "rozpor mezi zákonem a vyhláškou".
    rf"\brozpor(?:u|y|ů|em|ech|ům)?\b(?= (?:se?|mezi)\b[^.;]*?{STATEMENTS})"
    r"|\brozpor(?:u|y|ů|em|ech|ům)?\b(?! (?:se?|mezi)\b)|\brozporn\w+"
    r"|\bodporuj\w*|\bprotiřeč\w*|\bneslučiteln\w*"
    # People can disagree, but their statements "se rozcházejí" only if we compare them.
    r"|\b(?:výrok|tvrzení|vyjádření|údaj|čísl)\w*(?: \w+){0,3} rozcház\w*"
    r"|\b(?:tvrdil|říkal|řekl|uvedl|hlásal|sliboval)\w* (?:\w+ )?(?:pravý |přesný )?opak\b|\bpopř\w+ (?:sám |sama )?sebe\b",
    re.IGNORECASE,
)
OPINION = r"(?:názor|postoj|stanovisk|verz|pozic|rétorik|výpověď)\w*"
LIED = re.compile(
    r"\blhal\w*|\blže\b|\blhát\b|\blhář\w*|\blež\b|\blži\b|\blží\b|\blživ\w*|\bnepravd\w*|\bklamal\w*|\boklamal\w*"
    r"|\b(?:z)?mýlil\w*|\bmýlí\b|\bmylně\b|\bmyln(?:ý|é|ou|ého)\b"
    r"|\bne(?:měl|má|řík|řekl|mluv)\w* (?:\w+ )?pravdu|\bpravdu ne(?:měl|má|řík|řekl|mluv)\w*"
    r"|\b(?:nesprávn|chybn)(?:ě|ý|é|á|ou|ého) (?:\w+ )?(?:uved|tvrd|řek|údaj|informac|čísl|tvrzení)\w*"
    r"|\b(?:uvedl|tvrdil|řekl)\w* (?:nesprávn|chybn)\w+"
    rf"|\b(?:změnil|obrátil|otočil|přehodnotil)\w* (?:\w+ ){{0,2}}{OPINION}|\b{OPINION} (?:\w+ ){{0,4}}(?:změnil|obrátil|otočil|přehodnotil)\w*"
    r"|\bo 180 stupňů\b|\bnázorov\w+ (?:obrat|veletoč)\w*",
    re.IGNORECASE,
)
# Said by somebody else: "podle Hřiba", "řekl, že", "obvinil ho z", "odmítl, že by".
SAID = re.compile(
    r"\bpodle (?!těchto|záznam|dostupn|dat\b|údaj|zdroj|projev)"
    r"|\b(?:řekl|uvedl|tvrdil|tvrdí|namítl|namítal|prohlásil|dodal|myslí si|kritizoval|říkal|říká|upozornil|zopakoval|připustil|přiznal|naznačil)\w*,? že\b"
    r"|\b(?:obvinil|obviňoval|obviňuj|viní|vinil|označil|nazval|vyčetl|vyčítal|vyčítá|vytkl|vytýkal|namítl|namítal|popřel|popírá|popíral|odmítl|odmítá|odmítal"
    r"|ohradil|omluvil|zpochybnil|ptal|zeptal|vyzval)\w*",
    re.IGNORECASE,
)
# "Premiér lhal, uvedl Hřib". Not "lhal, uvedl 75 000".
SAID_AFTER = re.compile(r"^[^,;:]*, (?:uvedl|řekl|prohlásil|tvrdil|dodal|myslí si|míní|namítl)\w* (?:\w+ ){0,3}?[A-ZÁČĎÉÍŇÓŘŠŤÚŽ]\w+")
QUOTED = re.compile(r"„[^“”]*[“”]|“[^”]*”|\"[^\"\n]*\"|»[^«]*«")
DENIED = re.compile(r"\b(?:nelze|nemohu|nemůžu|nedoká\w+|neprokaz\w+|neukaz\w+|neznamen\w+|nedoklád\w+|nenaš\w+|ani|není|nejde|nešlo)\b", re.IGNORECASE)
WHETHER = re.compile(r"\b(?:zda|jestli)\b", re.IGNORECASE)
# After these words a new thought starts: "nelze potvrdit, že lhal, ale jeho výroky si odporují".
NEW_THOUGHT = re.compile(r"[;:]|, (?:ale|což|takže|přesto|přičemž)\b|\blze ale\b", re.IGNORECASE)
CITATIONS = re.compile(r"\s*\[[^\]]*\]")
SENTENCE_END = re.compile(r"(?<!\d)[.!?](?=\s)|\n")


class Judgements(BaseModel):
    """What the LLM has to return"""

    model_config = ConfigDict(extra="forbid")

    judgements: list[str]


def find_verdicts(client: OpenAI, answer: str) -> tuple[list[str], ModelCall | None]:
    """What is wrong, as text for the LLM that wrote the answer, and what the check cost."""
    text = CITATIONS.sub("", answer)
    if not text.strip():
        return [], None
    start, call = time.monotonic(), None
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": PROMPT + text}],
            max_tokens=MAX_TOKENS,
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "judgements", "strict": True, "schema": Judgements.model_json_schema()},
            },
            timeout=MOST_SECONDS,
            extra_body={"provider": {"data_collection": "deny", "require_parameters": True}},
        )
        call = record_call(MODEL, response.usage, time.monotonic() - start)
        found = Judgements.model_validate_json(response.choices[0].message.content or "").judgements
    except (OpenAIError, ValidationError) as error:
        print(f"The LLM didn't check the verdicts, so word patterns did: {type(error).__name__}")
        found = verdicts_by_words(answer)
    return [explain(quote) for quote in dict.fromkeys(found)], call


def explain(quote: str) -> str:
    return (
        f'"{quote}": this is your own verdict about what somebody said. '
        "Only put the statements side by side, each with its date. Don't comment on the difference."
    )


def verdicts_by_words(answer: str) -> list[str]:
    """The words that sound like a verdict."""
    found = []
    text = QUOTED.sub("„…“", CITATIONS.sub("", answer).replace("*", ""))  # somebody else's words
    for sentence in SENTENCE_END.split(text):
        for pattern in (CONTRADICTS, LIED):
            for match in pattern.finditer(sentence):
                before = NEW_THOUGHT.split(sentence[: match.start()])[-1]
                is_denied = pattern is LIED and DENIED.search(before)
                is_said = SAID.search(before) or SAID_AFTER.search(sentence[match.end() :])
                if not is_said and not WHETHER.search(before) and not is_denied:
                    found.append(match[0])
    return found

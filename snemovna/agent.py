"""An agent: the LLM decides what to look up, our code looks it up, and the LLM answers.

The LLM can't touch the data itself. It only names a function and its arguments (tool calling).
"""

import hashlib
import json
import re
import time
from collections.abc import Callable
from datetime import date

from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from snemovna.answer import MAX_TOKENS, Answer, cited_numbers
from snemovna.check_names import NameCheck
from snemovna.check_dates import wrong_dates
from snemovna.check_question import REFUSAL, belongs_here
from snemovna.check_sources import explain, find_unsupported
from snemovna.check_speakers import wrong_speakers
from snemovna.check_verdicts import find_verdicts
from snemovna.chunk import Chunk
from snemovna.mentions import MentionSearch
from snemovna.offices import FoundOffices, OfficeSearch
from snemovna.prompt import STYLE, Source, describe, pick_sources
from snemovna.trace import Lookup, ModelCall, Trace, code_version, record_call
from snemovna.vote_search import FoundVote, VoteSearch

# Keeps the price and the waiting time under control.
MOST_LOOKUPS = 6
# How many chunks read_more returns: about 4,000 characters.
READ_MORE = 2
# Better than a wrong answer: shown if the answer has a mistake even after the LLM tried to correct it.
DONT_KNOW = "Na tuto otázku se mi nepodařilo spolehlivě odpovědět."
# An honest "I didn't find it" is shorter: at most 232 characters in 509 saved answers.
LONGEST_WITHOUT_SOURCE = 500
CORRECT_IT = """\
A check found mistakes in your answer:
{mistakes}

Write the whole answer again without them. Use only what the functions returned. If you aren't sure who holds an office, look it up with find_offices or leave it out. Don't mention this check."""
# [k7f], [k7f, m2x], and also [1], which the LLM shouldn't write.
CODES = re.compile(r"\[([a-z0-9]{1,3}(?:\s*,\s*[a-z0-9]{1,3})*)\]")

RULES = """\
You answer questions about the Czech Chamber of Deputies. Today is {today}. The data has speeches from November 2025 to {last_speech} and votes to {last_vote}. If the question is about something newer, say that the data doesn't have it yet.

Look things up with the functions, then answer:
- find_votes: whether something passed, when, and how parties and deputies voted. It's the official record.
- find_offices: who holds or held an office, since when, and what offices a person has had. Use it for every question about who somebody is or who leads something.
- search_speeches: what people said, and why.
- find_mentions: everybody who said a word, with their sentences. Use it for every question about who, which politicians or which parties are for or against something, want it or talk about it. search_speeches misses people who said it in one sentence.
- Who is for or against something: look at the people of every party in the results, in the government and in the opposition, not only at the first ones. Name people from both if they said it. If you found only one side, say so.
- Somebody's position is what they said themselves. If you only have it from another politician, start with who says it ("Podle Jana Nováka…"), and say that you didn't find their own words. Never present somebody as an opponent or a supporter only because a rival says so.
- Before a vote, somebody often only reads out other people's proposals ("Pořadové číslo 3, návrh podává poslanec Jan Novák"). Such a proposal is by the person named there, not by the one who reads it, and it says nothing about the reader's position or party. Name the author.
- Never recommend whom to vote for, and never say which party or politician fits or matches best, even if the question asks for it. Say that you don't give recommendations, then say who said what about the topic.
- Write somebody's party only if a function returned it for that person.
- read_more: the next or previous part of a speech. Long speeches come cut, and the note under them says how much is missing.
- You have {lookups} lookups. Use as few as you need, and try other words if nothing fits.

- Use only what the functions return. Never add facts from memory. If they don't answer the question, say that you didn't find it. That's much better than a wrong answer.
- Before you answer from a cut speech, decide if the missing part could change the answer. If the question asks what someone criticized, promised or argued, the main point can be there: read on. Don't read on if you already have the whole answer.
- A vote answers the question only if it's about the same thing. Say if it was a vote on the whole law or only on a change or procedure.
- A law approved by the Chamber doesn't have to be in force yet: the Senate (except for the state budget) and the president come after it. If there are more votes on one law, give the latest one and mention the earlier ones.
- Offices change, and the change is a part of the answer, not a related detail. Who holds an office: also say who held it right before and until when. Who somebody is: also say which leading offices they had until recently (government, chair of a party or of the Chamber).
- A speech shows only what was true on its day, and find_offices is more reliable for offices. If you know an office only from a speech, give its date and say that it may have changed.
- The data has offices in the masculine form (Ministr financí). Use the form that fits the person, as the speeches or the question do.
- "abstained or did not vote" is one value: never say only one of the two. "not logged in" doesn't say why.
- After every claim, copy the code of the source that says it, like [k7f] or [k7f][m2x]. The codes are in brackets before each source. Never number the sources yourself and never write links.
""" + STYLE

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_speeches",
            "description": "Search the transcripts by words and meaning. Returns parts of up to 10 speeches.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "What to look for, in Czech, in the words politicians use. Add the name of the speaker if it matters.",
                    }
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_mentions",
            "description": "Go through all speeches and list the people who said a word, each with their best sentences. For questions about who is for or against something.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "One to three Czech words for the same thing, e.g. konopí marihuana. One of them is enough, so leave out general words.",
                    },
                    "about": {
                        "type": "string",
                        "description": "Czech words people would use when they are for or against it, e.g. legalizace zákaz podporuji nesouhlasím. Sentences with them come first.",
                    },
                },
                "required": ["topic", "about"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_more",
            "description": "Read the part of a speech right before or after what you already have. Returns about 4,000 characters.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "The code of the speech, e.g. k7f"},
                    "direction": {"type": "string", "enum": ["before", "after"]},
                },
                "required": ["code", "direction"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_votes",
            "description": "Find votes with the result and how each party voted. Give a topic, dates, or both. "
            "With dates only, it lists the votes on whole laws.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "A few Czech words from the official name, e.g. of the law. No names of parties or deputies who voted.",
                    },
                    "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                    "date_to": {"type": "string", "description": "YYYY-MM-DD"},
                    "deputy": {"type": "string", "description": "To see how this person voted. The name in the basic form. If the question has only a surname, give only the surname."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_offices",
            "description": "Who is who: the president, the government, leaders and deputies of the Chamber, its committees and clubs, "
            "and chairs of parties, with dates. Give a person, an office, or both. It has no senators.",
            "parameters": {
                "type": "object",
                "properties": {
                    "person": {"type": "string", "description": "The name in the basic form, or only the surname."},
                    "office": {
                        "type": "string",
                        "description": "In Czech, e.g. ministr zemědělství, předseda vlády, předseda strany ODS, předseda klubu ODS, místopředseda Sněmovny. Only the office, no names.",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
]


class Citation(BaseModel):
    """What a number like [1] in the finished answer leads to"""

    model_config = ConfigDict(frozen=True)

    label: str
    link: str


class Toolbox:
    """Runs the functions for one question and gives everything they return a code.

    The LLM sees codes like [k7f], not numbers. With numbers it often cited [1] for the first source it used,
    like a footnote, although the source had another number. It can't do that with codes.
    """

    def __init__(self, search: Callable[[str], list[Chunk]], chunks: list[Chunk], votes: VoteSearch, offices: OfficeSearch) -> None:
        self.search = search
        self.chunks = chunks
        self.votes = votes
        self.offices = offices
        self.found: dict[str, Citation] = {}
        # What the LLM read under each code. One speech can come back with different parts.
        self.texts: dict[str, str] = {}
        # Which chunks of a cut speech the LLM saw last: from, up to (without it).
        self.places: dict[str, tuple[int, int]] = {}
        self.steps: list[str] = []
        # The same steps with time and size, and the requests to the LLM. For monitoring.
        self.lookups: list[Lookup] = []
        self.calls: list[ModelCall] = []
        # What the check found in the answers, also in those the LLM corrected.
        self.mistakes: list[str] = []
        # The codes in the order of the numbers in the finished answer.
        self.order: list[str] = []

    def run(self, name: str, arguments: str) -> str:
        self.steps.append(f"{name}({arguments})")
        start = time.monotonic()
        result = self.look_up(name, arguments)
        self.lookups.append(Lookup(name=name, arguments=arguments, seconds=time.monotonic() - start, characters=len(result)))
        return result

    def look_up(self, name: str, arguments: str) -> str:
        try:
            values = json.loads(arguments or "{}")
            if name == "search_speeches":
                return self.search_speeches(values["text"])
            if name == "find_mentions":
                return self.find_mentions(values["topic"], values["about"])
            if name == "read_more":
                return self.read_more(values["code"], values["direction"])
            if name == "find_votes":
                return self.find_votes(*(values.get(key) for key in ("topic", "date_from", "date_to", "deputy")))
            if name == "find_offices":
                return self.describe_found(*self.offices.find(values.get("person"), values.get("office")))
            return f"There is no function {name}."
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as error:
            return f"Wrong arguments: {error!r}"  # the LLM can fix them and try again

    def search_speeches(self, text: str) -> str:
        known = {citation.link for citation in self.found.values()}
        parts = []
        for source in pick_sources(self.search(text), self.chunks):
            speech = source.speech
            code = self.cite(f"{speech.speaker.name}, {speech.spoken_on:%-d. %-m. %Y}", speech.link)
            if speech.link in known:
                parts.append(f"[{code}] (you already have a part of this speech)\n{source.content}")
                self.remember(code, source.content)
            else:
                parts.append(describe(code, source))
                self.remember(code, parts[-1])
            self.places[code] = (source.start, source.end)
            parts[-1] += self.missing(code)
        return "\n\n".join(parts)

    def find_mentions(self, topic: str, about: str) -> str:
        parties = self.votes.parties()
        found, note = MentionSearch(self.chunks, parties).find(topic, about)
        parts = [note]
        for mention in found:
            speech = mention.chunk.speech
            code = self.cite(f"{speech.speaker.name}, {speech.spoken_on:%-d. %-m. %Y}", speech.link)
            party = parties.get(speech.speaker.name)
            parts.append(describe(code, Source(speech=speech, content=mention.text)) + f"\n({f'Party club: {party}' if party else 'Not a deputy: the data has no party for this person, so never name one'})")
            self.remember(code, parts[-1])
            # The LLM has only a few sentences, so read_more "after" starts with the whole part they are from.
            place = self.speech_chunks(code).index(mention.chunk)
            self.places.setdefault(code, (place, place))
        return "\n\n".join(parts)

    def read_more(self, code: str, direction: str) -> str:
        code = code.strip("[]")
        if code not in self.places:
            return f"There is no speech {code}."
        speech = self.speech_chunks(code)
        start, end = self.places[code]
        if direction == "before":
            start, end = max(0, start - READ_MORE), start
        elif direction == "after":
            start, end = end, min(len(speech), end + READ_MORE)
        else:
            return "The direction is before or after."
        if start == end:
            return f"Nothing is missing {direction} it."
        content = "\n".join(chunk.content for chunk in speech[start:end])
        self.remember(code, content)
        # What the LLM has now is one longer piece.
        self.places[code] = (min(start, self.places[code][0]), max(end, self.places[code][1]))
        return f"[{code}] ({direction} what you already have)\n{content}{self.missing(code)}"

    def speech_chunks(self, code: str) -> list[Chunk]:
        return [chunk for chunk in self.chunks if chunk.speech.link == self.found[code].link]

    def missing(self, code: str) -> str:
        """A note for the LLM: how much of the speech it doesn't see."""
        speech = self.speech_chunks(code)
        start, end = self.places[code]
        before, after = (sum(len(chunk.content) for chunk in part) for part in (speech[:start], speech[end:]))
        if not before and not after:
            return ""
        return f"\n(cut speech {code}: {before} characters are missing before this part and {after} after it)"

    def find_votes(self, topic: str | None, date_from: str | None, date_to: str | None, deputy: str | None) -> str:
        return self.describe_found(*self.votes.find(topic, date_from, date_to, deputy))

    def describe_found(self, found: list[FoundVote] | list[FoundOffices], note: str) -> str:
        parts = [note]
        for item in found:
            code = self.cite(item.label, item.link)
            parts.append(f"[{code}] {item.text}")
            self.remember(code, parts[-1])
        return "\n\n".join(parts)

    def remember(self, code: str, text: str) -> None:
        known = self.texts.get(code, "")
        if text not in known:
            self.texts[code] = f"{known}\n\n{text}".strip()

    def cite(self, label: str, link: str) -> str:
        """The code of a source. The same source always gets the same one."""
        citation = Citation(label=label, link=link)
        attempt = 0
        while self.found.setdefault(code := make_code(f"{link}{attempt or ''}"), citation) != citation:
            attempt += 1  # another source already has this code
        return code

    def number(self, text: str) -> str:
        """Turn the codes into [1], [2]… in the order the reader meets them. A code we never gave becomes [0]."""

        def numbers(match: re.Match) -> str:
            codes = re.split(r"\s*,\s*", match[1])
            return "".join(f"[{self.order.index(code) + 1 if code in self.order else 0}]" for code in codes)

        used = [code for group in CODES.findall(text) for code in re.split(r"\s*,\s*", group) if code in self.found]
        self.order = list(dict.fromkeys([*used, *self.found]))
        return CODES.sub(numbers, text)

    @property
    def speakers(self) -> dict[str, str]:
        """Who speaks under each code. Votes and offices aren't here."""
        names = {chunk.speech.link: chunk.speech.speaker.name for chunk in self.chunks}
        return {code: names[self.found[code].link] for code in self.places}

    @property
    def dates(self) -> dict[str, date]:
        """When each speech was given."""
        days = {chunk.speech.link: chunk.speech.spoken_on for chunk in self.chunks}
        return {code: days[self.found[code].link] for code in self.places}

    @property
    def last_speech(self) -> str:
        return max((chunk.speech.spoken_on.isoformat() for chunk in self.chunks), default="(none)")

    @property
    def last_vote(self) -> str:
        return self.votes.last_vote[:10]

    @property
    def citations(self) -> list[Citation]:
        """Everything that was found, by the numbers in the finished answer."""
        return [self.found[code] for code in self.order]

    @property
    def sources(self) -> dict[int, str]:
        return {n: self.texts[code].replace(f"[{code}]", f"[{n}]", 1) for n, code in enumerate(self.order, 1)}


def make_code(text: str) -> str:
    """Letter, digit, letter, such as k7f. It has no order, and it can't be mistaken for a number or a word."""
    letters = "abcdefghjkmnpqrstuvwxyz"  # without i, l and o, which look like 1 and 0
    value = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8])
    return letters[value % 23] + str(value // 23 % 10) + letters[value // 230 % 23]


def find_mistakes(client: OpenAI, text: str, question: str, toolbox: Toolbox, names: NameCheck) -> list[str]:
    codes = {code for group in CODES.findall(text) for code in re.split(r"\s*,\s*", group)}
    unknown = [f"[{code}]: there is no source with this code." for code in sorted(codes - set(toolbox.found))]
    verdicts, call = find_verdicts(client, text)
    if call:
        toolbox.calls.append(call)  # it's a part of what the answer costs
    wrong_names = names.mistakes(text, "\n".join([question, *toolbox.texts.values()]))
    speakers = toolbox.speakers
    wrong_sources = wrong_speakers(text, speakers, names.people) + wrong_dates(text, speakers, toolbox.dates, names.people)
    unsupported, calls = find_unsupported(client, question, text, [source for code, source in toolbox.texts.items() if code in codes])
    toolbox.calls += calls
    return (
        unknown + unrelated_text(text, codes & set(toolbox.found)) + wrong_names + wrong_sources + verdicts
        + [explain(claim) for claim in unsupported]
    )  # fmt: skip


def unrelated_text(text: str, sources: set[str]) -> list[str]:
    """Signs that the answer isn't about the Chamber, if the gatekeeper let such a question through."""
    if "```" in text:
        return ["The answer has program code. You only answer questions about the Chamber: leave the code out."]
    if not sources and len(text) > LONGEST_WITHOUT_SOURCE:
        return ["This is a long answer without any source. Cite the sources, or say in one sentence that you didn't find it."]
    return []


def answer_question(client: OpenAI, model: str, question: str, toolbox: Toolbox, names: NameCheck, today: date) -> Answer:
    """Let the model look things up until it answers. If the answer has a mistake, it can correct it once."""
    start = time.monotonic()
    belongs, check = belongs_here(client, question)
    toolbox.calls.append(check)
    if not belongs:
        return make_answer(model, REFUSAL, True, toolbox, start)
    messages: list[dict] = [
        {"role": "system", "content": RULES.format(today=today, lookups=MOST_LOOKUPS, last_speech=toolbox.last_speech, last_vote=toolbox.last_vote)},
        {"role": "user", "content": question},
    ]
    is_corrected = False
    while True:
        lookups = len(toolbox.steps)
        # First it has to look something up, so it can't answer from memory. After the last lookup it has to answer.
        choice = "required" if lookups == 0 else "auto" if lookups < MOST_LOOKUPS else "none"
        asked = time.monotonic()
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOLS,
            tool_choice=choice,
            max_tokens=MAX_TOKENS,
            extra_body={"provider": {"data_collection": "deny"}},
        )
        reply = response.choices[0]
        toolbox.calls.append(record_call(model, response.usage, time.monotonic() - asked))

        calls = reply.message.tool_calls or []
        if not calls or choice == "none":
            text = (reply.message.content or "").strip()
            if mistakes := find_mistakes(client, text, question, toolbox, names):
                toolbox.mistakes += mistakes
                if not is_corrected:
                    is_corrected = True
                    messages.append({"role": "assistant", "content": text})
                    messages.append({"role": "user", "content": CORRECT_IT.format(mistakes="\n".join(f"- {m}" for m in mistakes))})
                    continue
                text = DONT_KNOW
            return make_answer(model, toolbox.number(text), reply.finish_reason == "stop", toolbox, start)
        messages.append(reply.message.model_dump(exclude_none=True))
        for call in calls:
            is_allowed = len(toolbox.steps) < MOST_LOOKUPS
            result = toolbox.run(call.function.name, call.function.arguments) if is_allowed else "No lookups left. Answer now."
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})


def make_answer(model: str, text: str, is_complete: bool, toolbox: Toolbox, start: float) -> Answer:
    """The text with what all the requests cost."""
    return Answer(
        model=model,
        text=text,
        is_complete=is_complete,
        dollars=sum(call.dollars or 0 for call in toolbox.calls),
        seconds=time.monotonic() - start,
        input_tokens=sum(call.input_tokens for call in toolbox.calls),
        output_tokens=sum(call.output_tokens for call in toolbox.calls),
        thinking_tokens=sum(call.thinking_tokens for call in toolbox.calls),
    )


def make_trace(run: str, model: str, question: str, toolbox: Toolbox, result: Answer | Exception, seconds: float) -> Trace:
    """Everything we know about how the answer was made. An answer that failed has a trace too."""
    answer = result if isinstance(result, Answer) else None
    numbers = cited_numbers(answer.text) if answer else []
    return Trace(
        run=run,
        version=code_version(),
        model=model,
        question=question,
        answer=answer.text if answer else None,
        error=None if answer else f"{type(result).__name__}: {result}",
        is_complete=answer.is_complete if answer else False,
        gave_up=answer is not None and answer.text == DONT_KNOW,
        refused=answer is not None and answer.text == REFUSAL,
        seconds=seconds,
        calls=toolbox.calls,
        lookups=toolbox.lookups,
        mistakes=toolbox.mistakes,
        read=[citation.link for citation in toolbox.found.values()],
        cited=[toolbox.citations[number - 1].link for number in numbers if 1 <= number <= len(toolbox.citations)],
    )

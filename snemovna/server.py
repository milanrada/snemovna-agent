"""The web chat: a page in web/ and a small API for it.

Usage (each question costs about $0.002):
    uv run -m snemovna.server                 # prints a private link for this computer
    uv run -m snemovna.server --port 9000

Only people with the private link can ask. Its key is ACCESS_KEY in .env, or a new one at each start. It's after # in the
link, so the browser doesn't send it with the address, and it doesn't end up in the logs of servers on the way.
"""

import argparse
import os
import re
import secrets
import time
from collections.abc import Callable
from datetime import date
from threading import BoundedSemaphore, Lock
from typing import Annotated

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAIError
from pydantic import BaseModel, StringConstraints

from snemovna.agent import Citation, Toolbox, answer_question, make_trace
from snemovna.answer import MODEL, Answer, cited_numbers, make_client
from snemovna.check_names import NameCheck
from snemovna.check_question import QuestionNotChecked
from snemovna.chunk import Chunk
from snemovna.download import PROJECT_DIR
from snemovna.embed import keep_awake
from snemovna.evaluate import load_chunks
from snemovna.hybrid import DEPTH, load_hybrid
from snemovna.offices import OfficeSearch
from snemovna.spending import MOST_FOR_CHECK, SpendingLimit
from snemovna.trace import TraceStore
from snemovna.vote_search import VoteSearch
from snemovna.votes import DATABASE

WEB_DIR = PROJECT_DIR / "web"
# How many questions can be answered at the same time. The others are asked to wait.
MOST_AT_ONCE = 3
# A request with the longest question has about 3,000 bytes. Without this, anybody could fill the memory, even without the key.
MOST_BYTES = 10_000
LONGEST_QUESTION = 500
HEADERS = {
    # The page can load only our own files, so even a wrong answer can't bring in foreign code.
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex",
}


class DataState(BaseModel):
    """How recent the data is"""

    last_speech: date
    last_vote: date


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=LONGEST_QUESTION)]


class SourceLink(BaseModel):
    number: int
    label: str
    link: str


class Reply(BaseModel):
    text: str
    sources: list[SourceLink]
    is_complete: bool


type Ask = Callable[[str], tuple[Toolbox, Answer | Exception]]


def create_app(ask: Ask, state: DataState, key: str, limit: SpendingLimit) -> FastAPI:
    """Everything it needs comes from outside, so tests can use a fake LLM."""
    # Without the automatic pages that describe the API.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    places = BoundedSemaphore(MOST_AT_ONCE)

    def check_key(x_access_key: Annotated[str, Header()] = "") -> None:
        # Takes the same time for every wrong key, so it can't be guessed letter by letter.
        if not secrets.compare_digest(x_access_key.encode(), key.encode()):
            raise HTTPException(401, "Tento odkaz neplatí. Otevřete prosím celý odkaz, který jste dostali.")

    @app.middleware("http")
    async def add_headers(request: Request, call_next):
        response = refuse_size(request) or await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/api/state", dependencies=[Depends(check_key)])
    def get_state() -> DataState:
        return state

    # Without async: FastAPI then runs it in its own thread, and other requests don't wait.
    @app.post("/api/ask", dependencies=[Depends(check_key)])
    def post_question(body: Question) -> Reply:
        if not places.acquire(blocking=False):
            raise HTTPException(503, "Právě odpovídám jiným lidem. Zkuste to prosím za chvíli.")
        try:
            reserved = limit.reserve()
            if reserved is None:
                raise HTTPException(429, "Dnešní limit na otázky je vyčerpaný. Zkuste to prosím zítra.")
            toolbox, answer = ask(body.question)
            if isinstance(answer, QuestionNotChecked):
                limit.settle(reserved, MOST_FOR_CHECK if answer.dollars is None else answer.dollars)
            if isinstance(answer, Exception):
                # Otherwise the money stays set aside, because we don't know what the failed request cost.
                raise HTTPException(502, "Odpověď se nepodařilo získat. Zkuste to prosím znovu.")
            if all(call.dollars is not None for call in toolbox.calls):
                limit.settle(reserved, answer.dollars)
        finally:
            places.release()
        return Reply(text=answer.text, sources=cited_sources(answer.text, toolbox.citations), is_complete=answer.is_complete)

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True))
    return app


def refuse_size(request: Request) -> JSONResponse | None:
    """FastAPI reads the whole body before it checks the key, so this looks only at the size in the header."""
    if request.method in ("GET", "HEAD"):
        return None  # nothing reads their body
    size = request.headers.get("content-length", "")
    if not re.fullmatch(r"[0-9]+", size):
        return JSONResponse({"detail": "Chybí velikost požadavku."}, 411)
    if len(size) > 9 or int(size) > MOST_BYTES:
        return JSONResponse({"detail": "Otázka je příliš dlouhá."}, 413)
    return None


def cited_sources(text: str, citations: list[Citation]) -> list[SourceLink]:
    """Only what the answer cites, by numbers."""
    numbers = sorted(number for number in cited_numbers(text) if 1 <= number <= len(citations))
    return [SourceLink(number=n, label=citations[n - 1].label, link=citations[n - 1].link) for n in numbers]


def load_agent() -> tuple[Ask, DataState]:
    """Prepare the data and the search once, for all questions."""
    client = make_client()
    chunks = load_chunks()
    index = load_hybrid(chunks)
    names = NameCheck(DATABASE, {chunk.speech.speaker.name for chunk in chunks})
    lock = Lock()

    def search(text: str) -> list[Chunk]:
        with lock:  # the embedding model takes one question at a time
            return index.search(text, DEPTH)

    def ask(question: str) -> tuple[Toolbox, Answer | Exception]:
        votes, offices = VoteSearch(DATABASE), OfficeSearch(DATABASE)
        toolbox = Toolbox(search, chunks, votes, offices)
        start = time.monotonic()
        result: Answer | Exception
        try:
            result = answer_question(client, MODEL, question, toolbox, names, date.today())
        except OpenAIError as error:
            result = error
        finally:
            votes.database.close()
            offices.database.close()
        TraceStore().save(make_trace("web", MODEL, question, toolbox, result, time.monotonic() - start))
        return toolbox, result

    votes = VoteSearch(DATABASE)
    state = DataState(last_speech=max(chunk.speech.spoken_on for chunk in chunks), last_vote=votes.last_vote[:10])
    votes.database.close()
    return ask, state


def main() -> None:
    parser = argparse.ArgumentParser(description="The web chat.")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets other computers in")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    load_dotenv(PROJECT_DIR / ".env")
    key = os.environ.get("ACCESS_KEY") or secrets.token_urlsafe(16)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,}", key):
        parser.error("ACCESS_KEY needs at least 16 letters without accents, digits, - or _")
    limit = SpendingLimit(float(os.environ.get("DAILY_LIMIT_DOLLARS") or 0.5))
    keep_awake()  # a sleeping Mac doesn't answer; with the lid closed it sleeps anyway
    print("Loading the data and the search…", flush=True)
    app = create_app(*load_agent(), key, limit)
    print(f"\nPrivate link: http://127.0.0.1:{args.port}/#{key}\nDaily limit: ${limit.dollars_a_day:.2f}\n", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

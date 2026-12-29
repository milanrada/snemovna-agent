# Sněmovna agent

An agent that answers questions about the proceedings of the Czech Chamber of Deputies (Poslanecká sněmovna), using public data from [psp.cz](https://www.psp.cz). Every answer should say who said it and when, and link to the source.

## Why

Holding politicians to account is a basic right of every citizen. What is said in parliament is public, but hard to search through. This open source project aims to make it easy for anyone to find out who said what, and to check it at the source.

The project is **independent and apolitical**. It isn't connected to any party, politician or institution, and the agent must stay neutral: it reports what was said, without opinions.

## Status

The project is built step by step. **The agent answers questions in the terminal and in a simple web chat, from the transcripts, votes and offices** ([how search works](docs/search.md)). See the [plan](docs/plan.md) for what comes next.

**Answers can be wrong.** An AI writes them, so check the linked source before you share one. This is an early version, not an official or complete record. How good it is ([all results](RESULTS.md)):

| Measured in December 2026, judged by another AI | Good | Correct |
|---|---|---|
| 100 questions, average of three runs | 81% | 98% |
| Of those, the 23 questions never used for improving it | 68% | 96% |
| A later run of the 77 everyday questions | 81% | 92% |

*Good* means correct, complete, fair and supported by the source. The newest version was judged only in part.

Known problems:

- An answer without any link isn't compared with the sources.
- The check of names sometimes stops a right answer, for example one with "prezidentem před Petrem Pavlem".
- Lists such as "who is for and who is against" can miss somebody.
- It only knows this term, from November 2025, and nothing said outside the Chamber.

## Getting started

You need [uv](https://docs.astral.sh/uv/), which installs the right Python version and the libraries for you.

```sh
cp .env.example .env               # settings; add your OpenRouter key there
uv run -m snemovna.update          # download everything and prepare the search
uv run -m snemovna.ask "Co říkal Babiš o důchodech?"
```

Or in the browser: this prints a private link, and stops answering when the daily limit (`DAILY_LIMIT_DOLLARS`) is used up.

```sh
uv run -m snemovna.server
```

To let other people try it, see [testing](docs/testing.md).

Asking needs an [OpenRouter](https://openrouter.ai) key in `.env`, and you pay for it: one answer costs about $0.0025. The download, the search data and the tests need no key.

Your questions and the answers are saved on your computer in `data/traces.db`. OpenRouter passes the questions on to a company that runs the model; we allow only those that don't collect them.

Run the update again at any time: it gets only new pages and drafts, and prepares only new or corrected texts. The first one takes about 5 hours: 3 for the download, which pauses before each page to go easy on the server, and 2 for the search. It can be stopped and continues where it was.

## How it works

```
psp.cz  →  download  →  data/raw/  →  parse and validate  →  search and votes  →  agent
           done                       done                   done                done
```

## Structure

| Path | What it is |
|---|---|
| `snemovna/` | The code |
| `snemovna/update.py` | Brings all data up to date: `uv run -m snemovna.update` |
| `snemovna/download.py` | Downloads transcripts from psp.cz |
| `snemovna/page.py` | Splits one page into parts by speaker |
| `snemovna/session.py` | Joins the pages of a session into speeches |
| `snemovna/speech.py`, `snemovna/speaker.py` | A speech and its speaker, with validation |
| `data/raw/` | Downloaded files, not in git |
| `snemovna/chunk.py` | Cuts speeches into pieces for search |
| `snemovna/search.py` | Finds pieces by keywords |
| `snemovna/embed.py` | Finds pieces by meaning (embeddings): `uv run -m snemovna.embed` |
| `snemovna/hybrid.py` | Combines both searches |
| `snemovna/evaluate.py` | Measures search: `uv run -m snemovna.evaluate` |
| `snemovna/votes.py` | Votes in a database, and how the parties voted: `uv run -m snemovna.votes 37 428` |
| `snemovna/vote_topics.py` | Finds out from the transcripts what each vote was about |
| `snemovna/prompt.py` | Builds the text the LLM gets: rules, speeches and the question |
| `snemovna/answer.py` | Sends it to the LLM and turns `[1]` into links |
| `snemovna/agent.py` | The agent: the LLM decides what to look up, our code looks it up |
| `snemovna/vote_search.py` | Finds votes by topic, date and deputy |
| `snemovna/offices.py`, `snemovna/party_chairs.toml` | Who is who: who held which office and when |
| `snemovna/server.py` | The web chat's server: `uv run -m snemovna.server` |
| `snemovna/spending.py` | The daily spending limit of the web chat |
| `web/` | The page of the web chat, without any framework |
| `snemovna/mentions.py` | Finds everybody who said a word, for questions about who is for or against |
| `snemovna/check_question.py` | The gatekeeper: a short LLM request refuses questions that have nothing to do with the Chamber |
| `snemovna/check_names.py` | Checks names and offices in an answer against the official data, without an LLM |
| `snemovna/check_speakers.py` | Checks that a statement is by the person whose speech is cited, without an LLM |
| `snemovna/check_dates.py` | Checks that the cited speech is from the day the answer says, without an LLM |
| `snemovna/check_verdicts.py` | An LLM finds sentences where the answer itself says that somebody lied, was wrong or contradicted themselves |
| `snemovna/check_sources.py` | An LLM finds claims that the cited sources don't say |
| `snemovna/evaluate_sources.py` | Measures this check on answers with known mistakes |
| `snemovna/evaluate_correction.py` | Plants mistakes in answers, to see if the LLM corrects them |
| `snemovna/evaluate_agent.py` | Lets the agent answer the eval questions |
| `snemovna/saved_answer.py` | An answer saved with its sources, and checks that don't need an LLM |
| `snemovna/judge.py` | Another LLM checks an answer: source, correct, complete, fair |
| `snemovna/evaluate_judge.py` | Tests the judge on answers with known mistakes |
| `snemovna/judge_answers.py` | Lets the judge check all answers of a saved run |
| `snemovna/trace.py` | Monitoring: records the cost, time, lookups and mistakes of each answer in `data/traces.db` |
| `snemovna/report.py` | Shows cost, speed, mistakes and quality, and compares two runs: `uv run -m snemovna.report` |
| `snemovna/ask.py` | Answers your question: `uv run -m snemovna.ask` |
| `snemovna/compare.py` | Asks several models the same questions |
| `snemovna/rewrite.py`, `snemovna/evaluate_rewrites.py` | Experiment: rewrites the question before the search and measures it |
| `tests/` | Tests: `uv run -m unittest` |
| `evals/questions.toml` | Questions with checked answers, for measuring the agent |
| `evals/unrelated.toml` | Requests that the gatekeeper should refuse |
| `evals/judge_cases.json`, `evals/source_cases.toml` | Answers with **known mistakes**, for testing the checks. Don't take them as facts |
| `RESULTS.md` | [Scores of each version](RESULTS.md) |
| `docs/search.md` | [How search works](docs/search.md) |
| `docs/data.md` | [What the data looks like and how it's validated](docs/data.md) |
| `docs/plan.md` | [Plan and current step](docs/plan.md) |
| `.env.example` | Template for settings |
| `CONTRIBUTING.md` | [How to help](CONTRIBUTING.md) |
| `CLAUDE.md`, `AGENTS.md`, `.claude/` | Instructions for AI assistants |

## Contributing

Everybody can help, also without programming: a wrong answer with a link to the right source is worth a lot. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Data source

Transcripts, votes and offices come from the [Chamber of Deputies](https://www.psp.cz/eknih/2025ps/stenprot/) and its [open data](https://www.psp.cz/sqw/hp.sqw?k=1300). They aren't in this repository; you download them yourself. Chairs of parties come from the websites of the parties and the news.

## License

[AGPL-3.0](LICENSE). You can use, change and share the code. If you run a changed version as a public service, you must offer its source code to the users.

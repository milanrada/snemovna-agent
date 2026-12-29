# How search works

The agent can't read all 25,158 speeches for every question, so search picks the few chunks worth reading.

```
PREPARED ONCE                                   FOR EVERY QUESTION

psp.cz pages                                    "Co slíbil ministr zdravotnictví…?"
   │ download.py                                    │
   ▼                                                ├───────────────────────┐
pages ─ page.py, session.py ─▶ speeches             ▼                       ▼
   │ chunk.py                               keyword search          search by meaning
   ▼                                        (search.py)             (embed.py)
chunks of up to 2,000 characters            shared words            closest vectors
   │                                                │                       │
   ├─▶ keyword index (in memory, seconds)           └──────────┬────────────┘
   └─▶ vectors (embed.py, about 2 hours,                       ▼
       saved in data/vectors/)                      combined (hybrid.py, RRF)
                                                               ▼
                                                    best chunks → the LLM
```

## The steps

| Step | File | What it does |
|---|---|---|
| Chunks | `chunk.py` | Cuts long speeches between paragraphs. Each chunk keeps the speaker, topic and link. Speeches under 300 characters are left out of search: they're mostly the chair's procedure, and their few words often match a question better than a real speech does. |
| Keyword search | `search.py` | BM25: adds up a weight for every word the question shares with a chunk. Rare words weigh more ("a" 0.1, "zubař" 7.6). Compares only the first 5 letters of each word, because Czech changes endings. |
| Search by meaning | `embed.py` | The Harrier model turns each text into 1,024 numbers (a vector). Similar meaning gives a similar direction, so "zubař" and "stomatolog" end up close. Making vectors for all chunks takes about 2 hours, once; searching them takes milliseconds. |
| Combining | `hybrid.py` | Reciprocal Rank Fusion: a chunk gets 1 ÷ (60 + its place) from each list, and the scores are added. |
| Measuring | `evaluate.py` | Runs the questions from `evals/questions.toml` and prints where each search puts the right speeches. Results are in [RESULTS.md](../RESULTS.md). |

## What each search is good at

| | Keyword | Meaning |
|---|---|---|
| Names, numbers, law codes | strong | weaker |
| Synonyms ("zubař" ↔ "stomatolog") | can't | strong |
| Czech word forms | rough (first 5 letters: "místopředseda" looks like "místo") | handles them |
| Why a chunk was found | visible: the shared words | hard to explain |

## Known weak spots

- **One sentence in a long speech.** A 2,000-character chunk of a minister's speech in a big debate covers many topics, so its vector is an average of them and one important sentence gets lost. Smaller chunks help in a first test (see the notebook).
- **Opposites look alike.** "Zvýšíme daně" and "Nezvýšíme daně" have almost the same vector. Search finds the topic, not who is for or against, so the answer must read the text carefully.
- **Topic of a speech that opens a new agenda item.** It's saved under the previous item.

## Commands

```
uv run -m snemovna.embed       # make vectors: hours the first time (can be stopped), then only for new or corrected texts
uv run -m snemovna.evaluate    # measure all three searches
```

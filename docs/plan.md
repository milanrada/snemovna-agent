# Iteration plan

**Current step: version 1, step 5** (real questions in the web chat). Step 2 measured 81% good and 98% correct on all 100 questions. One later run of the 77 everyday ones was lower, 81% and 92%, and the newest version was judged only in part, see `RESULTS.md`.

## Version 1

A web chat that we and 5–10 invited people can use through a private link. It's finished when:

- **Quality:** 100 questions, three judged runs. On average at least 80% of the answers are good and at least 95% are correct, with no invented people and no verdicts of our own.
- **Data:** one command downloads everything new, and the page shows how recent the data is.
- **Web:** a question gets an answer with links. There's a daily spending limit and a note that AI wrote the answer.
- **Real use:** the testers ask at least 50 questions of their own, and we fix the serious mistakes.

### The way there

These five steps are all of version 1.

| # | Step | Done when | Limit |
|---|---|---|---|
| 1 | Check of verdicts | Luna is tested as a checker on 60 sentences | One try: we add it only if it's clearly better than the word patterns |
| 2 | Quality | The target above is measured | At most two rounds of fixes |
| 3 | Data command | One command updates transcripts, votes and the search | One PR |
| 4 | Web chat | The target above works on a computer | No accounts, no history, no follow-up questions |
| 5 | Testers | 50 questions asked through a private link, serious mistakes fixed | Serious: a wrong fact, an invented person or a verdict of our own |

If the quality isn't there after two rounds of fixes, we stop and decide: show it to the testers with the known weak spots, or lower the target.

**New ideas wait for version 2.** Version 1 grows only for something with a really big impact, and then we write here what and why.

- **Refusing unrelated questions** (added on 2026-12-27, before the testers): in a test the chat wrote a calculator script. Without this, anybody with the link could use it as a free general chatbot, and a poem or a campaign speech could be shared as its opinion. See `snemovna/check_question.py`.

### Not in version 1

- Steps 8, 9 and 12 below, search by speaker or date, another search model, more savings, conversations.
- A public launch: a lawyer's check, a privacy policy, limits per visitor and automatic updates.

## Steps

0. Look at one session's transcript; write 10–30 questions with verifiable answers (the eval set).
1. Skipped: whole transcript in the prompt. It fits only one session, while the questions span many. Keyword search is the baseline instead.
2. Chunking by speech + keyword search (BM25); measure recall@k.
3. Embeddings; compare models (Harrier, Qwen3, Seznam). The vectors fit in memory (160 MB, 7 ms per search), so a vector DB waits for step 11.
4. Hybrid search (BM25 + vectors, merged with RRF).
5. Answers with citations + faithfulness check (does the answer match the source?).
   - Model: GPT-6 Luna through OpenRouter, chosen on 2026-12-22 (see `RESULTS.md`). Mistral 5 Flash is the European backup.
   - On disputed topics also check that the answer shows both sides. Every sentence can be true and the answer still unfair.
   - Then positions on a topic ("who is for legalizing marijuana and who is against?"): collect every speech about it, let a cheap model read each one for a position and an exact quote, check the quote in code, group by person: for, partly, against, unclear. No ranking by "most" or "least", and say that the others didn't speak about it. Votes come in step 7.
6. Query rewriting / reranking.
   - First try on 2026-12-22 (see `RESULTS.md`): promising, not proven. Next: about 30 new held-out questions, written the way visitors would ask, then compare the original question with "better question + made-up speech" once.
7. Votes, and the agent: search speeches + look up votes.
   - Database of votes from the open data of psp.cz (`snemovna/votes.py`).
   - What each vote was about, taken from the chair's words in the transcript (`snemovna/vote_topics.py`).
   - Fixed functions the LLM can call (tool calling), see `snemovna/agent.py`. It doesn't write its own SQL: a slightly wrong query gives a wrong number that looks right, and "I don't know" is better than that.
   - The judge: Claude Sonnet 5.6 checks every answer against its sources and the expected answer, see `snemovna/judge.py`.
   - Luna can read on in a cut speech (`read_more`). Our three judged runs had 37, 42 and 39 good answers of 54, but one run is too little to compare versions.
   - Who is who (`find_offices`, see `snemovna/offices.py`): offices with dates from psp.cz, and our list of party chairs.
   - Names and offices in every answer are checked with code (`snemovna/check_names.py`). The LLM can correct a mistake once; after a second one the visitor gets "I don't know", without a warning or the wrong text.
   - Who said it: the person next to words such as "uvedl" must be the speaker of the cited speech (`snemovna/check_speakers.py`).
   - When they said it: the date next to such words must be the date of the cited speech (`snemovna/check_dates.py`).
   - What they said: Luna compares every answer with the texts of its sources in a separate request (`snemovna/check_sources.py`). If this check fails, there is no answer.
   - Verdicts of our own, such as "his statements contradict each other", are found by Luna in a separate request (`snemovna/check_verdicts.py`), and then corrected the same way.
8. Promises: election programmes of all parties, the coalition agreement and the government's programme statement. Show the promise, what happened and the links; no verdict and no percentage of our own.
   - Start with two official documents: [what the government promised](https://vlada.gov.cz/assets/vlada/programove-prohlaseni/programove-prohlaseni-vlady.pdf) and [how it rates itself](https://vlada.gov.cz/assets/media-centrum/aktualne/Plneni-programoveho-prohlaseni-vlady-za-rok-2026.pdf). Always say that the rating is the government's own.
   - Download the documents into our data instead of searching the web in every answer: we choose the sources, and we can test the answers.
9. "Who should I vote for?": no recommendation. Ask which topics matter (not the person's opinions) and show what every party said about them, also when a party said nothing. Needs a conversation, not only single questions.
10. The web chat for visitors, a part of version 1.
   - It needs an API in Python around the agent, and a web page that calls it.
   - Open question: the web page in this repository (its own folder) or in a separate one, because this is a Python project.
11. Put it online. We choose the cloud when we build the web chat; Azure looks best so far, because it has Luna with processing in the EU. Votes and vectors are files we only read, so we don't need a paid database.
12. Check claims against official sources (ministries, Czech Statistical Office): show what the person said next to what the official source says, with links to both and no verdict.

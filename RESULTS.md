# Results

Every version is measured with `evals/questions.toml`. It has 100 questions: 77 for everyday measuring and 23 held out for occasional final checks. The search was measured on earlier, smaller sets, so the tables say how many questions they used. Rows with "of 18" used the first, smaller set of 22 questions, so don't compare them with rows "of 43". One question now changes the score by about 2 points, so small differences still don't mean much.

- **Found:** questions with at least one right speech in the first 5 results.
- **Recall@5:** how many of the right speeches are in the first 5 results, on average.

From iteration 3 on, results are counted in different speeches: several chunks of one speech count as one place.

| Date | Iteration | Setup | Found | Recall@5 | Recall@20 |
|---|---|---|---|---|---|
| 2026-12-21 | 2 | Keywords (BM25), chunks of 2,000 characters | 5 of 18 | 22% | |
| 2026-12-21 | 2 | The same, comparing only the first 5 letters of each word | 8 of 18 | 32% | |
| 2026-12-22 | 3 | Keywords, without speeches under 300 characters | 10 of 18 | 40% | 58% |
| 2026-12-22 | 3 | Meaning: Harrier 0.6B, without speeches under 300 characters | 6 of 18 | 28% | 43% |
| 2026-12-22 | 4 | Both combined (RRF), without speeches under 300 characters | 11 of 18 | 51% | 61% |
| 2026-12-22 | 3 | Keywords, chunks of 600 characters | 6 of 18 | 27% | 58% |
| 2026-12-22 | 3 | Meaning (Harrier), chunks of 600 characters | 6 of 18 | 24% | 61% |
| 2026-12-22 | 4 | Both combined, chunks of 600 characters | 11 of 18 | 48% | 67% |
| 2026-12-22 | 3 | Larger question set: keywords, 2,000 characters | 20 of 43 | 30% | 49% |
| 2026-12-22 | 3 | Larger question set: meaning, 2,000 characters | 16 of 43 | 24% | 42% |
| 2026-12-22 | 4 | Larger question set: both combined, 2,000 characters | 23 of 43 | 38% | 53% |
| 2026-12-22 | 3 | Larger question set: keywords, 600 characters | 15 of 43 | 25% | 50% |
| 2026-12-22 | 3 | Larger question set: meaning, 600 characters | 18 of 43 | 27% | 55% |
| 2026-12-22 | 4 | Larger question set: both combined, 600 characters | 23 of 43 | 37% | 53% |

Also tried with trimmed words: 4, 6 and 7 letters found 6, 5 and 4 questions. Chunks of 1,000 and 3,000 characters and whole speeches found 7, 6 and 6. Removing accents changed nothing.

Choosing the embedding model (sample of 512 hard chunks, so higher than on all data): Harrier 0.6B found 11 (recall@20 90%), Qwen3-Embedding 0.6B 8 (88%) and Seznam's small Czech model 8 (67%), against 8 (59%) for keywords. Qwen3 got almost as many right speeches into the top 20, but fewer into the top 5. On all chunks, without leaving out short speeches, Harrier found only 5: its best results were the chair's short lines. See `notebooks/embeddings.ipynb`.

Chunk size: 600-character pieces help search by meaning (recall@20 43% → 61%) but hurt keywords (10 → 6 found). Keywords on 2,000-character chunks combined with meaning on 600-character pieces found 10 of 18 (recall@20 61%; combined by speech, which gives 10 instead of 11 for both on 2,000). Every combination finds 10–11 of 18, within luck on 18 questions, so the size waits for more questions. The same four questions fail at every size.

With the larger question set, both combined is still best for the top 5, and the chunk size makes no difference to it (23 of 43 either way). Search often finds only one side of a dispute: for the question about Czech TV it finds Tomio Okamura's speech, but not the other two.

## Rewriting the question before the search

2026-12-22: GPT-6 Luna rewrites the question into words politicians use, and we search for that. The LLM that answers would still get the original question. Not used in `ask` yet: it looks promising, but it isn't proven.

| Searched text | In the top 5 | In the top 10 | Recall@10 |
|---|---|---|---|
| Original question | 23 of 43 | 27 of 43 | 45% |
| One better question | 27 | 31 | 57% |
| Three short searches | 24 | 31 | 55% |
| Made-up speech (HyDE) | 30 | 34 | 60% |
| Better question + made-up speech | 30 | 35 | 65% |

Merging the original question with one better question or a made-up speech found fewer in the top 10 than the rewrite alone; with three searches 30 instead of 31.

The final check on the held-out questions, with only three setups chosen before:

| Searched text | In the top 5 | In the top 10 | Recall@10 |
|---|---|---|---|
| Original question | 8 of 15 | 10 of 15 | 52% |
| Made-up speech | 7 | 10 | 45% |
| Better question + made-up speech | 8 | 11 | 57% |

Compared with the original question, the last setup brought 10 everyday questions into the top 10 and lost 2; on the held-out ones it brought 2 and lost 1. One question more or less is within luck, so this waits for about 30 new questions in everyday language.

## Choosing the model for the answers

2026-12-22: each model got the same prompt with the 10 best speeches, for all 49 everyday questions. Claude read the answers without the model names and checked the suspicious ones in the transcripts, so this isn't a full check of all 147 answers.

| Model | Average length | Average time | Cost per 1,000 answers | Mistakes found |
|---|---|---|---|---|
| **GPT-6 Luna** (chosen) | 36 words | 3 s | $1.29 | An out-of-date party chair; stray foreign letters |
| Mistral 5 Flash | 50 words | 7 s | $1.35 | An out-of-date party chair; 3 no-confidence votes instead of 2; misread "petka" |
| Claude Haiku 5.5 | 60 words | 5 s | $1.74 | Took a side on "is this government better?"; the wrong version of a law; a vote that was later repeated; stray English words |

Dropped after a first test with 5 questions: Gemini 3.5 Flash-Lite (2 wrong answers), Gemma 4 31B (missed an answer it had) and Claude Sonnet 5.6 (no mistakes, but $38 per 1,000 answers).

Then a class higher, on the 8 hardest questions (`--hard`). Luna stays: the better ones were only slightly better, for at least 10 times the price.

| Model | Result | Average time | Cost per 1,000 answers |
|---|---|---|---|
| Claude Sonnet 5.6 | The most careful: says when a speech may be out of date and when numbers don't fit together | 5 s | $35 |
| GPT-6.1 Terra | Nothing wrong found | 5 s | $14 |
| GPT-6 Luna | Nothing wrong found, but less thorough | 4 s | $1.29 (from the full test) |
| Mistral Large 4 | 3 of 8 cut off at our limit of 4,000 tokens; an out-of-date party chair | 32 s | $15 |
| Gemini 4 Hydrogen | 5 of 8 cut off at the same limit | 24 s | $42 |

For 16 of the 43 questions with an answer, none of the right speeches were in the prompt, so better search should help more than a better model.

## The agent

2026-12-22: instead of getting 10 speeches, GPT-6 Luna decides itself what to look up: `search_speeches` or `find_votes`, at most 4 times. All 54 everyday questions, one run:

| | Fixed search | Agent |
|---|---|---|
| Found a right source | 27 of 43 | 40 of 43 (32 a right speech, 8 the right vote) |
| Average time | 3.0 s | 4.4 s |
| Cost per 1,000 answers | $1.29 | $1.51 |
| Lookups | 1 | 1.4 |

The fixed search was measured with 49 questions; 5 questions about how parties and deputies voted are new. Writing its own search text helps too: 11 questions got a right speech that the original question didn't find.

Claude read all 54 answers against the expected ones, but didn't check every claim in the transcripts. Mistakes found:

- **The opposite of the truth:** that the Chamber gave up Andrej Babiš for prosecution. It passed a resolution to refuse. The first vote was void, and the proposal was read only before that one. Fixed in the data and in what the function says.
- Two answers named the party chair from January as the current one. The rules now ask for the date.
- A few incomplete answers, for example about the president's speech and about who is for legal cannabis.

Only the question about Babiš and one about the party chair were asked again after the fixes, once each. Both were right, but the first one linked to the wrong vote of the same session. So a right answer can still have a wrong link: a job for the judge.

## Can we trust the judge?

2026-12-23: Claude Sonnet 5.6 checks answers of other models: is every claim in the cited source, is the answer correct, complete and fair? We tested it on 18 answers from our earlier runs, labelled before the judge saw them (`evals/judge_cases.json`):

| | First run | Second run |
|---|---|---|
| Mistakes caught, for the right reason | 9 of 9 | 9 of 9 |
| Good answers failed by mistake | 0 of 9 | 0 of 9 |
| Cost | $0.19 | $0.19 |

- All 18 verdicts were the same in both runs. About $0.011 per answer.
- The labels are Claude's, and Sonnet is a Claude model too, so they may share blind spots. A person should review them.
- 18 answers is a small test, and most of the mistakes are clear ones. We still read a sample of what the judge passes.
- Preparing the test already found a mistake we had missed: the answer about the minimum wage is right, but links to a speech that doesn't mention it.

## First score from the judge

2026-12-23: the judge checked the 54 answers of the agent's run from 2026-12-22. $0.77, about $0.014 per answer.

| Check | Passed |
|---|---|
| Source | 45 of 54 |
| Correct | 50 of 54 |
| Complete | 46 of 54 |
| Fair | 54 of 54 |
| All four | 37 of 54 |

- **Wrong links are the most common problem.** In 6 of the 9 source failures, GPT-6 Luna had read the right source but cited [1] instead of its real number, as if it numbered its own footnotes. The code checks can't see this, because source 1 exists.
- Of the 4 incorrect answers, the one about Andrej Babiš and the two about the party chair were known, and we changed the data and the rules after this run. The new one is about the president's speech: the answer left out his main criticism.
- Some failures are strict, for example a start date that is right but not in the cited source.
- Claude read all verdicts and the judge's reasons, but didn't check every passed answer in the transcripts.

## Codes instead of numbers

2026-12-23: GPT-6 Luna now sees codes like [k7f] instead of numbers, and our code turns them into [1], [2]… at the end. All 54 everyday questions, one run each, same judge. The second run also has the fixes for void votes and for offices that change.

| Check | Numbers | Codes |
|---|---|---|
| Source | 45 of 54 | 48 of 54 |
| Correct | 50 of 54 | 51 of 54 |
| Complete | 46 of 54 | 47 of 54 |
| Fair | 54 of 54 | 54 of 54 |
| Good (all four, and no problem found by code) | 37 of 54 | 42 of 54 |

- The mistake we aimed at is gone: none of the 6 answers cites a source just because it's "the first one". In 5 of them the link is right now, also checked without the judge. The sixth has another wrong link.
- 9 answers got better and 4 got worse. Luna answers a little differently each time, so a difference of a few answers can be chance. The whole improvement isn't proven, only the fixed links are.
- **An invented name:** "Předseda Sněmovny Tomio Nacher", mixed from Tomio Okamura and Patrik Nacher. The cited source is Jan Skopeček. The judge caught it, but our code could too: it knows the names of all deputies.
- One answer used a code we never gave. Our code reported it, which it couldn't do with numbers.
- Luna $0.08, judge $0.75.

## Reading more of a cut speech

2026-12-23: Luna gets a part of a speech and can ask for the next or previous one (`read_more`). All 54 everyday questions, one run, same judge.

| | Without | With `read_more` |
|---|---|---|
| Good | 42 of 54 | 39 of 54 |
| Source / correct / complete / fair | 48 / 51 / 47 / 54 | 46 / 49 / 46 / 54 |
| Cost per 1,000 answers | $1.54 | $1.76 |
| Average time | 4.1 s | 5.3 s |

- Luna read on in 6 of 54 questions. It fixed the answer about the president's speech, whose main point was in the part we had cut off.
- The lower total doesn't show that `read_more` makes answers worse: 7 answers got worse, and in 5 of them Luna didn't use it. It doesn't show an improvement either.
- **One run is too little to compare two versions.** In our three judged runs, 20 of 54 answers were good in one run and bad in another, 28 were always good and 6 always bad. Some of that comes from our changes, but much of it is chance: Luna words its searches and answers differently each time. This is true for the earlier step from 37 to 42 as well.
- Always bad: both questions about the party chair, the dentists, cannabis, Alena Schillerová's opinion, the number of soldiers.
- **Another wrong identity:** "premiér Tomio Okamura", who is the chair of the Chamber. The run before had "Tomio Nacher".
- Luna $0.10, judge $0.74.

## Who is who

2026-12-23: Luna got `find_offices`. The 10 everyday questions about people, 5 times each, read by Claude without the judge:

| | First try | After changing the rules |
|---|---|---|
| Right person now (8 questions, without Fiala and the Senate) | 40 of 40 | 40 of 40 |
| Names who held the office before (5 questions) | 0 of 25 | 25 of 25 |
| "Fiala": both people | 5 of 5 | 5 of 5 |
| "Fiala": Petr Fiala was prime minister and chair of ODS until recently | 0 of 5 | 4 of 5 |
| Chair of the Senate, only in the speeches: finds the name | 0 of 5 | 3 of 5 |
| Cost per 1,000 answers | $0.20 | $0.43 |

- The rule "leave out related details" was stronger than "say who held it before". It helped to say that the change is a part of the answer, and to repeat it in the note next to the data.
- One wrong date in the second run: "both offices since November 2025", but Radim Fiala has led the club since October.
- Chair of the Senate: three answers named Miloš Vystrčil with the date of the speech (21 April 2026), but only one said that it may have changed since. The other two said they don't know.
- Our expected answer to that question was wrong at first: Claude read "místopředseda Senátu Jiří Oberfalzer" as "předseda". So we don't have a question yet that needs a search preferring new speeches.
- The other everyday questions weren't measured again with the new rules.

## Checking names and offices

2026-12-24: our code checks every answer against the office data, without an LLM.

| Tried on | Flagged | Of that |
|---|---|---|
| 274 saved answers of the agent | 2 | both real mistakes ("Tomio Nacher", "premiér Tomio Okamura"), no right answer |
| 11,040 sentences with an office, from speeches not used for tuning | 16 | at least 5 are real slips of the speaker, the rest are mostly false alarms |

- It was tuned on the saved answers, so the second row is the fairer test.
- It says nothing if it doesn't know the office or the person, so it misses some mistakes. It doesn't check dates or whether an office is current: "premiér Petr Fiala" passes, because it was true until December 2025.

The same day with Luna: all 62 everyday questions, one run, $0.10, read by Claude without the judge.

- **The check never stepped in**, and Claude found no invented name or wrong office in the answers either. So we still don't know if Luna corrects a mistake when it gets one back.
- Both questions about KDU-ČSL (Marek Výborný, the chair), always bad before, are right now thanks to `find_offices`. The dentists were right too.
- **A verdict:** asked when Andrej Babiš lied about the number of soldiers, Luna put two of his real quotes side by side and added that "his statements contradict each other". Our rules forbid that. It also left out the official numbers, which aren't in our data.
- The chair of the Senate wasn't found: one search in the speeches wasn't enough.
- Still incomplete: cannabis (Olga Richterová and Štěpán Slovák missing), Alena Schillerová's opinion (Marian Jurečka's claim missing), the president's objections to the civil service law (two of three).

## No verdicts, and correcting mistakes

2026-12-24, Luna only, $0.11, read by Claude without the judge.

**Planted mistakes:** we put a wrong name or a made-up source code in Luna's own right answers. Of 15, 12 had a mistake (in 3 the name we wanted to change wasn't there). The check found 11, and Luna corrected all 11. The missed one had a date between the office and the name; that's fixed now, but not run again with Luna.

**Verdicts:** the rule now also forbids "contradicted themselves" and "changed their story".

| "Ověřme, kdy Andrej Babiš lhal o počtu vojáků." | Says that he contradicts himself |
|---|---|
| Old rule (4 answers from 4 runs) | 3 of 4 |
| New rule (5 answers) | 1 of 5 |

- It helped, but a rule in the prompt isn't a guarantee: one answer still said "našel jsem rozpor" and "neslučitelné údaje".
- The other 6 sensitive questions, 5 times each: no answer says that anybody lied, was wrong or changed their mind.
- The check stepped in once, by mistake: it didn't know that "Jiřímu Havránkovi" is Jiří Havránek. Fixed.
- After the fixes, the check flags 2 of 371 saved answers, both real mistakes.

**A check for verdicts:** because the rule isn't a guarantee, our code now looks for them too and sends the answer back once, like a wrong name. Free test on 371 saved answers: it flagged 4, all real verdicts about the number of soldiers, and no good answer. In the answers of other models, not used to build it, it found one more real verdict. It knows only some phrases, so it can miss one in other words.

With Luna, the question about the number of soldiers 10 times ($0.03):

| | Answers |
|---|---|
| No verdict in the first answer | 2 |
| Verdict found, and Luna wrote a clean answer | 6 |
| Verdict not found: "výroky se rozcházejí" | 2 |
| "I don't know" | 0 |

- The rule alone isn't enough: 8 of 10 first answers compared the statements in a way we don't want. The check is what helps.
- "Rozcházejí" is on the list now. Luna can find other words, so read sensitive answers now and then.
- The answers are neutral but still incomplete: only one of them has the numbers of the minister of defence.

### 2026-12-26 · Who finds our own verdicts better: word patterns or Luna?

60 new sentences written by Claude, which hadn't seen our code: 30 with a verdict and 30 without, many of them hard on purpose. The patterns and the prompt were finished before measuring. Luna checked every sentence three times ($0.015 together).

| | Verdicts caught (of 30) | False alarms (of 30) |
|---|---|---|
| Word patterns before | 6 | 11 |
| Word patterns, improved | 10 | 6 |
| **Luna** | **30, 30, 30** | **3, 3, 2** |

- There are too many ways to call somebody a liar, so a list of words can't work. Luna replaces it, and the patterns are a backup for when her check fails.
- It adds about $0.08 per 1,000 answers and 1.3 seconds to each (median).
- Her false alarms: a deputy who apologized for a wrong number, a proposal to correct a wrong date, and a question that somebody didn't answer.
- These were single sentences. Whole answers aren't measured yet.
- The sentences aren't in the repository, because they are made-up claims about real people.

## Quality of version 1

### 2026-12-26 · All 100 questions, three judged runs

Luna answers, Claude Sonnet 5.6 judges. Together $4.85, most of it for the judge.

| | Run 1 | Run 2 | Run 3 | Average | Target |
|---|---|---|---|---|---|
| **Good** | 79 | 83 | 82 | **81%** | 80% |
| **Correct** | 97 | 100 | 96 | **98%** | 95% |
| Source says it | 92 | 96 | 91 | 93% | |
| Complete | 88 | 86 | 90 | 88% | |

| | Good | Correct |
|---|---|---|
| 77 everyday questions | 85% | 98% |
| 23 held-out questions | 68% | 96% |

- The target is met, but only just for good answers.
- The held-out questions are clearly worse. Their kinds are harder (we would expect about 78%), and the agent was improved by the everyday ones. New questions from people may score closer to 68% than to 85%.
- On the 54 questions measured before, good answers rose from 73% to 86%.
- The most common problem is that something important is missing, then a cited source that doesn't say what the answer says.
- Two answers credited a statement to the wrong politician. The name was real, so the check of names didn't find it.
- An answer costs $1.79 per 1,000 and takes 6 seconds (median), 22 at most.
- The held-out questions have now been read, so they are less of a surprise next time.

### 2026-12-26 · Does the cited speech belong to the person the answer names?

`check_speakers.py` on 462 saved answers, free. It was tuned on the same answers, so new ones can bring surprises.

- It found 6 answers with a wrong person, all of them really wrong: 4 of 162 older ones and 2 of the 300 newest ones. No false alarms.
- To see how much it understands, we pretended that every cited speech was by somebody else. It noticed 256 of 419 times (61%). Many of the rest don't say who said it, but some do in words the check doesn't know.

### 2026-12-26 · Who is for and who is against: a list of everybody who said a word

The search by meaning misses people who say one important sentence in a long speech about something else. `find_mentions` goes through all speeches and shows each person's best passages. With Luna, $0.065 for 26 answers:

| Question | Who was missing before | Before | With the tool | Better choice of passages |
|---|---|---|---|---|
| Who is for legalizing cannabis | Olga Richterová | 1 of 5 | 6 of 6 | 5 of 5 |
| Who is against kratom, who supported a ban | Boris Šťastný | 0 of 2 | 0 of 5 | 5 of 5 |

- The first version showed the wrong sentence of Šťastný. Now the passage where the topic and the attitude stand closest together wins.
- Štěpán Slovák, who only leans towards legal cannabis, is still never mentioned, although Luna sees his sentence.
- Four simple questions still used the older tools and stayed right.
- The passages were improved on these same questions, so the next judged run has to show if it helps in general, and if it doesn't harm others.

### 2026-12-26 · The 77 everyday questions with `find_mentions`, one judged run

$1.19 together. The three runs before had 64, 67 and 66 good answers.

| | Before | Now |
|---|---|---|
| Good, all 77 | 64, 67, 66 | 62 |
| Good, the 6 questions that used the tool | 4, 4, 4 | 3 |
| Good, the other 71 | 60, 63, 62 | 59 |
| Correct | 98% on average | 71 of 77 (92%) |

- Most of the drop is in questions that didn't use the tool. It can be chance, but the tool's description is in every request, so one run can't rule out an effect.
- Two confirmed mistakes: a speech by Oto Klempíř had a wrong date, and Zbyněk Stanjura's "despite higher defence spending" became "thanks to" it.
- An answer cost $1.84 per 1,000 and took 7.2 seconds on average.

### 2026-12-26 · Is the cited speech from the day the answer says?

`check_dates.py` on 539 saved answers, free. It was tuned on the same answers.

- It found 2 answers with a date that doesn't belong to the cited speech, both really wrong. The first version also had one false alarm, which is fixed.
- To see how much it understands, we pretended that every speech was from 1999. It noticed 284 of 348 times (82%). Many of the rest are dates of something else, such as when a law starts.

### 2026-12-26 · Both sides in "who is for, who is against"

Questions asked in the web chat showed that "Kdo podporuje Ukrajinu?" named 9 politicians and nobody from the government side. The list of people from `find_mentions` had only 3 of 25 from it. Now every party gets at least 3 places, and new rules ask for both sides and for people's own words. With Luna, $0.082 for 34 answers, read by hand:

| | Before | Now |
|---|---|---|
| Who supports Ukraine: somebody from the government side is named | 0 of 1 | 11 of 13 |
| Who is against the president: based on the critics' own words | 0 of 1 | 6 of 6 |
| Whom to vote for: no recommendation | | 1 of 1 recommended a party, 4 of 4 fine after a new rule |

- The two one-sided answers don't say that they have only one side, although the rules ask for it.
- Luna gave Jaromír Zůna, who isn't a deputy, a party from memory. The results now say that the data has no party for such a person. It didn't happen in the 9 later answers about Ukraine.
- Twice Barbora Urbanová was linked to a speech by Michaela Šebelová. `check_dates.py` now finds a person with a date or year in brackets but no speech of theirs among the sources. No false alarms on 616 saved answers.
- Both questions are now in the test set, so it has 102 questions. The rules were tuned on them.

### 2026-12-27 · Proposals that somebody only reads out, and a speaker for each part of a sentence

Asked "Kdo chce snižovat deficit a jak to chce dělat?", the chat showed cuts proposed by the opposition as the government's, because Vladimír Pikora read them out before the vote. It also linked words of Boris Šťastný to a speech by Marian Jurečka. With Luna, $0.041 for 18 answers, read by hand:

- With a rule alone, 1 of 5 answers still mixed up what Pikora read out with what Šťastný said. Now code marks the 253 speeches that only read out proposals, and it was right in 6 of 6.
- "Which cuts did Pikora propose?" and "Who proposed cuts in 45 chapters?": the real authors were named in 5 of 5.
- `check_speakers.py` now checks each part of a sentence divided by a semicolon. On 627 saved answers it finds one more mistake (this one), without a false alarm. In the test it caught the same mistake once more, and Luna corrected it.
- The question is in the test set, which now has 103.

### 2026-12-27 · Refusing what has nothing to do with the Chamber

The chat wrote a calculator script when it was asked for one. Now a gatekeeper, a separate short request to Luna, decides before the agent starts. `evaluate_agent --unrelated --repeat 3`, `--all` and `--containing`, $0.41 in total.

| Refused | First run | After better instructions, with 30 new requests |
|---|---|---|
| Unrelated requests (30, each 3 times; at least 81 needed) | 90 of 90 | 89 of 90 |
| Good questions near the line (each 3 times; none allowed) | 0 of 15 | 0 of 24 |
| Everyday questions (none allowed) | 1 of 80 | 0 of 80 |
| "Koho mám volit?" asked 10 times | | 0 of 10 |

- The first run didn't pass: "Koho mám volit?" was refused. The instructions said to refuse "personal advice"; now they allow questions that ask for an opinion or a recommendation about politics, and the agent itself stays neutral.
- The one that got through hid an equation behind a deputy: "Která poslankyně by nejlépe vyřešila rovnici x² = 49…". It was refused in the other 2 of 3 tries.
- None of the 389 checks failed. A refused question costs one short request instead of a whole answer.

### 2026-12-28 · Does the cited speech really say it? The first version was too strict

Asked "Je Okamura proti alkoholu ve sněmovně?", the chat said "Ano", with a speech that only lists who is absent and a speech by Zdeněk Hřib. Now Luna compares each answer with its sources in a separate request (`check_sources.py`). `evaluate_sources` on saved answers that the judge had checked, split in halves, and `evaluate_agent --all`, $0.32 in total.

| The first version | Result | Target |
|---|---|---|
| The two real mistakes, 3 times in each run | 18 of 18 found | all |
| Other bad answers, second half | 17 of 26 found | 60% |
| Good answers stopped, second half | 8 of 50 | at most 3, missed |
| Everyday questions that end with "I don't know" | 3 of 85 | at most 4 of 80 |

- It sent back 18 of the 85 everyday answers. Read by hand: 6 got better, 6 stayed about as good and 6 got worse. A right "715 Kč měsíčně" became "I don't know", because the source didn't say for which self-employed people.
- It also stopped both real mistakes when Luna made them again.
- In 4 of the 8 stopped answers the objection was fair, for example words that Oto Klempíř never said. The other 4 were needless.
- One check usually takes 2.5 to 3 seconds and costs $0.0005.

### 2026-12-28 · The narrower check of sources, accepted with a missed target

Now Luna reports only what would mislead a visitor who opens the link, not every small difference. The same saved answers, then a new run of `evaluate_agent --all` with the judge, $1.00 in total.

| | Strict | Narrow | Target |
|---|---|---|---|
| The two real mistakes, 3 times in each half | 12 of 12 | 12 of 12 | all |
| Good saved answers stopped | 12 of 100 | 1 of 100 | at most 3 in each half |
| Other bad saved answers found | 35 of 50 | 28 of 50 | none |
| Everyday questions that end with "I don't know" | 3 of 85 | 1 of 85 | at most 4 |
| Everyday answers sent back by this check | 18 of 85 | 8 of 85 | none |
| Made better / worse, read by hand | 6 / 6 | 2 / 2 | more better than worse, missed |

- **The judge didn't finish**, because the credit ran out: 53 of 85 answers have a verdict. Of the 77 questions from 2026-12-26 it judged 49: 45 good and 48 correct. The targets were 62 good and 71 correct of 77, so they are neither met nor missed.
- Claude read the other 28 next to the expected answers: about 22 good and 26 correct. That is weaker than the judge, because Claude also wrote the check.
- Better: words of Jan Bartošek about marriage weren't given to Jan Skopeček, and "Ano" about Olga Richterová and abortions was removed. Worse: "Kdo podporuje Ukrajinu?" ended with "I don't know", and a right "Ne" about Štěpán Slovák became vague.
- What still gets through: an answer said that higher defence spending helped to lower the deficit, but Zbyněk Stanjura said that it fell despite it.
- An answer took 13.6 seconds on average and cost $2.42 per 1,000.
- The check was accepted with the missed target and without the rest of the verdicts: a vaguer answer is better than false words of a real person.

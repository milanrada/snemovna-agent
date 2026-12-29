# Data

Transcripts (*stenoprotokoly*) of the term that started in 2025, published by [psp.cz](https://www.psp.cz/eknih/2025ps/stenprot/). We save the web pages unchanged into `data/raw/<session>/`. The site also offers ZIP files, but only for sessions 1 to 23.

## Files in a session

| File | Contents |
|---|---|
| `s001001.htm` | Transcript, page 1 of session 1 (`s` + session + page) |
| `1-1.html` | Overview of one day of session 1: date, agenda items, links to speeches |
| `index.htm` | Overview of the whole session |

All pages are HTML in windows-1250 encoding.

## What a transcript looks like

A speech starts with the speaker's name, which links to their profile. The paragraphs after it belong to the same speech until the next name.

```html
<p><b><a href="/sqw/detail.sqw?id=6184" id="r1">Poslanec Richard Brabec</a></b>: Vážená paní předsedající, …</p>
<p>Tímto podle čl. 24 Ústavy …</p>
```

Add the `id` to the page's address to link to an exact speech: `s001001.htm#r1`.

## Useful markers

Each page has its date in the header (`class="date"`), with a link to the day's overview.

Most pages start with the time and, if a speech continues from the previous page, who is speaking:

```
(21.30 hodin)
(pokračuje Petr Fiala)
```

Text before the first name continues the previous speech only if the page has this marker. Otherwise it's a note by the stenographers, such as *(Jednání zahájeno v 9.00 hodin.)*, and we skip it.

Agenda items are centered paragraphs (`<p align=center>`), usually in the middle of what the chair says. The topic of a speech is the last agenda item opened before it. A new day starts without a topic, unless a debate runs past midnight.

Each page ends with `***`.

## Watch out for

- Some pages, mostly recent ones, are drafts, marked *Neprošlo jazykovou korekturou, neautorizováno!* (not proofread, not authorized). One session can mix draft and final pages.
- During a session, some pages are published before their text. They have no date and no draft mark. The downloader gets them again on the next run.
- Speeches often continue on the next page. About a fifth of the pages have no speaker name at all.
- Some ministers link to `vlada.gov.cz` instead of their psp.cz profile.
- The overview files have a few mistakes, such as links to the wrong speaker. When they differ, the transcript page is right.
- The same person can appear with different titles, such as *Poslanec* and *Ministr*.

## Validation

Each speech is a `Speech` object (`snemovna/speech.py`). It can't be created unless:

- the speaker and the text are not empty
- the link leads to psp.cz
- the date is not in the future

Planned: check that every speech listed in the overview files was found.

## Votes

How every deputy voted, from the [open data of psp.cz](https://www.psp.cz/sqw/hp.sqw?k=1302). `uv run -m snemovna.votes` downloads two archives into `data/open/` and builds `data/votes.db`, a SQLite database with four tables:

| Table | One row is |
|---|---|
| `votes` | One vote: when, about which agenda item, the result, and the transcript page |
| `deputies` | One deputy, with a link to their profile |
| `ballots` | How one deputy voted in one vote, and their club (party) at that time |
| `offices` | One office of one person, from when to when (below) |

The build fails if the official totals don't match the votes of the single deputies.

Watch out for:

- **Many votes share one title.** On 2 December 2026 almost 150 votes had the title of the 2027 budget, nearly all of them on proposed changes. So `snemovna/vote_topics.py` adds what the transcript says (below).
- **The data doesn't mark repeated votes.** `cancelled` means the Chamber declared the vote void. If a vote was challenged and repeated, both results look valid: the fuel price law has 91 to 68 and, five minutes later, the valid 90 to 67. We mark them in `repeated_by`, but only for votes on whole laws.
- "Abstained" and "didn't press any button" are one value in this term, so we can't tell them apart.
- "Not logged in" isn't the same as absent without a reason. Excused deputies are marked separately.
- About 1 % of the votes have no transcript page. We look for them by their totals, because the chair sometimes misreads the number of the vote.

### What a vote was about

Before the final vote on a law the chair reads a resolution with the full name of the law and the number of the bill. The wording shows the stage:

| Wording | Stage |
|---|---|
| *vyslovuje souhlas s návrhem zákona* | First vote on the whole law |
| *…ve znění schváleném Senátem* | Version changed by the Senate |
| *schvaluje návrh zákona* | Original version, again after the Senate |
| *setrvává na zákonu* | Again after the president's veto |

All other votes (proposed changes, agenda, elections) only have `said_before`, the end of what was said before the vote.

### Who is who

`offices` has the president, the government, and the leaders, members, committees and clubs of the Chamber. It has everyone who held such an office in this term, with their older offices too. `snemovna/offices.py` builds and searches it.

- **Chairs of parties** aren't in the data of psp.cz. They are in `snemovna/party_chairs.toml`, by hand, each with a link. **Update it when a party elects a new chair.**
- **Senators are left out.** The data lists 95 current senators, but the Senate has 81 seats: many former ones have no end date. The build fails if the same happens with deputies (more than 200).
- The chair of a party and the chair of its club of deputies are two offices, often held by two people.
- Offices are in the masculine form, also for women (*Ministr financí*).
- A profile on psp.cz shows only current offices. The page of one term (`&o=10` for this one) also shows those that ended, so we link to that. Current and former chairs of the Chamber have a page of their own, which doesn't list the dates.

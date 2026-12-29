# How to help

Thank you! You can write in Czech or in English.

## Report a wrong answer

This helps the most, and you don't need to program. Open an issue with:

1. the question, exactly as you asked it
2. the answer you got
3. what is wrong with it, and a link to the page on [psp.cz](https://www.psp.cz) that shows it

Don't include personal data. Found a security problem? Please don't write it in a public issue: use *Security → Report a vulnerability* on GitHub.

## Change the code

1. Set the project up as the [README](README.md#getting-started) says. The tests need neither the data nor an OpenRouter key.
2. Make a branch with one small change. For something bigger, open an issue first, so nobody works in vain.
3. Add a test that fails without your change, and run all of them: `uv run -m unittest`.
4. Open a pull request, and say in a few sentences what changes for the person who asks.

If you change the instructions for the LLM, the search or a check, measure it before and after, and add the numbers to [RESULTS.md](RESULTS.md), also when they got worse. Measuring costs money, so say so if you couldn't do it. Don't tune anything on the questions marked `held_out`.

## Rules that every change has to keep

The answers are about real people, so these matter more than any new feature:

- Answer only from the official data. If it isn't there, say so: "I don't know" is better than a wrong answer.
- Every claim has a source: who said it, when, and a link.
- Strictly neutral: no opinions on politicians, parties or laws, and no advice on whom to vote for.
- Never say that somebody lied, was wrong or changed their story. Put the statements side by side, and let the reader decide.
- The same rules for every party.

The code has the same license as the project, [AGPL-3.0](LICENSE).

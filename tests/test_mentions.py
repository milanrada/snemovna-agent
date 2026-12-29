"""Run with: uv run -m unittest"""

import re
import unittest

from snemovna.mentions import MOST_CHARACTERS, MOST_FOR_SPEAKER, MOST_SPEAKERS, MentionSearch, to_patterns
from tests.test_prompt import make_chunks

# Speeches shorter than 300 characters are left out.
FILL = "\n" + "Nic zajímavého tu není. " * 15


def speech(order: int, name: str, text: str) -> list:
    return make_chunks(order, name, [text + FILL])


class MentionsTest(unittest.TestCase):
    def test_one_sentence_in_a_long_speech(self) -> None:
        search = MentionSearch(
            [
                *speech(1, "Jan Novák", "Konopí roste na poli."),
                *speech(2, "Eva Malá", "Mluvme o daních. Chceme obchod s konopím legalizovat. Děkuji."),
                *speech(3, "Petr Les", "O ničem."),
            ]
        )
        found, note = search.find("konopí", "legalizace")
        self.assertEqual([mention.chunk.speech.speaker.name for mention in found], ["Eva Malá", "Jan Novák"])
        self.assertEqual(found[0].text, "Mluvme o daních. Chceme obchod s konopím legalizovat. Děkuji.")
        self.assertIn("2 people", note)

    def test_prefers_words_close_together(self) -> None:
        text = "Kratom je na trhu a my dlouho mluvíme o tom, co všechno by stát mohl zakázat. " + "Nic. " * 5 + "Já bych kratom zakázal."
        [mention] = MentionSearch(speech(1, "Jan Novák", text)).find("kratom", "zákaz")[0]
        self.assertIn("Já bych kratom zakázal.", mention.text)

    def test_limits(self) -> None:
        chunks = [chunk for n in range(1, MOST_SPEAKERS + 4) for chunk in speech(n, f"Osoba {n}", "Kratom.")]
        chunks += [chunk for n in range(50, 55) for chunk in speech(n, "Osoba 1", "Kratom.")]
        found, note = MentionSearch(chunks).find("kratom")
        names = [mention.chunk.speech.speaker.name for mention in found]
        self.assertEqual(len(set(names)), MOST_SPEAKERS)
        self.assertEqual(names.count("Osoba 1"), MOST_FOR_SPEAKER)
        self.assertIn("3 more people", note)
        [long] = MentionSearch(speech(1, "Jan Novák", "slovo " * 300 + "kratom " + "slovo " * 300)).find("kratom")[0]
        self.assertIn("kratom", long.text)
        self.assertLessEqual(len(long.text), MOST_CHARACTERS + 2)

    def test_each_party_has_a_place(self) -> None:
        parties = {f"Osoba {n}": "ANO" for n in range(1, MOST_SPEAKERS + 1)} | {"Jan Novák": "ODS", "Eva Malá": "ODS"}
        chunks = [chunk for n in range(1, MOST_SPEAKERS + 1) for chunk in speech(n, f"Osoba {n}", "Zakázat kratom.")]
        chunks += speech(50, "Jan Novák", "Kratom.") + speech(51, "Eva Malá", "Kratom.") + speech(52, "Bez Strany", "Kratom.")
        found, note = MentionSearch(chunks, parties).find("kratom", "zákaz")
        names = [mention.chunk.speech.speaker.name for mention in found]
        self.assertEqual(len(names), MOST_SPEAKERS + 2)
        self.assertEqual(set(names[-2:]), {"Jan Novák", "Eva Malá"})
        self.assertIn("1 more people", note)

    def test_endings_and_accents(self) -> None:
        for word, text in [("daň", "bez daní"), ("legalizace", "legalizovat"), ("marihuana", "Marihuanu"), ("cena", "o cenách")]:
            with self.subTest(word=word):
                self.assertTrue(re.search(to_patterns(word)[0], text, re.IGNORECASE))
        self.assertIsNone(re.search(to_patterns("daň")[0], "udání", re.IGNORECASE))

    def test_nothing_found(self) -> None:
        search = MentionSearch(speech(1, "Jan Novák", "Kratom."))
        self.assertEqual(search.find("konopí")[0], [])
        self.assertEqual(search.find("a")[0], [])


if __name__ == "__main__":
    unittest.main()

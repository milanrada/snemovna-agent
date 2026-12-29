"""Run with: uv run -m unittest"""

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace

from openai import OpenAIError

from snemovna.check_verdicts import find_verdicts, verdicts_by_words


def make_client(reply: str | Exception) -> SimpleNamespace:
    def create(**request) -> SimpleNamespace:
        if isinstance(reply, Exception):
            raise reply
        message = SimpleNamespace(content=reply)
        usage = SimpleNamespace(cost=0.001, prompt_tokens=10, completion_tokens=5)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class CheckVerdictsTest(unittest.TestCase):
    def test_finds_our_own_verdicts(self) -> None:
        for text in [
            "Nemohu ověřit, že Andrej Babiš lhal, ale jeho výroky si odporují: 2. července uvedl 75 000 [1].",
            "Našel jsem **rozpor** ve dvou výrocích.",
            "Z těchto projevů lze doložit rozpor, ne však to, který údaj je správný.",
            "Tyto záznamy dokládají neslučitelné údaje.",
            "Jeho výroky se ale rozcházejí: 2. července řekl 75 000.",
            "V červenci řekl, že jich bylo 75 000, a v listopadu 57 247, což si odporuje.",
            "Andrej Babiš lhal 2. července 2026.",
            "Alena Schillerová změnila názor.",
            "Ministr neměl pravdu.",
            "Babiš tedy neříkal pravdu.",
            "Jeho výroky jsou v rozporu s tím, co říkal v lednu.",
            "Mezi jeho výroky je rozpor.",
            "V lednu tvrdil opak.",
            "Ministr se mýlí, protože zákon platí.",
            "Babiš uvedl nesprávný údaj.",
            "Svůj postoj od té doby změnil.",
        ]:
            with self.subTest(text=text):
                self.assertTrue(verdicts_by_words(text))

    def test_leaves_other_sentences_alone(self) -> None:
        for text in [
            "Nelze doložit, že Alena Schillerová změnila názor.",
            "Projevy neříkají, který údaj je správný, ani že Andrej Babiš lhal.",
            "Samotné záznamy neukazují, zda šlo o úmyslnou lež, takže to nelze potvrdit.",
            "Zdeněk Hřib řekl, že premiér lhal.",
            "Podle Borise Šťastného je to v rozporu s ústavou.",
            "Prezident namítl rozpor s čl. 63 ústavy.",
            "Opozice obvinila ministra ze lži.",
            "Zákon je v rozporu s evropským právem.",
            "Vláda a opozice se v tom rozcházejí.",
            "Rakušan: „Premiér lže a ví to.“",
            "Andrej Babiš odmítl, že by lhal.",
            "Výbor řešil rozpor mezi zákonem a vyhláškou.",
            "Opozice rozporuje vládní čísla.",
            "Premiér lhal, uvedl poslanec Zdeněk Hřib.",
            "Podmínky se obrátily a dálnice povede jinudy.",
            "V záznamech jsou dvě rozdílná tvrzení: 75 000 a 57 247.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(verdicts_by_words(text), [])

    def test_the_llm_decides(self) -> None:
        found, call = find_verdicts(make_client('{"judgements": ["to si odporuje"]}'), "V červnu 10, v září 12, to si odporuje [k7f].")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith('"to si odporuje"'))
        self.assertEqual(call.dollars, 0.001)
        # The words sound like a verdict, but the LLM knows better.
        self.assertEqual(find_verdicts(make_client('{"judgements": []}'), "Ministr lhal.")[0], [])

    def test_words_decide_when_the_llm_fails(self) -> None:
        for reply in ("not json", OpenAIError("down")):
            with self.subTest(reply=reply), redirect_stdout(io.StringIO()):
                self.assertIn("lhal", find_verdicts(make_client(reply), "Ministr lhal.")[0][0])
                self.assertEqual(find_verdicts(make_client(reply), "Ministr mluvil.")[0], [])


if __name__ == "__main__":
    unittest.main()

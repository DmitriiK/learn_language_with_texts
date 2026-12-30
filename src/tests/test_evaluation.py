from src.practice.evaluate import evaluate, validate

SENTENCE = {"text": "O âşıktı.", "translation": "he was in love",
            "words": [{"id": 0, "text": "O", "root": "O"}, {"id": 1, "text": "âşıktı", "root": "âşık"}]}


def match(user, reference, status="correct", note=""):
    return {"user_word_ids": user, "reference_word_ids": reference, "status": status, "note": note}


class FakeLLM:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def ask(self, system, user, schema):
        self.prompts.append(user)
        return {"matches": self.answers.pop(0)}


def test_validate_drops_empty_unknown_and_repeated_ids():
    good = match([0], [0])
    kept, errors = validate([good, match([0], [1]), match([1], [5]), match([], [1])], 2, 2)

    assert kept == [good]
    assert len(errors) == 3


def test_counts_expressions_and_missed_reference_words():
    llm = FakeLLM([match([0], [0], note="ignored"), match([1], [1], "partial", "tense")])

    result = evaluate(llm, SENTENCE, "O aşık çok", "en")

    assert (result.correct, result.partial, result.missed) == (1, 1, 0)
    assert [m.note for m in result.matches] == ["", "tense"]
    assert [w.text for w in result.user_words] == ["O", "aşık", "çok"]


def test_invalid_ids_are_asked_again_then_dropped():
    llm = FakeLLM([match([7], [0])], [match([0], [1]), match([0], [0])])

    result = evaluate(llm, SENTENCE, "âşıktı", "en")

    assert len(llm.prompts) == 2 and "errors" in llm.prompts[1]
    assert (result.correct, result.partial, result.missed) == (1, 0, 1)


def test_empty_answer_misses_everything_without_the_model():
    result = evaluate(FakeLLM(), SENTENCE, " ... ", "ru")

    assert (result.correct, result.partial, result.missed) == (0, 0, 2)

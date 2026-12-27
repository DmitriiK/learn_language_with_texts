from src.book_pipeline.parse import parse_paragraph, split_sentences


def test_glosses_are_mapped_to_turkish_words():
    annotated = ("Yerleştirme  işi  bitince  (по  окончании  работы  по  размещению),  kafileyi  biraz\n"
                 "dinlendirip  öğle  yemeğine  aldılar  (группе  дали  немного  отдохнуть  / и/  на  обед\n"
                 "пригласили: «приняли»; _kafile — группа_ ).")
    plain = "Yerleştirme işi bitince, kafileyi biraz\ndinlendirip öğle yemeğine aldılar."

    [sentence] = parse_paragraph(1, 0, annotated, plain)

    assert [(c.first, c.last) for c in sentence.chunks] == [(0, 2), (3, 8)]
    assert sentence.chunks[0].ru == "по окончании работы по размещению"
    assert sentence.chunks[1].ru.endswith("пригласили: «приняли»")
    assert sentence.chunks[1].notes == ["kafile — группа"]


def test_sentence_split_keeps_reported_speech_together():
    text = "— Nasılsın? diye sordu. — İyiyim! — dedi Dr. Ali.\nAma gitmedi..."

    assert split_sentences(text) == [
        "— Nasılsın? diye sordu.", "— İyiyim! — dedi Dr. Ali.", "Ama gitmedi..."]

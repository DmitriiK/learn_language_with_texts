"""LLM stages: Turkish analysis (once per paragraph) and per-language translation + alignment."""
import json
from pathlib import Path
from typing import Callable

from .llm import LLM
from .parse import Sentence, tokenize, tr_lower

LANGUAGES = {"ru": "Russian", "en": "English"}
SKIP_TOPICS = {"vowel_harmony", "alphabet_and_pronunciation"}
POS = ["noun", "proper_noun", "verb", "adjective", "adverb", "pronoun", "numeral", "postposition",
       "conjunction", "particle", "determiner", "interjection", "onomatopoeia"]


def load_topics(rules_dir: Path) -> dict[str, str]:
    """{topic_id: one-line summary} from the English grammar rule files."""
    topics = {}
    for path in sorted(rules_dir.glob("*_en.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["topic_id"] not in SKIP_TOPICS:
            patterns = "; ".join(r["pattern"] for r in data["rules"] if r.get("pattern"))
            topics[data["topic_id"]] = f"{data['topic_name']} [{patterns}]"
    if not topics:
        raise FileNotFoundError(f"No grammar rules (*_en.json) found in {rules_dir}")
    return topics


def obj(**properties) -> dict:
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def arr(items: dict) -> dict:
    return {"type": "array", "items": items}


STR = {"type": "string"}
INT = {"type": "integer"}


def numbered(tokens: list[dict]) -> str:
    return " ".join(f"{t['id']}:{t['text']}" for t in tokens)


def ask_valid(llm: LLM, system: str, user: str, schema: dict,
              sentences: list[Sentence], check: Callable[[Sentence, dict], list[str]],
              repairs: int = 2) -> dict[str, tuple[dict, list[str]]]:
    """Ask, validate every sentence, ask again with the errors. Returns {id: (result, issues)}."""
    best: dict[str, tuple[dict, list[str]]] = {}
    prompt = user
    for _ in range(repairs + 1):
        answer = {s["sentence_id"]: s for s in llm.ask(system, prompt, schema)["sentences"]}
        for sentence in sentences:
            result = answer.get(sentence.id)
            errors = check(sentence, result) if result else ["sentence missing from the answer"]
            if result and (sentence.id not in best or len(errors) < len(best[sentence.id][1])):
                best[sentence.id] = (result, errors)
        failed = {s.id: best.get(s.id, (None, ["sentence missing from the answer"]))[1] for s in sentences}
        failed = {k: v for k, v in failed.items() if v}
        if not failed:
            break
        prompt = (f"{user}\n\nYour previous answer had these errors. Return ALL sentences again, fixed:\n"
                  f"{json.dumps(failed, ensure_ascii=False)}")
    return {s.id: best.get(s.id, ({}, ["no answer from the model"])) for s in sentences}


# ---------------------------------------------------------------- Turkish analysis

ANALYSIS_SYSTEM = """You are a Turkish morphologist annotating a text for language learners.
Words are given numbered. For every sentence return:

words: one entry per word id, in order.
 - root: the part of the word AS WRITTEN that carries the root, to be highlighted. It MUST be a
   prefix of the word (same letters). Strip all inflectional and derivational suffixes that are
   transparent to a learner. Keep surface changes: "yemeğine" -> "yemeğ", "diyor" -> "di",
   "Mamai'deki" -> "Mamai", "gidince" -> "gid", "çocuk" -> "çocuk".
 - lemma: the headword a learner would look up in a dictionary for THIS word, which is often
   longer than the root. Remove inflection only (case, plural, possessive, person, tense, converb,
   participle, verbal-noun endings); keep derivational and voice suffixes that form a new word.
   Verbs end in -mek/-mak. "yemeğine" -> "yemek", "gidince" -> "gitmek",
   "Yerleştirme" -> "yerleştirmek", "dinlendirip" -> "dinlendirmek", "görevli" -> "görevli".
 - pos: part of speech of the whole word.

grammar: every grammar topic from the list below that is really used in the sentence.
 - topic_id: from the list. Never tag vowel harmony.
 - word_ids: the word(s) forming the construction (several for e.g. "başladıktan sonra").
 - form: the suffix or particle as written, e.g. "-ince", "-diği için", "değil".
Tag each occurrence separately. One word often has several topics (plural + possessive + dative).

Grammar topics:
"""


def analysis_schema(topics: dict[str, str]) -> dict:
    word = obj(id=INT, root=STR, lemma=STR, pos={"type": "string", "enum": POS})
    grammar = obj(topic_id={"type": "string", "enum": list(topics)}, word_ids=arr(INT), form=STR)
    return obj(sentences=arr(obj(sentence_id=STR, words=arr(word), grammar=arr(grammar))))


def check_analysis(sentence: Sentence, result: dict) -> list[str]:
    errors = []
    ids = [w["id"] for w in result["words"]]
    if ids != list(range(len(sentence.tokens))):
        errors.append(f"words must have ids 0..{len(sentence.tokens) - 1}, each once, in order")
        return errors
    for word, token in zip(result["words"], sentence.tokens):
        if not word["root"] or not tr_lower(token["text"]).startswith(tr_lower(word["root"])):
            errors.append(f"root {word['root']!r} is not a prefix of word {token['id']}:{token['text']}")
    for g in result["grammar"]:
        if not g["word_ids"] or any(i not in ids for i in g["word_ids"]):
            errors.append(f"grammar {g['topic_id']} has invalid word_ids {g['word_ids']}")
    return errors


def analyse(llm: LLM, sentences: list[Sentence], topics: dict[str, str]):
    system = ANALYSIS_SYSTEM + "\n".join(f"- {k}: {v}" for k, v in topics.items())
    user = "\n".join(f"[{s.id}] {s.text}\n  words: {numbered(s.tokens)}" for s in sentences)
    return ask_valid(llm, system, user, analysis_schema(topics), sentences, check_analysis)


# ---------------------------------------------------------------- translation and alignment

ALIGN_RULES = """alignment: word-by-word correspondence as groups {tr: [Turkish word ids], tgt: [translation token ids], note}.
 - Make groups as small as possible; one-to-one is best. Use one-to-many, many-to-one or many-to-many
   only when the words cannot be separated (idioms, compound verbs, "başladıktan sonra").
 - Every Turkish word id appears in exactly one group. A translation token appears in at most one group.
 - tgt may be empty when a Turkish word has no counterpart; translation tokens added only for target
   grammar (articles etc.) go into the group of the word they belong to.
 - note: null for obvious pairs. Write a short note (in {language}) only when a learner would not see
   why the words correspond: idiom, literal meaning differs, suffix translated by a separate word,
   change of person or tense.
comments: short remarks in {language} on non-obvious points of the whole sentence or a group of words
(idiom, set phrase, cultural reference, unusual construction). word_ids are Turkish word ids, empty
for the whole sentence. Return an empty list when nothing is non-obvious.
"""

RU_SYSTEM = """You align a Turkish text with its Russian gloss from an Ilya Frank method book.
The Russian translation and its tokens are fixed; do not change them. Each book chunk says which
Turkish words a piece of Russian translates: keep alignment groups inside the chunk. Russian tokens
that are literal restatements (inside « ») or editor's insertions (inside / /) may join the group
they explain or be left unaligned. Do not repeat the book notes in your comments.

""" + ALIGN_RULES.replace("{language}", "Russian")

EN_SYSTEM = """You translate a Turkish story into English for language learners and align the words.
translation: natural but close English, keeping the Turkish clause structure where English allows.
The Russian gloss from the book is given as a hint for the intended meaning.
translation_tokens: the words of your translation in order, without punctuation; contractions and
hyphenated words are split into their letter/digit runs, except apostrophes inside a word ("didn't").
book_notes: translate each given Russian vocabulary note into English, same order (empty list if none).

""" + ALIGN_RULES.replace("{language}", "English")


def translation_schema(language: str) -> dict:
    group = obj(tr=arr(INT), tgt=arr(INT), note={"type": ["string", "null"]})
    fields = {"sentence_id": STR}
    if language != "ru":
        fields |= {"translation": STR, "translation_tokens": arr(STR), "book_notes": arr(STR)}
    fields |= {"alignment": arr(group), "comments": arr(obj(word_ids=arr(INT), text=STR))}
    return obj(sentences=arr(obj(**fields)))


def ru_translation(sentence: Sentence) -> str:
    return " ".join(c.ru for c in sentence.chunks if c.ru)


def check_alignment(sentence: Sentence, result: dict, tgt_size: int) -> list[str]:
    errors = []
    tr = [i for g in result["alignment"] for i in g["tr"]]
    tgt = [i for g in result["alignment"] for i in g["tgt"]]
    missing = sorted(set(range(len(sentence.tokens))) - set(tr))
    if missing:
        errors.append(f"Turkish word ids missing from alignment: {missing}")
    if len(tr) != len(set(tr)) or any(i >= len(sentence.tokens) or i < 0 for i in tr):
        errors.append("Turkish word ids must be valid and appear in only one group")
    if len(tgt) != len(set(tgt)) or any(i >= tgt_size or i < 0 for i in tgt):
        errors.append(f"translation token ids must be 0..{tgt_size - 1} and appear in only one group")
    return errors


def check_translation(sentence: Sentence, result: dict) -> list[str]:
    actual = [t["text"].lower() for t in tokenize(result["translation"])]
    if actual != [t.lower() for t in result["translation_tokens"]]:
        return [f"translation_tokens do not match the translation; expected {actual}"]
    errors = check_alignment(sentence, result, len(actual))
    notes = sum(len(c.notes) for c in sentence.chunks)
    if len(result["book_notes"]) != notes:
        errors.append(f"book_notes must have {notes} items")
    return errors


def translate(llm: LLM, sentences: list[Sentence], language: str):
    blocks = []
    for s in sentences:
        lines = [f"[{s.id}] {s.text}", f"  Turkish words: {numbered(s.tokens)}"]
        if language == "ru":
            lines.append(f"  Russian translation: {ru_translation(s)}")
            lines.append(f"  Russian tokens: {numbered(tokenize(ru_translation(s)))}")
            lines += [f"  chunk: Turkish words {c.first}-{c.last} = {c.ru}" for c in s.chunks]
        else:
            lines += [f"  Russian gloss (words {c.first}-{c.last}): {c.ru}" for c in s.chunks]
            lines += [f"  book note: {n}" for c in s.chunks for n in c.notes]
        blocks.append("\n".join(lines))
    user = "\n\n".join(blocks)
    if language == "ru":
        return ask_valid(llm, RU_SYSTEM, user, translation_schema(language), sentences,
                         lambda s, r: check_alignment(s, r, len(tokenize(ru_translation(s)))))
    return ask_valid(llm, EN_SYSTEM, user, translation_schema(language), sentences, check_translation)

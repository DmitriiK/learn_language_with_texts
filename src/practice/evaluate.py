"""Score a learner's Turkish answer against a sentence of the book.

The LLM only matches words and expressions; ids are checked and the counts computed here.
"""
from src.book_pipeline.annotate import INT, STR, arr, numbered, obj
from src.book_pipeline.llm import LLM
from src.book_pipeline.parse import tokenize
from src.data_classes.evaluation import EvaluationResult, MatchStatus, WordMatch
from src.prompts.prompt_reader import PromptName, read_prompt

LANGUAGE_NAMES = {"en": "English", "ru": "Russian"}
SCHEMA = obj(matches=arr(obj(
    user_word_ids=arr(INT), reference_word_ids=arr(INT),
    status={"type": "string", "enum": [s.value for s in MatchStatus]}, note=STR)))


def validate(matches: list[dict], user_size: int, reference_size: int) -> tuple[list[dict], list[str]]:
    """Keep the matches whose ids exist and are not used twice; report the others."""
    free_user, free_reference = set(range(user_size)), set(range(reference_size))
    kept, errors = [], []
    for match in matches:
        user, reference = set(match["user_word_ids"]), set(match["reference_word_ids"])
        if user and reference and user <= free_user and reference <= free_reference:
            kept.append(match)
            free_user -= user
            free_reference -= reference
        else:
            errors.append(f"empty, unknown or repeated ids: {match['user_word_ids']} -> {match['reference_word_ids']}")
    return kept, errors


def score(user_words: list[dict], reference_size: int, matches: list[dict]) -> EvaluationResult:
    found = [WordMatch(**{**m, "note": m["note"] if m["status"] == MatchStatus.PARTIAL else ""}) for m in matches]
    covered = {i for m in found for i in m.reference_word_ids}
    return EvaluationResult(
        user_words=user_words, matches=found,
        correct=sum(m.status == MatchStatus.CORRECT for m in found),
        partial=sum(m.status == MatchStatus.PARTIAL for m in found),
        missed=reference_size - len(covered))


def evaluate(llm: LLM, sentence: dict, text: str, language: str) -> EvaluationResult:
    """sentence is an entry of a paragraph file: text, words (with roots) and translation."""
    user_words, reference = tokenize(text), sentence["words"]
    if not user_words:
        return score([], len(reference), [])
    system = read_prompt(PromptName.EVALUATE_ANSWER)
    words = " ".join(f"{w['id']}:{w['text']}({w.get('root') or w['text']})" for w in reference)
    user = (f"native language: {LANGUAGE_NAMES[language]}\n"
            f"reference sentence: {sentence['text']}\n"
            f"reference words (root): {words}\n"
            f"translation: {sentence.get('translation') or '-'}\n\n"
            f"answer: {text}\n"
            f"answer words: {numbered(user_words)}")
    prompt = user
    for _ in range(2):  # one repair round
        matches, errors = validate(llm.ask(system, prompt, SCHEMA)["matches"], len(user_words), len(reference))
        if not errors:
            break
        prompt = f"{user}\n\nYour previous answer had these errors, fix them:\n" + "\n".join(errors)
    return score(user_words, len(reference), matches)

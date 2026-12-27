"""Run: python -m src.book_pipeline "data/input_texts/Ağlama gözlerim.md" --limit 5

Writes <out>/<name>/<lang>/p0001.json (one file per paragraph) and <out>/<name>/<lang>/index.json
(all paragraphs of the book), then <lang>/vocabulary.json from all paragraph files present. Every LLM answer is cached, so an interrupted or repeated run only
pays for what is missing.
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .annotate import LANGUAGES, analyse, load_topics, ru_translation, translate
from .llm import LLM
from .parse import Sentence, parse_book, tokenize
from .vocabulary import build_vocabulary, write_json


def build_record(sentence: Sentence, analysis: tuple, translation: tuple, language: str) -> dict:
    morph, morph_issues = analysis
    result, translation_issues = translation
    words = []
    by_id = {w["id"]: w for w in morph.get("words", [])}
    for token in sentence.tokens:
        word = dict(token)
        info = by_id.get(token["id"])
        if info:
            root_len = len(info["root"])
            word |= {"root": token["text"][:root_len],
                     "root_span": [token["start"], token["start"] + root_len],
                     "lemma": info["lemma"], "pos": info["pos"]}
        words.append(word)
    text = ru_translation(sentence) if language == "ru" else result.get("translation", "")
    notes = [n for c in sentence.chunks for n in c.notes]
    if language != "ru":
        notes = result.get("book_notes") or notes
    note_words = [list(range(c.first, c.last + 1)) for c in sentence.chunks for _ in c.notes]
    record = {
        "id": sentence.id,
        "paragraph": sentence.paragraph,
        "section": sentence.section,
        "text": sentence.text,
        "words": words,
        "translation": text,
        "translation_words": tokenize(text),
        "alignment": result.get("alignment", []),
        "grammar": morph.get("grammar", []),
        "comments": [{"word_ids": ids, "text": n, "source": "book"} for ids, n in zip(note_words, notes)]
        + [{**c, "source": "model"} for c in result.get("comments", [])],
    }
    if language == "ru":
        record["book_chunks"] = [{"word_ids": list(range(c.first, c.last + 1)), "text": c.ru}
                                 for c in sentence.chunks]
    issues = morph_issues + translation_issues
    if language == "ru":
        uncovered = [t["id"] for t in sentence.tokens
                     if not any(c.first <= t["id"] <= c.last for c in sentence.chunks)]
        if uncovered:
            issues.append(f"no book gloss for word ids {uncovered}")
    if issues:
        record["issues"] = issues
    return record


def process(llm: LLM, sentences: list[Sentence], topics: dict, languages: list[str]) -> dict[str, list]:
    analysis = analyse(llm, sentences, topics)
    records = {}
    for language in languages:
        translations = translate(llm, sentences, language)
        records[language] = [build_record(s, analysis[s.id], translations[s.id], language) for s in sentences]
    return records


def paragraph_file(number: int) -> str:
    return f"p{number:04d}.json"


def write_index(folder: Path, book: str, language: str, paragraphs: list[list[Sentence]]):
    """List every paragraph of the book; "file" is null for paragraphs not generated yet."""
    entries = []
    for sentences in paragraphs:
        number = sentences[0].paragraph
        name = paragraph_file(number)
        entries.append({"paragraph": number, "section": sentences[0].section,
                        "sentences": len(sentences), "words": sum(len(s.tokens) for s in sentences),
                        "preview": sentences[0].text[:80],
                        "file": name if (folder / name).exists() else None})
    write_json(folder / "index.json", {"book": book, "source_language": "tr", "language": language,
                                       "paragraphs": entries})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("book", type=Path, help="markdown file of the book")
    parser.add_argument("--out", type=Path, default=Path("data/output"))
    parser.add_argument("--rules", type=Path, default=Path("grammer_rules"))
    parser.add_argument("--langs", nargs="+", choices=LANGUAGES, default=list(LANGUAGES))
    parser.add_argument("--start", type=int, default=1, help="first paragraph, 1-based")
    parser.add_argument("--limit", type=int, help="number of paragraphs (default: all)")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--model", help="deployment name (default: AZURE_LLM_MODEL or gpt-6.1-terra)")
    parser.add_argument("--no-vocab", action="store_true", help="skip building vocabulary.json")
    parser.add_argument("--parse-only", action="store_true", help="show parsing statistics, no LLM calls")
    args = parser.parse_args()

    paragraphs = parse_book(args.book.read_text(encoding="utf-8"))
    selected = paragraphs[args.start - 1:][:args.limit]
    sentences = [s for p in selected for s in p]
    print(f"{len(selected)}/{len(paragraphs)} paragraphs, {len(sentences)} sentences, "
          f"{sum(len(s.tokens) for s in sentences)} words, "
          f"{sum(not s.chunks for s in sentences)} sentences without a book gloss of their own")
    if args.parse_only:
        return

    topics = load_topics(args.rules)
    llm = LLM(args.out / ".cache", args.model)
    book_dir = args.out / args.book.stem
    written = {language: [0, 0] for language in args.langs}  # sentences, sentences with issues
    failures = []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(process, llm, p, topics, args.langs): i for i, p in enumerate(selected)}
        for done, future in enumerate(as_completed(futures), 1):
            number = selected[futures[future]][0].paragraph
            try:
                for language, records in future.result().items():
                    write_json(book_dir / language / paragraph_file(number),
                               {"book": args.book.stem, "source_language": "tr", "language": language,
                                "model": llm.model, "paragraph": number, "sentences": records})
                    written[language][0] += len(records)
                    written[language][1] += sum("issues" in r for r in records)
            except Exception as e:  # keep the rest of the book; a rerun retries the failed ones
                failures.append((number, repr(e)))
            print(f"\r{done}/{len(selected)} paragraphs", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)

    for language, (count, flagged) in written.items():
        write_index(book_dir / language, args.book.stem, language, paragraphs)
        print(f"{book_dir / language}: wrote {count} sentences, {flagged} with issues")
    if not args.no_vocab:
        print(f"Vocabulary: {build_vocabulary(llm, book_dir, args.book.stem, args.langs, args.workers)}")
    print(f"LLM usage: {llm.usage}")
    if failures:
        print(f"{len(failures)} paragraphs failed, rerun to retry: {failures[:5]}")
        sys.exit(1)


if __name__ == "__main__":
    main()

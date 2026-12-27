"""Frequency vocabulary by lemma and meaning, built from the paragraph files on disk.

All occurrences of a lemma are compared together, so sense numbers are consistent across the book
and identical in every language. A lemma with several meanings gets one entry per meaning.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .annotate import INT, LANGUAGES, POS, STR, arr, obj
from .llm import LLM
from .parse import tr_lower

BATCH = 60  # occurrences per LLM call

SYSTEM = """You build a Turkish learner's vocabulary from a book. For each lemma you get its
occurrences: a number, the word form, the sentence and how that word was translated there.
Group the occurrences by meaning.
 - A sense is a separate dictionary meaning (homonym or clearly different use, e.g. "yüz": face /
   hundred / to swim). Do NOT split on shades of wording or on grammatical form.
 - A word used in a fixed expression with its own meaning (compound verb, idiom) is a separate sense;
   give the expression in dictionary form in "expression" (e.g. "teşekkür etmek"), otherwise null.
 - existing_senses, when given, were found earlier in the book: reuse their numbers when the meaning
   is the same, and add new numbers only for new meanings.
 - Every occurrence number belongs to exactly one sense. Return every listed sense with its meaning
   as a short dictionary gloss ({languages}), independent of the form in any one sentence.
"""


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def collect(book_dir: Path, languages: list[str]) -> tuple[dict, dict]:
    """Read paragraph files. Returns ({(lemma, is_proper): occurrences}, {path: file content})."""
    files, words = {}, {}
    for language in languages:
        for path in sorted((book_dir / language).glob("p*.json")):
            files[path] = data = json.loads(path.read_text(encoding="utf-8"))
            for sentence in data["sentences"]:
                targets = {t["id"]: t["text"] for t in sentence["translation_words"]}
                for word in sentence["words"]:
                    if "lemma" not in word:
                        continue
                    occurrence = words.setdefault((sentence["id"], word["id"]), {
                        "paragraph": sentence["paragraph"], "sentence_id": sentence["id"],
                        "word_id": word["id"], "form": word["text"], "lemma": word["lemma"],
                        "pos": word["pos"], "text": sentence["text"], "hints": {}})
                    occurrence["hints"][language] = " ".join(
                        targets[i] for g in sentence["alignment"] if word["id"] in g["tr"]
                        for i in g["tgt"] if i in targets)
    lemmas: dict[tuple[str, bool], list] = {}
    for key in sorted(words):
        o = words[key]
        lemmas.setdefault((tr_lower(o["lemma"]), o["pos"] == "proper_noun"), []).append(o)
    return lemmas, files


def schema(languages: list[str]) -> dict:
    sense = obj(sense=INT, pos={"type": "string", "enum": POS}, expression={"type": ["string", "null"]},
                occurrences=arr(INT), **{f"meaning_{lang}": STR for lang in languages})
    return obj(lemmas=arr(obj(key=INT, senses=arr(sense))))


def cluster(llm: LLM, group: list[tuple[str, list]], languages: list[str], known: list[dict]) -> list[list]:
    """group: [(lemma, occurrences)]. Returns the senses for each lemma, in order."""
    system = SYSTEM.replace("{languages}", " and ".join(f"meaning_{x} in {LANGUAGES[x]}" for x in languages))
    blocks = []
    for key, (lemma, occurrences) in enumerate(group):
        lines = [f"## key {key}: {lemma}"]
        if known:
            lines.append(f"existing_senses: {json.dumps(known, ensure_ascii=False)}")
        lines += [f"{n}. {o['form']} | {o['text']} | {' / '.join(filter(None, o['hints'].values()))}"
                  for n, o in enumerate(occurrences)]
        blocks.append("\n".join(lines))
    user = prompt = "\n\n".join(blocks)
    for _ in range(3):
        answer = {x["key"]: x["senses"] for x in llm.ask(system, prompt, schema(languages))["lemmas"]}
        errors = [f"key {key}: each occurrence 0..{len(occurrences) - 1} must be in exactly one sense"
                  for key, (_, occurrences) in enumerate(group)
                  if sorted(n for s in answer.get(key, []) for n in s["occurrences"])
                  != list(range(len(occurrences)))]
        if not errors:
            break
        prompt = f"{user}\n\nYour previous answer had these errors, fix them:\n" + "\n".join(errors)
    return [answer.get(key, []) for key in range(len(group))]


def senses_for(llm: LLM, lemma: str, occurrences: list, languages: list[str]) -> list[dict]:
    """Senses of a frequent lemma, processed in batches that share the sense list."""
    senses: dict[int, dict] = {}
    for start in range(0, len(occurrences), BATCH):
        part = occurrences[start:start + BATCH]
        known = [{k: v for k, v in s.items() if k != "occurrences"} for s in senses.values()]
        for found in cluster(llm, [(lemma, part)], languages, known)[0]:
            sense = senses.setdefault(found["sense"], {**found, "occurrences": []})
            sense["occurrences"] += [part[n] for n in found["occurrences"] if 0 <= n < len(part)]
    return list(senses.values())


def build_vocabulary(llm: LLM, book_dir: Path, book: str, languages: list[str], workers: int = 8) -> dict:
    lemmas, files = collect(book_dir, languages)
    big, batches, batch, size = [], [], [], 0
    for key, occurrences in lemmas.items():
        if len(occurrences) > BATCH:
            big.append(key)
            continue
        if size + len(occurrences) > BATCH:
            batches.append(batch)
            batch, size = [], 0
        batch.append(key)
        size += len(occurrences)
    if batch:
        batches.append(batch)

    def run_batch(keys):
        results = cluster(llm, [(k[0], lemmas[k]) for k in keys], languages, [])
        return {k: [{**s, "occurrences": [lemmas[k][n] for n in s["occurrences"] if 0 <= n < len(lemmas[k])]}
                    for s in senses] for k, senses in zip(keys, results)}

    found: dict = {}
    with ThreadPoolExecutor(workers) as pool:
        for part in pool.map(run_batch, batches):
            found.update(part)
        found.update(zip(big, pool.map(lambda k: senses_for(llm, k[0], lemmas[k], languages), big)))

    entries, vocab_ids = [], {}
    for (lemma, proper), senses in found.items():
        senses = sorted((s for s in senses if s["occurrences"]),
                        key=lambda s: (s["occurrences"][0]["sentence_id"], s["occurrences"][0]["word_id"]))
        for number, sense in enumerate(senses, 1):
            vocab_id = f"{lemma}{'#name' if proper else ''}#{number}"
            occurrences = sense["occurrences"]
            for o in occurrences:
                vocab_ids[o["sentence_id"], o["word_id"]] = vocab_id
            entries.append({
                **{k: sense[k] for k in sense if k != "occurrences"},
                "id": vocab_id,
                "lemma": occurrences[0]["lemma"] if proper else lemma,
                "sense": number,
                "count": len(occurrences),
                "lemma_count": len(lemmas[lemma, proper]),
                "occurrences": [{k: o[k] for k in ("paragraph", "sentence_id", "word_id", "form")}
                                for o in occurrences],
            })
    entries.sort(key=lambda e: (-e["lemma_count"], e["lemma"], e["sense"]))

    for language in languages:
        write_json(book_dir / language / "vocabulary.json", {
            "book": book, "source_language": "tr", "language": language,
            "entries": [{"id": e["id"], "lemma": e["lemma"], "sense": e["sense"], "pos": e["pos"],
                         "meaning": e[f"meaning_{language}"],
                         "expression": e["expression"],
                         "count": e["count"], "lemma_count": e["lemma_count"],
                         "occurrences": e["occurrences"]} for e in entries]})
    # Link every word in the paragraph files back to its vocabulary entry.
    for path, data in files.items():
        for sentence in data["sentences"]:
            for word in sentence["words"]:
                if (sentence["id"], word["id"]) in vocab_ids:
                    word["vocab_id"] = vocab_ids[sentence["id"], word["id"]]
        write_json(path, data)
    return {"lemmas": len(lemmas), "entries": len(entries),
            "words_without_entry": sum(map(len, lemmas.values())) - len(vocab_ids)}

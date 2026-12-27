"""Deterministic parsing of an Ilya Frank method book. No LLM calls here.

The book alternates an annotated paragraph (Turkish chunks, each followed by a Russian gloss in
parentheses) with the same paragraph as clean Turkish in **bold**. Sentences come from the bold
text; Russian glosses and vocabulary notes come from the annotated text.
"""
import difflib
import re
from dataclasses import dataclass, field

WORD_RE = re.compile(r"[^\W_]+(?:['’`][^\W_]+)*")
CYRILLIC_RE = re.compile(r"[а-яёА-ЯЁ]")
SECTION_RE = re.compile(r"(?m)^[#\s]*\*{3,}\s*$")
SECTION_MARK = "§"
ABBREVIATIONS = {"dr", "prof", "bn", "sn", "doç", "vs", "vb", "örn"}
# Sentence end: punctuation, then whitespace, then (optional dash / quote) an uppercase letter or digit.
BOUNDARY_RE = re.compile(
    r"([.!?…]+[»\"”’')\]]*)(\s+)(?=(?:[—–-]\s*)?[«\"“(]?[A-ZÇĞİÖŞÜÂÎÛ0-9])"
    r"|(:)(\s*\n\s*)(?=[—–])"
)


def tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def tokenize(text: str) -> list[dict]:
    return [{"id": i, "text": m.group(), "start": m.start(), "end": m.end()}
            for i, m in enumerate(WORD_RE.finditer(text))]


def squash(text: str) -> str:
    return " ".join(text.split())


@dataclass
class Chunk:
    """A book gloss covering the Turkish words first..last (token ids inside one sentence)."""
    first: int
    last: int
    ru: str
    notes: list[str] = field(default_factory=list)


@dataclass
class Sentence:
    id: str
    paragraph: int
    section: int
    text: str
    tokens: list[dict]
    chunks: list[Chunk] = field(default_factory=list)


def split_sentences(text: str) -> list[str]:
    sentences, start = [], 0
    for m in BOUNDARY_RE.finditer(text):
        punct_end = m.end(1) if m.group(1) else m.end(3)
        last_word = re.search(r"(\w+)\.$", text[start:punct_end])
        if last_word and tr_lower(last_word.group(1)) in ABBREVIATIONS:
            continue
        sentences.append(text[start:punct_end])
        start = m.end()
    sentences.append(text[start:])
    return [squash(s) for s in sentences if WORD_RE.search(s)]


def split_annotated(annotated: str) -> tuple[list[str], list[tuple[int, str]]]:
    """Return the Turkish words outside glosses and [(number of words before gloss, gloss body)]."""
    words: list[str] = []
    glosses: list[tuple[int, str]] = []
    outside, inside, depth = [], [], 0

    def flush_outside():
        words.extend(WORD_RE.findall("".join(outside)))
        outside.clear()

    for ch in annotated:
        if ch == "(":
            if depth == 0:
                flush_outside()
            else:
                inside.append(ch)
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth:
                inside.append(ch)
                continue
            body = "".join(inside)
            inside.clear()
            if CYRILLIC_RE.search(body):
                glosses.append((len(words), body))
            else:  # parentheses that belong to the Turkish text itself
                words.extend(WORD_RE.findall(body))
        else:
            (inside if depth else outside).append(ch)
    flush_outside()
    return words, glosses


def split_gloss(body: str) -> tuple[str, list[str]]:
    """Separate the translation from the italic vocabulary notes."""
    notes = [squash(n) for n in re.findall(r"_([^_]+)_", body)]
    gloss = squash(re.sub(r"_[^_]+_", "", body)).strip(" ;,:")
    return gloss, notes


def pair_blocks(markdown: str) -> list[tuple[int, str, str]]:
    """[(section number, annotated text, clean Turkish text)] per paragraph."""
    text = SECTION_RE.sub(SECTION_MARK, markdown)
    # Drop the title pages: the story starts after the last "#" heading of the front matter.
    headings = list(re.finditer(r"(?m)^(?:#.*|_.*_)\s*$", text[:3000]))
    if headings:
        text = text[headings[-1].end():]
    parts = re.split(r"\*\*(.+?)\*\*", text, flags=re.S)
    pairs: list[list] = []
    section = 0
    for annotated, plain in zip(parts[::2], parts[1::2]):
        section += annotated.count(SECTION_MARK)
        annotated = annotated.replace(SECTION_MARK, "").strip()
        if not annotated and pairs:  # bold block cut in two by a page break
            pairs[-1][2] += "\n" + plain
        else:
            pairs.append([section, annotated, plain])
    return [tuple(p) for p in pairs]


def parse_paragraph(number: int, section: int, annotated: str, plain: str) -> list[Sentence]:
    sentences = [Sentence(f"p{number:04d}.s{i:02d}", number, section, s, tokenize(s))
                 for i, s in enumerate(split_sentences(plain), 1)]
    # Position of every clean-text word as (sentence index, token id).
    positions = [(si, t["id"]) for si, s in enumerate(sentences) for t in s.tokens]
    plain_words = [tr_lower(t["text"]) for s in sentences for t in s.tokens]
    annotated_words, glosses = split_annotated(annotated)

    # Map annotated-word index to clean-word index; the two texts can differ slightly.
    matcher = difflib.SequenceMatcher(None, [tr_lower(w) for w in annotated_words], plain_words, autojunk=False)
    to_plain: dict[int, int] = {}
    for a, b, size in matcher.get_matching_blocks():
        to_plain.update({a + k: b + k for k in range(size)})

    previous_end = -1
    for words_before, body in glosses:
        end = next((to_plain[i] for i in range(words_before - 1, -1, -1) if i in to_plain), None)
        ru, notes = split_gloss(body)
        if end is None or end <= previous_end:
            if end is not None and sentences:  # second gloss on the same words
                si = positions[end][0]
                if sentences[si].chunks:
                    sentences[si].chunks[-1].notes += [n for n in [ru, *notes] if n]
            continue
        si, last = positions[end]
        first_si, first = positions[previous_end + 1]
        sentences[si].chunks.append(Chunk(first if first_si == si else 0, last, ru, notes))
        previous_end = end
    return sentences


def parse_book(markdown: str) -> list[list[Sentence]]:
    return [p for p in (parse_paragraph(n, *block) for n, block in enumerate(pair_blocks(markdown), 1)) if p]

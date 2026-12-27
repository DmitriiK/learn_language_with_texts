"""Build the static site for GitHub Pages: python -m src.book_pipeline.site

Copies site/ (the app), the generated books from data/output/ and the grammar rules into docs/.
docs/ is rebuilt from scratch each time.
"""
import argparse
import json
import re
import shutil
import unicodedata
from pathlib import Path

from .parse import tr_lower
from .vocabulary import write_json

MARKER = ".built-site"  # lets us delete only a folder this script created


def slugify(name: str) -> str:
    plain = unicodedata.normalize("NFKD", tr_lower(name).replace("ı", "i"))
    plain = plain.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "text"


def build(source: Path, books_dir: Path, rules_dir: Path, out: Path) -> list[dict]:
    if out.exists():
        if not (out / MARKER).exists():
            raise SystemExit(f"{out} exists and was not built by this script; not touching it")
        shutil.rmtree(out)
    shutil.copytree(source, out)
    (out / MARKER).touch()
    (out / ".nojekyll").touch()

    books = []
    for book_dir in sorted(p for p in books_dir.iterdir() if p.is_dir()):
        indexes = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))
                   for p in sorted(book_dir.glob("*/index.json"))}
        if not indexes:
            continue
        slug = slugify(book_dir.name)
        for language, index in indexes.items():
            target = out / "data" / slug / language
            target.mkdir(parents=True)
            for name in ["index.json", *(p["file"] for p in index["paragraphs"] if p["file"])]:
                shutil.copy(book_dir / language / name, target / name)
        first = next(iter(indexes.values()))
        audio = sorted((book_dir / "audio").glob("p*.mp3"))
        if audio:
            target = out / "data" / slug / "audio"
            target.mkdir(parents=True)
            for mp3 in audio:
                shutil.copy(mp3, target / mp3.name)
                shutil.copy(mp3.with_suffix(".json"), target / f"{mp3.stem}.json")
        books.append({"slug": slug, "title": book_dir.name, "source_language": first["source_language"],
                      "languages": list(indexes), "total": len(first["paragraphs"]), "audio": [int(f.stem[1:]) for f in audio],
                      "ready": sum(bool(p["file"]) for p in first["paragraphs"])})
    write_json(out / "data" / "books.json", books)

    for language in sorted({lang for b in books for lang in b["languages"]}):
        topics = [json.loads(p.read_text(encoding="utf-8")) for p in rules_dir.glob(f"*_{language}.json")]
        topics.sort(key=lambda t: (t["level"], min(t["lessons"], default=0), t["topic_name"]))
        folder = out / "data" / "grammar" / language
        for topic in topics:
            write_json(folder / f"{topic['topic_id']}.json", topic)
        write_json(folder / "index.json", [{k: t[k] for k in ("topic_id", "topic_name", "topic_name_tr", "level")}
                                           for t in topics])
    return books


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, default=Path("site"))
    parser.add_argument("--books", type=Path, default=Path("data/output"))
    parser.add_argument("--rules", type=Path, default=Path("grammer_rules"))
    parser.add_argument("--out", type=Path, default=Path("docs"))
    args = parser.parse_args()
    for book in build(args.source, args.books, args.rules, args.out):
        print(f"{book['title']}: {book['ready']}/{book['total']} paragraphs, {book['languages']}")


if __name__ == "__main__":
    main()

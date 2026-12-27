"""Voice the processed paragraphs with Azure TTS: python -m src.book_pipeline.tts "data/output/Ağlama gözlerim"

One mp3 per paragraph, one voice per sentence: the narrator reads the story, each speaker in direct
speech gets another voice and keeps it through the book. Next to each mp3 a json file holds the
start and end of every Turkish word, for the reading cursor.

Writes <book>/audio/p0001.mp3, p0001.json and cast.json (speaker -> voice; edit it to recast).
Unchanged paragraphs are not regenerated. Needs SPEECH_KEY and the Azure LLM settings in .env.
"""
import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import azure.cognitiveservices.speech as speechsdk
from dotenv import load_dotenv

from .annotate import STR, arr, obj
from .llm import LLM
from .parse import WORD_RE, tr_lower
from .vocabulary import write_json

NARRATOR = "tr-TR-AhmetNeural"
# Only voices that report word timings. Multilingual voices are told to speak Turkish.
CHARACTER_VOICES = {
    "male": ["en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural",
             "de-DE-FlorianMultilingualNeural"],
    "female": ["tr-TR-EmelNeural", "en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural",
               "fr-FR-VivienneMultilingualNeural"],
}
PAUSE = '<break time="400ms"/>'
SPEAKER_BATCH = 40  # sentences per LLM call

SPEAKER_SYSTEM = """You prepare a Turkish story for a multi-voice audiobook. For every sentence, say
who speaks it aloud.
 - speaker: null for narration, including indirect speech. For direct speech or quoted thoughts, the
   character's name as the story gives it (or a short stable description such as "waiter").
   A sentence mixing a quote with "he said" belongs to the quoted character only if it is mostly the quote.
 - Reuse the names in known_characters for the same person.
 - gender: male or female of the speaker, unknown only if the story gives no clue.
"""
SPEAKER_SCHEMA = obj(sentences=arr(obj(
    sentence_id=STR, speaker={"type": ["string", "null"]},
    gender={"type": "string", "enum": ["male", "female", "unknown"]})))


def read_paragraphs(book_dir: Path) -> dict[str, list[dict]]:
    """{"p0001": sentences} for every processed paragraph, from whichever language has it."""
    files = {p.name: p for p in sorted(book_dir.glob("*/p*.json")) if p.parent.name != "audio"}
    return {Path(n).stem: json.loads(files[n].read_text(encoding="utf-8"))["sentences"] for n in sorted(files)}


def find_speakers(llm: LLM, sentences: list[dict]) -> dict[str, dict]:
    """{sentence id: {speaker, gender}}, read in story order so speakers carry over between batches."""
    found, known = {}, {}
    for start in range(0, len(sentences), SPEAKER_BATCH):
        batch = sentences[start:start + SPEAKER_BATCH]
        previous = [f"{s['text']}  <{found.get(s['id'], {}).get('speaker') or 'narrator'}>"
                    for s in sentences[max(0, start - 6):start]]
        user = (f"known_characters: {json.dumps(known, ensure_ascii=False)}\n"
                f"previous sentences:\n" + "\n".join(previous) + "\n\nsentences:\n"
                + "\n".join(f"[{s['id']}] {s['text']}" for s in batch))
        for answer in llm.ask(SPEAKER_SYSTEM, user, SPEAKER_SCHEMA)["sentences"]:
            found[answer["sentence_id"]] = answer
            if answer["speaker"]:
                known[answer["speaker"]] = answer["gender"]
    return found


def assign_voices(cast: dict[str, str], speakers: dict[str, dict]):
    """Give every new speaker the least used voice of their gender. Existing entries are kept."""
    for answer in speakers.values():
        name = answer["speaker"]
        if name and name not in cast:
            pool = CHARACTER_VOICES.get(answer["gender"], CHARACTER_VOICES["male"])
            cast[name] = min(pool, key=list(cast.values()).count)


def build_ssml(sentences: list[dict], voices: list[str]) -> str:
    parts = []
    for sentence, voice in zip(sentences, voices):
        text = escape(sentence["text"])
        if "Multilingual" in voice:
            text = f'<lang xml:lang="tr-TR">{text}</lang>'
        parts.append(f"<voice name={quoteattr(voice)}>{text}{PAUSE}</voice>")
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="tr-TR">'
            + "".join(parts) + "</speak>")


def synthesize(ssml: str) -> tuple[bytes, list[tuple[str, int, int]]]:
    """Returns the mp3 and [(word, start ms, end ms)] in speaking order."""
    config = speechsdk.SpeechConfig(subscription=os.environ["SPEECH_KEY"].strip(),
                                    region=os.getenv("SPEECH_REGION", "westeurope").strip())
    config.set_speech_synthesis_output_format(speechsdk.SpeechSynthesisOutputFormat.Audio24Khz48KBitRateMonoMp3)
    synthesizer = speechsdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    spoken = []

    def on_word(event):
        if event.boundary_type == speechsdk.SpeechSynthesisBoundaryType.Word:
            start = event.audio_offset // 10_000  # 100 ns ticks
            spoken.append((event.text, start, start + int(event.duration.total_seconds() * 1000)))

    synthesizer.synthesis_word_boundary.connect(on_word)
    result = synthesizer.speak_ssml_async(ssml).get()
    if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
        raise RuntimeError(f"TTS failed: {result.cancellation_details.error_details}")
    return result.audio_data, sorted(spoken, key=lambda w: w[1])


def align_words(sentences: list[dict], spoken: list[tuple[str, int, int]]) -> list[list[list[int]]]:
    """Per sentence [[word id, start, end]]. The engine may group or split words differently."""
    expected = [(i, w["id"], tr_lower(w["text"])) for i, s in enumerate(sentences) for w in s["words"]]
    timings: list[list[list[int]]] = [[] for _ in sentences]
    position = 0
    for text, start, end in spoken:
        for piece in WORD_RE.findall(text):
            for k in range(position, min(position + 4, len(expected))):
                if expected[k][2] == tr_lower(piece):
                    sentence, word_id, _ = expected[k]
                    timings[sentence].append([word_id, start, end])
                    position = k + 1
                    break
    return timings


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("book_dir", type=Path, help="folder of one processed book, e.g. data/output/<name>")
    parser.add_argument("--narrator", default=NARRATOR)
    parser.add_argument("--workers", type=int, default=3, help="parallel requests (free tier: use 1)")
    parser.add_argument("--force", action="store_true", help="regenerate unchanged paragraphs")
    args = parser.parse_args()
    load_dotenv()

    paragraphs = read_paragraphs(args.book_dir)
    if not paragraphs:
        raise SystemExit(f"No processed paragraphs in {args.book_dir}")
    llm = LLM(args.book_dir.parent / ".cache")
    speakers = find_speakers(llm, [s for sentences in paragraphs.values() for s in sentences])

    audio_dir = args.book_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    cast_file = audio_dir / "cast.json"
    cast = json.loads(cast_file.read_text(encoding="utf-8")) if cast_file.exists() else {}
    assign_voices(cast, speakers)
    write_json(cast_file, cast)

    jobs = []
    for name, sentences in paragraphs.items():
        who = [speakers.get(s["id"], {}).get("speaker") for s in sentences]
        voices = [cast[w] if w else args.narrator for w in who]
        ssml = build_ssml(sentences, voices)
        digest = hashlib.sha256(ssml.encode()).hexdigest()
        meta = audio_dir / f"{name}.json"
        if not args.force and meta.exists() and (audio_dir / f"{name}.mp3").exists() \
                and json.loads(meta.read_text(encoding="utf-8"))["ssml_sha256"] == digest:
            continue
        jobs.append((name, sentences, who, voices, ssml, digest))
    print(f"{len(jobs)} paragraphs to voice, {sum(len(s['text']) for j in jobs for s in j[1])} characters")

    def run(job):
        name, sentences, who, voices, ssml, digest = job
        try:
            audio, spoken = synthesize(ssml)
        except RuntimeError as e:
            return f"{name}: {e}"
        timings = align_words(sentences, spoken)
        (audio_dir / f"{name}.mp3").write_bytes(audio)
        write_json(audio_dir / f"{name}.json", {"ssml_sha256": digest, "sentences": [
            {"id": s["id"], "speaker": w, "voice": v, "words": t}
            for s, w, v, t in zip(sentences, who, voices, timings)]})
        missing = sum(len(s["words"]) - len(t) for s, t in zip(sentences, timings))
        if missing:
            print(f"{name}: no timing for {missing} words")

    with ThreadPoolExecutor(args.workers) as pool:
        failures = [f for f in pool.map(run, jobs) if f]
    print(f"Done: {len(jobs) - len(failures)} generated, {len(failures)} failed")
    print(f"Cast: {cast}\nLLM usage: {llm.usage}")
    if failures:
        print("Rerun to retry:", *failures[:5], sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()

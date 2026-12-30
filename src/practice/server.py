"""The reader with practice mode, for local use: python -m src.practice.server

Serves docs/ and the API behind the practice panel. It has no login and spends the Azure keys of
.env, so it listens on this computer only.
"""
import argparse
import json
import logging
from functools import cache
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles

from src.book_pipeline.llm import LLM
from src.data_classes.evaluation import EvaluationRequest, EvaluationResult
from src.practice.evaluate import evaluate
from src.practice.speech import transcribe

DOCS = Path("docs")
CACHE_DIR = Path("data/output/.cache")
MAX_AUDIO_BYTES = 4_000_000  # about two minutes of 16 kHz mono

load_dotenv()
logger = logging.getLogger("uvicorn.error")
app = FastAPI()
# Refuses requests that reach this computer under another name (DNS rebinding).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@cache
def llm() -> LLM:
    return LLM(CACHE_DIR)


def find_sentence(book: str, language: str, sentence_id: str) -> dict:
    """The sentence as published on the site; the request fields are restricted by their patterns."""
    path = DOCS / "data" / book / language / f"{sentence_id.split('.')[0]}.json"
    if path.is_file():
        for sentence in json.loads(path.read_text(encoding="utf-8"))["sentences"]:
            if sentence["id"] == sentence_id:
                return sentence
    raise HTTPException(404, "No such sentence")


def failure(error: Exception) -> HTTPException:
    logger.error("%s: %s", type(error).__name__, error)
    return HTTPException(502, str(error)[:300])


@app.get("/api/health")
def health():
    return {"practice": True}


@app.post("/api/evaluate")
def evaluate_answer(request: EvaluationRequest) -> EvaluationResult:
    sentence = find_sentence(request.book, request.language, request.sentence_id)
    try:
        return evaluate(llm(), sentence, request.text, request.language)
    except Exception as error:
        raise failure(error)


@app.post("/api/transcribe")
async def transcribe_answer(request: Request):
    """The body is the recording itself, a WAV file."""
    # A browser only lets other sites send this type after a preflight, which is never granted.
    if request.headers.get("content-type") != "audio/wav":
        raise HTTPException(415, "Send the recording as audio/wav")
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "The recording is too long")
    try:
        return {"text": await run_in_threadpool(transcribe, bytes(audio))}
    except Exception as error:
        raise failure(error)


app.mount("/", StaticFiles(directory=DOCS, html=True, check_dir=False))  # last: it matches every path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

"""Practice mode: a learner's Turkish answer and its evaluation against a sentence of the book."""
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class MatchStatus(StrEnum):
    CORRECT = "correct"
    PARTIAL = "partial"  # right root or idea, wrong grammar or spelling


class EvaluationRequest(BaseModel):
    book: str = Field(pattern=r"^[a-z0-9-]+$")  # slug of the book on the site
    language: Literal["en", "ru"]  # the learner's native language, used for the notes
    sentence_id: str = Field(pattern=r"^p\d{4}\.s\d{2,}$")
    text: str = Field(min_length=1, max_length=1000)


class AnswerWord(BaseModel):
    id: int
    text: str
    start: int  # offsets in the answer, in code points
    end: int


class WordMatch(BaseModel):
    """One word or expression of the answer that stands for part of the reference sentence."""
    user_word_ids: list[int]
    reference_word_ids: list[int]
    status: MatchStatus
    note: str = ""  # what is wrong, for partial matches


class EvaluationResult(BaseModel):
    user_words: list[AnswerWord]
    matches: list[WordMatch]
    correct: int  # words or expressions
    partial: int  # words or expressions
    missed: int  # reference words not covered by any match

"""Private, local memory for explicitly supplied recurring application answers."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

AnswerValue = str | list[str] | bool


def normalize_question(question: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", question.casefold()).strip()
    aliases = (
        (r"\b(?:spoken )?language skills?\b.*", "spoken languages"),
        (r"\b(?:year of )?high school graduation\b.*", "high school graduation year"),
        (r"\bhigh school name\b.*", "high school name"),
        (r"\b(?:how|where).*(?:hear|learn).*(?:role|job|opportunity)\b.*", "discovery source"),
        (r"\b.*resident of california\b.*", "california residency"),
        (r"\b.*share.*(?:resume|contact).*(?:partners?|third part)\b.*", "partner sharing consent"),
        (r"\b.*ai notetaker.*\b.*", "ai notetaker consent"),
    )
    for pattern, key in aliases:
        if re.fullmatch(pattern, normalized):
            return key
    return normalized


class RememberedAnswer(BaseModel):
    question: str
    normalized_key: str
    answer: AnswerValue
    answer_type: Literal["text", "single_choice", "multiple_choice", "boolean"]
    timestamp: str
    source: str


class AnswerMemory(BaseModel):
    answers: list[RememberedAnswer] = Field(default_factory=list)

    def find(self, question: str) -> RememberedAnswer | None:
        key = normalize_question(question)
        return next((item for item in reversed(self.answers) if item.normalized_key == key), None)

    def remember(
        self,
        question: str,
        answer: AnswerValue,
        answer_type: Literal["text", "single_choice", "multiple_choice", "boolean"],
        *,
        source: str = "explicit_user_input",
    ) -> None:
        key = normalize_question(question)
        self.answers = [item for item in self.answers if item.normalized_key != key]
        self.answers.append(
            RememberedAnswer(
                question=question,
                normalized_key=key,
                answer=answer,
                answer_type=answer_type,
                timestamp=datetime.now(UTC).isoformat(),
                source=source,
            )
        )


def load_answer_memory(path: Path) -> AnswerMemory:
    if not path.is_file():
        return AnswerMemory()
    return AnswerMemory.model_validate_json(path.read_text(encoding="utf-8"))


def save_answer_memory(path: Path, memory: AnswerMemory) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(memory.model_dump_json(indent=2), encoding="utf-8")

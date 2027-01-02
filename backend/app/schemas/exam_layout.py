"""The columns of a result list, as somebody of the institution explained them."""
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .responses import Timestamp

WIDEST = 120
Place = Annotated[int, Field(ge=0, lt=WIDEST)]


class LessonColumns(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
    correct: Place
    wrong: Place
    blank: Place | None = None
    questions: int | None = Field(None, ge=1, le=500)  # For a list that leaves the blank answers out.
    net: Place | None = None  # Only compared with what is worked out.


class Plan(BaseModel):
    """Either one topic in each row, or one student in each row with the lessons side by side."""
    model_config = ConfigDict(extra="forbid")

    line: int = Field(ge=0, lt=30)  # Row of the column titles.
    above: bool = False  # The lesson names are in merged cells one row higher.
    student: Place
    number: Place | None = None
    lesson: Place | None = None
    topic: Place | None = None
    total: Place | None = None
    correct: Place | None = None
    wrong: Place | None = None
    blank: Place | None = None
    lessons: list[LessonColumns] = Field([], max_length=30)

    @model_validator(mode="after")
    def complete(self):
        rows = (self.lesson, self.topic, self.correct, self.wrong)
        if self.above and not self.line:
            raise ValueError("Ders adları başlık satırının üstünde olmalı.")
        if self.lessons:
            if any(place is not None for place in (*rows, self.total, self.blank)):
                raise ValueError("Dosya düzenini yeniden seçin.")
            if any((lesson.blank is None) == (lesson.questions is None) for lesson in self.lessons):
                raise ValueError("Her ders için boş sütununu veya soru sayısını verin.")
            if len({lesson.name.casefold() for lesson in self.lessons}) != len(self.lessons):
                raise ValueError("Aynı ders iki kez yazılamaz.")
        elif None in rows or self.total is None and self.blank is None:
            raise ValueError("Ders, konu, doğru ve yanlış ile soru sayısı veya boş sütununu seçin.")
        used = [place for place in (self.student, self.number, *rows, self.total, self.blank, *(
            place for lesson in self.lessons for place in (lesson.correct, lesson.wrong, lesson.blank, lesson.net))) if place is not None]
        if len(set(used)) != len(used):
            raise ValueError("Bir sütun iki ayrı bilgi için seçilemez.")
        return self


class LayoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    plan: Plan


class LessonGuess(BaseModel):
    name: str
    correct: int | None = None
    wrong: int | None = None
    blank: int | None = None
    questions: int | None = None
    net: int | None = None


class Guess(BaseModel):
    """What the titles seem to mean. It may be incomplete, the person who uploads completes it."""
    line: int
    above: bool
    student: int | None = None
    number: int | None = None
    lesson: int | None = None
    topic: int | None = None
    total: int | None = None
    correct: int | None = None
    wrong: int | None = None
    blank: int | None = None
    lessons: list[LessonGuess] = []


class Columns(BaseModel):
    rows: list[list[str]]  # The first rows of the file.
    titles: list[str]
    guess: Guess
    name: str | None  # When this layout was saved before.


class LayoutOut(BaseModel):
    id: UUID
    name: str
    lessons: int  # Lessons side by side. Zero when each row holds one topic.
    actor: str
    updated_at: Timestamp
    removable: bool  # By the one who saved it and by a manager.

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

Branch = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class ScopeInput(BaseModel):
    everyone: bool = False      # Diğer seçimleri kapsar.
    classroom_ids: set[UUID] = Field(default_factory=set, max_length=200)
    class_branches: set[Branch] = Field(default_factory=set, max_length=200)
    student_ids: set[UUID] = Field(default_factory=set, max_length=500)


class ScopeOut(BaseModel):
    everyone: bool
    classroom_ids: list[UUID]
    class_branches: list[str]
    student_ids: list[UUID]
    lessons: list[str]          # Ders programından gelen sınıflar. Buradan değiştirilmez.


class ScopeSummary(BaseModel):
    everyone: bool
    students: int

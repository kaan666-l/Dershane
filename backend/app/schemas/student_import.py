from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


NUMBER = r"^[^\W_][\w./-]*$"


class ImportRow(BaseModel):
    """new, similar: can be added, similar only when the manager says so. number: registered, only the number will be added.
    known: already registered. conflict: clashes with a record. invalid: the row itself is wrong."""
    line: int
    status: Literal["new", "similar", "number", "known", "conflict", "invalid"]
    reason: str | None
    number: str
    name: str
    email: str
    grade: str
    parent: str
    parent_email: str
    parent_known: bool  # Dosyadaki veli kurumda kayıtlı, yeni hesap açılmaz.


class ImportPreview(BaseModel):
    digest: str
    rows: list[ImportRow]
    new_grades: list[str]  # Kurumda daha önce hiç kullanılmamış sınıf adları. Çoğu zaman yazım hatasıdır.


class ImportApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str
    include: set[int] = Field(default_factory=set, max_length=500)  # Başka bir öğrenci olduğu onaylanan benzer adlı satırlar.
    parents: bool = False  # Velilerin kimliği ve bağı kontrol edildi, hesapları açılsın.
    payers: bool = False  # Veliler sözleşme ve taksitleri de görsün.


class ImportResult(BaseModel):
    created: int


class StudentNumber(BaseModel):
    """Boşsa numara silinir."""
    number: str | None = Field(None, max_length=20, pattern=NUMBER)

from datetime import date, datetime, time
from secrets import token_hex
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from ..core.audit import NOTICE
from ..core.config import APP_TZ
from ..models import Tenant


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Identity(SettingsInput):
    name: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    search_visible: bool
    phone: str = Field("", max_length=30, pattern=r"^[0-9+() .-]*$")
    address: str = Field("", max_length=500)
    contact: EmailStr | None = None
    term: str = Field("", pattern=r"^(?:20\d\d-20\d\d)?$")
    support: str = Field("", max_length=100)  # Uygulama açılmadığında personelin arayacağı kişi.
    support_phone: str = Field("", max_length=30, pattern=r"^[0-9+() .-]*$")

    @field_validator("term")
    @classmethod
    def academic_year(cls, value):
        if value and int(value[5:]) != int(value[:4]) + 1:
            raise ValueError("Dönem birbirini izleyen iki yıl olmalı.")
        return value

    @model_validator(mode="after")
    def reachable(self):
        if bool(self.support) != bool(self.support_phone):
            raise ValueError("Destek sorumlusunun adını ve telefonunu birlikte yazın.")
        return self


class Events(SettingsInput):
    absence: bool = True
    homework: bool = True
    missing: bool = True
    submission: bool = True
    session: bool = True
    schedule: bool = True
    risk: bool = True


class Rules(SettingsInput):
    minutes: int = Field(45, ge=30, le=120)
    weekly: int = Field(10, ge=1, le=50)
    cancellation: int = Field(2, ge=0, le=168)
    offer: int = Field(12, ge=1, le=72)  # Hours for which a free study hour is kept for the first one in its line.
    absences: int = Field(3, ge=1, le=100)
    divisor: Literal[3, 4] = 4
    high: int = Field(15, ge=1, le=100)
    critical: int = Field(25, ge=1, le=100)

    @model_validator(mode="after")
    def levels(self):
        if self.critical < self.high:
            raise ValueError("Kritik oran yüksek uyarı oranından küçük olamaz.")
        return self


class Hours(SettingsInput):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    start: str = "00:00"
    end: str = "23:59"

    @model_validator(mode="after")
    def ordered(self):
        if len(set(self.days)) != len(self.days) or self.start >= self.end:
            raise ValueError("Çalışma günlerini ve saatlerini kontrol edin.")
        for value in (self.start, self.end):
            if time.fromisoformat(value).strftime("%H:%M") != value:
                raise ValueError("Geçerli bir saat girin.")
        return self


class Policy(SettingsInput):
    notice: str = Field(NOTICE, min_length=10, max_length=10000)
    label: str = Field("v1.0", pattern=r"^v[0-9]{1,5}\.[0-9]{1,5}$")
    effective: date = Field(default_factory=lambda: datetime.now(APP_TZ).date())
    retention: str = Field("", max_length=500)


class Finance(SettingsInput):
    title: str = Field("", max_length=200)
    office: str = Field("", max_length=100)
    tax_number: str = Field("", pattern=r"^(?:\d{10,11})?$")
    iban: str = Field("", pattern=r"^(?:TR[0-9]{24})?$")
    billing_address: str = Field("", max_length=500)
    reminder_days: int = Field(3, ge=0, le=30)

    @field_validator("iban", mode="before")
    @classmethod
    def normalize(cls, value):
        return value.replace(" ", "").upper() if isinstance(value, str) else value


class Security(SettingsInput):
    second_step: bool = False  # Müdür hesaplarında iki adımlı doğrulama zorunlu.


class DataRule(SettingsInput):
    """The institution's decision for one kind of data in core/data_inventory.py."""
    basis: Literal["contract", "law", "interest", "claim", "consent"] | None = None
    years: int | None = Field(None, ge=0, le=100)


class DataRules(SettingsInput):
    identity: DataRule = DataRule()
    family: DataRule = DataRule()
    lessons: DataRule = DataRule()
    education: DataRule = DataRule()
    staff: DataRule = DataRule()
    money: DataRule = DataRule()
    messages: DataRule = DataRule()
    security: DataRule = DataRule()
    candidates: DataRule = DataRule()
    papers: DataRule = DataRule()


class DataRecord(SettingsInput):
    """Who is responsible, and the written assessments about transfers abroad and the public register."""
    officer: str = Field("", max_length=100)
    rules: DataRules = DataRules()
    push: Literal["unused", "contract"] | None = None
    mail: Literal["domestic", "contract"] | None = None
    storage: Literal["domestic", "contract"] | None = None
    verbis: Literal["registered", "exempt"] | None = None
    assessed: date | None = None
    note: str = Field("", max_length=1000)


class Step(SettingsInput):
    title: str = Field(min_length=3, max_length=200)
    source: str = Field("", max_length=200)
    official: bool = False  # Kurumda yapılmakla bitmez, resmî sisteme de girilir.


class Enrolment(SettingsInput):
    """What the institution does when a student joins or leaves. It depends on the kind of institution in its licence."""
    kind: Literal["course", "various", "driving", "rehabilitation", "social", "school"] | None = None
    join: list[Step] = Field(default_factory=list, max_length=30)
    leave: list[Step] = Field(default_factory=list, max_length=30)
    reviewed_by: str = Field("", max_length=100)
    reviewed_on: date | None = None

    @model_validator(mode="after")
    def reviewed(self):
        if bool(self.reviewed_by) != bool(self.reviewed_on):
            raise ValueError("İnceleyen kişinin adını ve inceleme gününü birlikte yazın.")
        if self.reviewed_on and self.reviewed_on > datetime.now(APP_TZ).date():
            raise ValueError("İnceleme günü bugünden sonra olamaz.")
        return self

    def same_lists(self, other):
        return (self.kind, self.join, self.leave) == (other.kind, other.join, other.leave)


class PaperKind(SettingsInput):
    key: str = Field(default_factory=lambda: token_hex(4), pattern="^[0-9a-f]{8}$")  # Stays the same when the name changes.
    title: str = Field(min_length=3, max_length=100)
    yearly: bool = False  # Asked for again in every term.


class Papers(SettingsInput):
    """What every student has to hand in."""
    term: str = Field("", max_length=20)
    kinds: list[PaperKind] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def clear(self):
        if any(kind.yearly for kind in self.kinds) and not self.term:
            raise ValueError("Her dönem istenen belge için dönemin adını yazın.")
        if len({kind.key for kind in self.kinds}) < len(self.kinds) or len({kind.title.casefold() for kind in self.kinds}) < len(self.kinds):
            raise ValueError("Aynı belge listede iki kez yazılmış.")
        return self


class SettingsChange(SettingsInput):
    identity: Identity | None = None
    rules: Rules | None = None
    hours: Hours | None = None
    privacy: Policy | None = None
    finance: Finance | None = None
    security: Security | None = None
    data: DataRecord | None = None
    enrolment: Enrolment | None = None
    papers: Papers | None = None


async def preferences(db, tenant_id):
    tenant = await db.get(Tenant, tenant_id)
    return tenant.preferences if tenant else {}


def current_policy(prefs):
    today = datetime.now(APP_TZ).date().isoformat()
    return next((p for p in reversed(prefs.get("policies", [])) if p["effective"] <= today), None)

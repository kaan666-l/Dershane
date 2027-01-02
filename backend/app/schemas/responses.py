"""Shared response bodies and their OpenAPI entries. Nothing here changes what an endpoint sends."""
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, PlainSerializer, WithJsonSchema

# Pydantic would shorten a UTC offset to "Z". Existing clients of these endpoints receive "+00:00".
Timestamp = Annotated[
    datetime, PlainSerializer(lambda value: value.isoformat(), return_type=str),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]

CSV = "text/csv"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"


class Message(BaseModel):
    message: str


class StatusMessage(BaseModel):
    status: str
    message: str


class Problem(BaseModel):
    detail: str


class InvalidField(BaseModel):
    type: str
    loc: list[str | int]
    msg: str


class InvalidRequest(BaseModel):
    """A list names the invalid fields. A text explains a rule that the whole request breaks."""
    detail: list[InvalidField] | str


def errors(*codes):
    """Entries for `responses`. Without 422 here FastAPI documents its own field list."""
    return {code: {"model": InvalidRequest if code == 422 else Problem} for code in codes}


def download(*media_types):
    """Entry for `responses` of an endpoint that returns the file itself."""
    return {200: {"content": {kind: {"schema": {"type": "string", "format": "binary"}} for kind in media_types}}}

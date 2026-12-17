"""Request shapes of the patients API (F-06-T1). Search and duplicate-check text travel in these
bodies, never in a URL (tech spec #44 §Security)."""

import unicodedata
from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models.base import NAME_LEN
from app.modules.patients.rules import MAX_AGE

# Technical guards on the size of one request, not business values.
MAX_SEARCH_LEN = 100
MAX_PHONE_LEN = 30
MAX_PAGE = 100_000


def _no_control_characters(value: str | None) -> str | None:
    """Refuse NUL and the other control characters before any query runs (review #45 F1): the
    database refuses NUL, and the message never repeats the value."""
    if value is not None and any(unicodedata.category(ch) == "Cc" for ch in value):
        raise ValueError("Remove the control characters from this field.")
    return value


PlainText = Annotated[str, AfterValidator(_no_control_characters)]


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: PlainText = Field(default="", max_length=MAX_SEARCH_LEN)
    filter: Literal["all", "new_30_days", "closed"] = "all"
    page: int = Field(default=1, ge=1, le=MAX_PAGE)


class DuplicatesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: PlainText | None = Field(default=None, max_length=MAX_PHONE_LEN)
    full_name: PlainText | None = Field(default=None, max_length=NAME_LEN)
    date_of_birth: date | None = None
    age: int | None = Field(default=None, ge=0, le=MAX_AGE)
    exclude_patient_id: int | None = None

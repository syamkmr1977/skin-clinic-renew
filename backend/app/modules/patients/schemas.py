"""Request shapes of the patients API (F-06-T1). Search and duplicate-check text travel in these
bodies, never in a URL (tech spec #44 §Security)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.base import NAME_LEN
from app.modules.patients.rules import MAX_AGE

# Technical guards on the size of one request, not business values.
MAX_SEARCH_LEN = 100
MAX_PHONE_LEN = 30
MAX_PAGE = 100_000


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=MAX_SEARCH_LEN)
    filter: Literal["all", "new_30_days", "closed"] = "all"
    page: int = Field(default=1, ge=1, le=MAX_PAGE)


class DuplicatesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile: str | None = Field(default=None, max_length=MAX_PHONE_LEN)
    full_name: str | None = Field(default=None, max_length=NAME_LEN)
    date_of_birth: date | None = None
    age: int | None = Field(default=None, ge=0, le=MAX_AGE)
    exclude_patient_id: int | None = None

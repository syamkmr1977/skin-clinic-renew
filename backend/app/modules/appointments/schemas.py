"""Request shapes of the appointments API (F-08-T1: holidays and leave). Free text refuses control
characters with 422 naming the field, as the patients API does (review #45 F1). Required values and
the date and time rules are checked by the service, so the message names the field."""

from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field

from app.core.ids import MAX_ID, MIN_ID
from app.models.base import NAME_LEN
from app.modules.appointments.models import REASON_LEN
from app.modules.patients.schemas import PlainText


class HolidayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    holiday_date: date | None = None
    name: PlainText | None = Field(default=None, max_length=NAME_LEN)


class HolidayEditIn(HolidayIn):
    """Only the fields sent change; ``version`` is the copy the screen loaded (inv#11)."""

    version: int | None = None


class LeaveIn(BaseModel):
    """Whole days from ``date_from`` to ``date_to`` (default: the one day), or, with both times,
    part of one day."""

    model_config = ConfigDict(extra="forbid")

    doctor_id: int | None = Field(default=None, ge=MIN_ID, le=MAX_ID)
    date_from: date | None = None
    date_to: date | None = None
    from_time: time | None = None
    to_time: time | None = None
    reason: PlainText | None = Field(default=None, max_length=REASON_LEN)


class LeaveEditIn(LeaveIn):
    version: int | None = None


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = None

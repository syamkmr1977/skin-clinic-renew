"""Journey sessions (F-10-T3; STUB until the implementation commit)."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.request_context import Actor
from app.modules.appointments.models import Appointment
from app.modules.journeys import rules
from app.modules.journeys.models import TreatmentJourney
from app.modules.journeys.schemas import RecordSessionIn, UndoSessionIn, VersionIn


def _stub() -> AppError:
    return AppError("Not built yet.", code="not_built", status_code=501)


def on_arrival(db: Session, actor: Actor, appointment: Appointment) -> None:
    return None  # STUB(F-10-T3)


def journey_progress(db: Session, row: TreatmentJourney) -> rules.Progress:
    return rules.Progress(0, 0, row.planned_sessions, None, None, None)  # STUB(F-10-T3)


def complete(db: Session, actor: Actor, journey_id: int, session_id: int, body: VersionIn) -> dict[str, Any]:
    raise _stub()


def record(db: Session, actor: Actor, journey_id: int, body: RecordSessionIn) -> dict[str, Any]:
    raise _stub()


def undo(db: Session, actor: Actor, journey_id: int, session_id: int, body: UndoSessionIn) -> dict[str, Any]:
    raise _stub()

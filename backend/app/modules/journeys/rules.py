"""Journey rules without a database (F-10-T1; PRD #62 req. 2, 3, 3a, 6, 21; tech spec #62 §Architecture,
statuses and moves; inv#9). STUB: filled by F-10-T1."""

from dataclasses import dataclass
from datetime import date

ACTIVE = "active"
ON_HOLD = "on_hold"
COMPLETED = "completed"
DISCONTINUED = "discontinued"
STATUSES = (ACTIVE, ON_HOLD, COMPLETED, DISCONTINUED)
OPEN = (ACTIVE, ON_HOLD)
CLOSED = (COMPLETED, DISCONTINUED)
STATUS_LABELS: dict[str, str] = {}

PATIENT = "patient"
CONSULTATION = "consultation"
ORIGINS = (PATIENT, CONSULTATION)

NOTE_KINDS = ("note", "outcome", "reopen", "session_undo")
EVENT_KINDS = (
    "started", "edited", "held", "resumed", "completed", "discontinued", "reopened", "note_added",
    "session_attended", "session_completed", "session_undone",
)  # fmt: skip
SESSION_STATUSES = ("attended", "completed", "undone")
SESSION_SOURCES = ("appointment", "manual")

PLANNED_MAX = 999
NOTE_MAX = 2000
REASON_MAX = 500


@dataclass(frozen=True)
class Move:
    action: str
    sources: tuple[str, ...]
    to: str
    permission: str
    event: str
    text_field: str | None


MOVES: dict[str, Move] = {}


def move_for(status: str, action: str) -> Move | None:
    return None


def moves_between(from_status: str, to_status: str) -> tuple[Move, ...]:
    return ()


def status_rank(status: str) -> int:
    return 0


def editable(status: str) -> bool:
    return False


def start_date_ok(start: date, today: date, max_days: int) -> bool:
    return False


def treatment_required(setting_on: bool, treatment_id: int | None) -> bool:
    return False


def planned_sessions_ok(value: int | None) -> bool:
    return False

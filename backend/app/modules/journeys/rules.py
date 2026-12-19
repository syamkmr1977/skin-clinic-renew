"""Journey rules without a database (F-10-T1; PRD #62 req. 2, 3, 3a, 6, 21; tech spec #62 §Architecture,
statuses and moves; inv#9). One authority each, unit-tested directly (tests/test_journey_rules.py):

- the four statuses, their labels and their display order;
- ``MOVES``: the allowed status moves, the permission each needs, the event it writes and the text it
  requires (outcome notes to close, a reason to reopen). Completed and Discontinued reach Active only
  by reopen; any other move is refused;
- the start-date bound (``journeys.max_future_start_days`` days after the branch's today at most; no
  lower bound), the treatment-required rule (``journeys.require_treatment``) and the planned-sessions
  bound (empty, or 1 to ``PLANNED_MAX``, a technical cap against typing errors).
"""

from dataclasses import dataclass
from datetime import date, timedelta

ACTIVE = "active"
ON_HOLD = "on_hold"
COMPLETED = "completed"
DISCONTINUED = "discontinued"
STATUSES = (ACTIVE, ON_HOLD, COMPLETED, DISCONTINUED)  # also the display order
OPEN = (ACTIVE, ON_HOLD)
CLOSED = (COMPLETED, DISCONTINUED)
STATUS_LABELS: dict[str, str] = {
    ACTIVE: "Active",
    ON_HOLD: "On hold",
    COMPLETED: "Completed",
    DISCONTINUED: "Discontinued",
}

# Where a journey was started: from the patient (F-10) or from the consultation (F-09).
PATIENT = "patient"
CONSULTATION = "consultation"
ORIGINS = (PATIENT, CONSULTATION)

NOTE = "note"
OUTCOME = "outcome"
REOPEN = "reopen"
SESSION_UNDO = "session_undo"
NOTE_KINDS = (NOTE, OUTCOME, REOPEN, SESSION_UNDO)
EVENT_KINDS = (
    "started", "edited", "held", "resumed", "completed", "discontinued", "reopened", "note_added",
    "session_attended", "session_completed", "session_undone",
)  # fmt: skip
SESSION_STATUSES = ("attended", "completed", "undone")
SESSION_SOURCES = ("appointment", "manual")

PLANNED_MAX = 999  # a technical cap against typing errors, not a business limit
NOTE_MAX = 2000  # a note and outcome notes
REASON_MAX = 500  # a reopen or undo reason


@dataclass(frozen=True)
class Move:
    """One status action: the statuses it starts from, the status it reaches, the permission it
    needs, the event it writes and the request field that must carry text (or none)."""

    action: str
    sources: tuple[str, ...]
    to: str
    permission: str
    event: str
    text_field: str | None


MOVES: dict[str, Move] = {
    m.action: m
    for m in (
        Move("hold", (ACTIVE,), ON_HOLD, "journeys.edit", "held", None),
        Move("resume", (ON_HOLD,), ACTIVE, "journeys.edit", "resumed", None),
        Move("complete", OPEN, COMPLETED, "journeys.close", "completed", "notes"),
        Move("discontinue", OPEN, DISCONTINUED, "journeys.cancel", "discontinued", "notes"),
        Move("reopen", CLOSED, ACTIVE, "journeys.reopen", "reopened", "reason"),
    )
}


def move_for(status: str, action: str) -> Move | None:
    """The move ``action`` makes from ``status``, or None when it is not allowed."""
    move = MOVES.get(action)
    return move if move is not None and status in move.sources else None


def moves_between(from_status: str, to_status: str) -> tuple[Move, ...]:
    """Every action that moves a journey from ``from_status`` to ``to_status``."""
    return tuple(m for m in MOVES.values() if from_status in m.sources and m.to == to_status)


def status_rank(status: str) -> int:
    """Display order: Active, On hold, Completed, Discontinued (cards and lists)."""
    return STATUSES.index(status) if status in STATUSES else len(STATUSES)


def editable(status: str) -> bool:
    """Only an Active or On hold journey is edited or takes a note."""
    return status in OPEN


def start_date_ok(start: date, today: date, max_days: int) -> bool:
    """A start date may be in the past without a bound, and at most ``max_days`` after ``today``."""
    return start <= today + timedelta(days=max_days)


def treatment_required(setting_on: bool, treatment_id: int | None) -> bool:
    """True when the treatment is missing while ``journeys.require_treatment`` is on."""
    return setting_on and treatment_id is None


def planned_sessions_ok(value: int | None) -> bool:
    return value is None or 1 <= value <= PLANNED_MAX

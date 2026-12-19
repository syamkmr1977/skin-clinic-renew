"""Journey reads (F-10-T4; PRD #62 req. 9, 13, 14, 23; tech spec #62 §Architecture lists, timeline, §Contracts).

STUB (F-10-T4): the answers are empty until the reads are built.
"""

from typing import Any

from sqlalchemy.orm import Session

from app.core.request_context import Actor
from app.modules.journeys.schemas import SearchIn


def labels(db: Session, journey_ids: set[int]) -> dict[int, str]:
    return {}


def options(db: Session, actor: Actor) -> dict[str, Any]:
    return {}


def patient_cards(db: Session, actor: Actor, patient_id: int) -> dict[str, Any]:
    return {}


def active_for_booking(db: Session, actor: Actor, patient_id: int, branch_id: int | None) -> dict[str, Any]:
    return {}


def search(db: Session, actor: Actor, body: SearchIn) -> dict[str, Any]:
    return {}


def detail(db: Session, actor: Actor, journey_id: int) -> dict[str, Any]:
    return {}


def timeline(db: Session, actor: Actor, journey_id: int, page: int) -> dict[str, Any]:
    return {}


def session_list(db: Session, actor: Actor, journey_id: int) -> dict[str, Any]:
    return {}

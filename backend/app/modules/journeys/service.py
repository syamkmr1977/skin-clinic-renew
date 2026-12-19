"""Journey writes (F-10-T1). STUB: filled by F-10-T1."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.request_context import Actor
from app.modules.journeys.schemas import CloseIn, EditIn, NoteIn, ReopenIn, StartIn, VersionIn


def start(db: Session, actor: Actor, body: StartIn, *, origin: str = "patient") -> dict[str, Any]:
    raise NotImplementedError


def edit(db: Session, actor: Actor, journey_id: int, body: EditIn) -> dict[str, Any]:
    raise NotImplementedError


def change_status(
    db: Session, actor: Actor, journey_id: int, action: str, body: VersionIn | CloseIn | ReopenIn
) -> dict[str, Any]:
    raise NotImplementedError


def add_note(db: Session, actor: Actor, journey_id: int, body: NoteIn) -> dict[str, Any]:
    raise NotImplementedError

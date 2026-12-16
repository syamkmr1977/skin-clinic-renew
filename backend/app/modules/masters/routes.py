"""Admin › Masters API (F-04-T1; PRD #25 req. 1 and 11; tech spec #25 §Contracts, API).

Every route declares ``require_any("masters.view", "masters.pharmacy.manage")`` (inv#3); the service
then checks the master's own read or write rule. There is no DELETE route: master values are
deactivated, never deleted (inv#5). Creates take an ``Idempotency-Key``; edits and status changes
send the ``version`` they loaded (inv#11).
"""

from typing import Any

from fastapi import APIRouter, Body, Depends, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.idempotency import HEADER, run_once
from app.core.permissions import require_any
from app.core.request_context import Actor
from app.modules.masters import service
from app.modules.masters.catalogue import PHARMACY, VIEW

router = APIRouter(prefix="/admin/masters", tags=["admin"])

MAX_PAGE = 200


def _access() -> Any:
    return require_any(VIEW, PHARMACY)


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = None


@router.get("")
def list_masters(actor: Actor = _access(), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return service.list_masters(db, actor)


@router.get("/{master}")
def list_rows(
    master: str,
    q: str | None = Query(default=None, max_length=100),
    status: str = "all",
    limit: int = Query(default=50, ge=1, le=MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = _access(),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.list_rows(db, actor, master, q=q, status=status, limit=limit, offset=offset)


@router.post("/{master}", status_code=201)
def create_row(
    master: str,
    body: dict[str, Any] = Body(...),
    idempotency_key: str | None = Header(default=None, alias=HEADER),
    actor: Actor = _access(),
    db: Session = Depends(get_db),
) -> JSONResponse:
    return run_once(
        db, actor, idempotency_key, f"POST /admin/masters/{master}", body,
        lambda: service.create(db, actor, master, body),
    )  # fmt: skip


@router.get("/{master}/{record_id}")
def get_row(
    master: str, record_id: int, actor: Actor = _access(), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.get_row(db, actor, master, record_id)


@router.patch("/{master}/{record_id}")
def update_row(
    master: str,
    record_id: int,
    body: dict[str, Any] = Body(...),
    actor: Actor = _access(),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.update(db, actor, master, record_id, body)
    db.commit()
    return row


@router.post("/{master}/{record_id}/deactivate")
def deactivate_row(
    master: str, record_id: int, body: StatusChange, actor: Actor = _access(), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.set_active(db, actor, master, record_id, version=body.version, active=False)
    db.commit()
    return row


@router.post("/{master}/{record_id}/reactivate")
def reactivate_row(
    master: str, record_id: int, body: StatusChange, actor: Actor = _access(), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = service.set_active(db, actor, master, record_id, version=body.version, active=True)
    db.commit()
    return row

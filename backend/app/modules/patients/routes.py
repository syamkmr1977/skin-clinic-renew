"""Patients API: search, the duplicate check and the read side (F-06-T1; tech spec #44 §Contracts,
routes).

Every route declares one access rule (inv#3): ``patients.view`` to search and read,
``patients.manage`` for the duplicate check that runs while registering. A patient, visit or
document of another organisation, branch or an outside location answers 404 (inv#2). Search text
and the duplicate-check values travel in POST bodies, never in URLs, so names and mobiles do not
reach the access logs.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.permissions import require
from app.core.request_context import Actor
from app.modules.patients import service
from app.modules.patients.schemas import MAX_PAGE, DuplicatesIn, SearchIn

router = APIRouter(tags=["patients"])
API_PREFIX = "/api/v1"
VIEW = "patients.view"
MANAGE = "patients.manage"


class LinkOut(BaseModel):
    url: str
    expires_in: int


@router.get("/reception/options")
def registration_options(actor: Actor = require(VIEW), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.options(db, actor)


@router.post("/patients/search")
def search(body: SearchIn, actor: Actor = require(VIEW), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.search(db, actor, q=body.q, filter=body.filter, page=body.page)


@router.post("/patients/duplicates")
def duplicates(
    body: DuplicatesIn, actor: Actor = require(MANAGE), db: Session = Depends(get_db)
) -> dict[str, Any]:
    born, estimated = service.birth_from_input(db, actor, date_of_birth=body.date_of_birth, age=body.age)
    items = service.find_possible_duplicates(
        db, actor, mobile=body.mobile, full_name=body.full_name, date_of_birth=born,
        dob_is_estimated=estimated, exclude_id=body.exclude_patient_id,
    )  # fmt: skip
    return {"items": items}


@router.get("/patients/{patient_id}")
def details(patient_id: int, actor: Actor = require(VIEW), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.details(db, actor, patient_id)


@router.get("/patients/{patient_id}/visits")
def visits(
    patient_id: int,
    page: int = Query(default=1, ge=1, le=MAX_PAGE),
    actor: Actor = require(VIEW),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.visits(db, actor, patient_id, page=page)


@router.get("/patients/{patient_id}/documents/{document_id}/link", response_model=LinkOut)
def document_link(
    patient_id: int, document_id: int, actor: Actor = require(VIEW), db: Session = Depends(get_db)
) -> LinkOut:
    link = service.document_link(db, actor, patient_id, document_id, api_prefix=API_PREFIX)
    return LinkOut(url=link.url, expires_in=link.expires_in)

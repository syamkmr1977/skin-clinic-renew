"""Admin endpoints for branches, outside locations and departments (F-02-T01).

Reads need ``admin.branches.view``; changes need ``admin.branches.manage``. Creates take an
``Idempotency-Key`` header (``run_once``); edits send the ``version`` they loaded.
"""

from collections.abc import Sequence

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.idempotency import HEADER, run_once
from app.core.permissions import require
from app.core.request_context import Actor
from app.modules.org import service
from app.modules.org.models import Branch, Department
from app.modules.org.schemas import (
    BranchCreate,
    BranchOptionsOut,
    BranchOut,
    BranchUpdate,
    DepartmentCreate,
    DepartmentOut,
    DepartmentUpdate,
)

router = APIRouter(prefix="/admin", tags=["admin"])

VIEW = "admin.branches.view"
MANAGE = "admin.branches.manage"


@router.get("/branches", response_model=list[BranchOut])
def list_branches(actor: Actor = require(VIEW), db: Session = Depends(get_db)) -> Sequence[Branch]:
    return service.list_branches(db, actor)


# Declared before /branches/{branch_id} so "options" is not read as an id.
@router.get("/branches/options", response_model=BranchOptionsOut)
def branch_options(actor: Actor = require(VIEW)) -> BranchOptionsOut:
    return BranchOptionsOut(
        kinds=service.allowed_kinds(actor), outside_enabled=service.outside_enabled(actor)
    )


@router.post("/branches", status_code=201, response_model=BranchOut)
def create_branch(
    body: BranchCreate,
    idempotency_key: str | None = Header(default=None, alias=HEADER),
    actor: Actor = require(MANAGE),
    db: Session = Depends(get_db),
) -> JSONResponse:
    return run_once(
        db, actor, idempotency_key, "POST /admin/branches", body.model_dump(mode="json"),
        lambda: BranchOut.model_validate(service.create_branch(db, actor, body)),
    )  # fmt: skip


@router.get("/branches/{branch_id}", response_model=BranchOut)
def get_branch(branch_id: int, actor: Actor = require(VIEW), db: Session = Depends(get_db)) -> Branch:
    return service.get_branch(db, actor, branch_id)


@router.patch("/branches/{branch_id}", response_model=BranchOut)
def update_branch(
    branch_id: int, body: BranchUpdate, actor: Actor = require(MANAGE), db: Session = Depends(get_db)
) -> Branch:
    branch = service.update_branch(db, actor, branch_id, body)
    db.commit()
    return branch


@router.get("/branches/{branch_id}/departments", response_model=list[DepartmentOut])
def list_departments(
    branch_id: int, actor: Actor = require(VIEW), db: Session = Depends(get_db)
) -> Sequence[Department]:
    return service.list_departments(db, actor, branch_id)


@router.post("/branches/{branch_id}/departments", status_code=201, response_model=DepartmentOut)
def create_department(
    branch_id: int,
    body: DepartmentCreate,
    idempotency_key: str | None = Header(default=None, alias=HEADER),
    actor: Actor = require(MANAGE),
    db: Session = Depends(get_db),
) -> JSONResponse:
    return run_once(
        db, actor, idempotency_key, f"POST /admin/branches/{branch_id}/departments",
        body.model_dump(mode="json"),
        lambda: DepartmentOut.model_validate(service.create_department(db, actor, branch_id, body)),
    )  # fmt: skip


@router.patch("/departments/{department_id}", response_model=DepartmentOut)
def update_department(
    department_id: int, body: DepartmentUpdate, actor: Actor = require(MANAGE), db: Session = Depends(get_db)
) -> Department:
    department = service.update_department(db, actor, department_id, body)
    db.commit()
    return department

"""Branches, outside locations and departments (F-02-T01; REQ-ACC-001, REQ-LOC-007; PRD req. 1-3, 15).

- Every read goes through ``scoped`` / ``ensure_visible``: another organisation's ids, and for a
  user without "all branches" another branch's ids, answer 404 (inv#2).
- Branches and departments are deactivated (``is_active``), never deleted (inv#5).
- Edits carry the ``version`` the screen loaded (inv#11); audit rows are written by the session
  hook (inv#6).
- ``outside_location`` is accepted only while the setting ``locations.outside_enabled`` is on.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.core.request_context import Actor
from app.core.scoping import ensure_visible, scoped
from app.core.settings_stub import get_setting
from app.core.versioning import check_version
from app.modules.org.models import BRANCH_KINDS, Branch, Department
from app.modules.org.schemas import BranchCreate, BranchUpdate, DepartmentCreate, DepartmentUpdate

OUTSIDE_LOCATION = "outside_location"


def outside_enabled(actor: Actor) -> bool:
    return bool(get_setting("locations.outside_enabled", organisation_id=actor.organisation_id))


def allowed_kinds(actor: Actor) -> list[str]:
    enabled = outside_enabled(actor)
    return [kind for kind in BRANCH_KINDS if kind != OUTSIDE_LOCATION or enabled]


def _check_kind(actor: Actor, kind: str, current: str | None = None) -> None:
    if kind != current and kind not in allowed_kinds(actor):
        raise AppError(
            "Outside locations are switched off in settings.",
            code="outside_locations_disabled",
            status_code=422,
            field="kind",
        )


def _duplicate_code() -> Conflict:
    return Conflict("This code is already in use.", code="duplicate_code", field="code")


def _apply(record: Any, changes: dict[str, Any]) -> None:
    for name, value in changes.items():
        setattr(record, name, value)


# --- Branches -----------------------------------------------------------------------------------


def _branch_query(actor: Actor) -> Select[Branch]:
    query = scoped(select(Branch), Branch, actor)
    if not actor.all_branches:
        query = query.where(Branch.id.in_(actor.branch_ids))
    return query


def list_branches(db: Session, actor: Actor) -> Sequence[Branch]:
    return db.scalars(_branch_query(actor).order_by(Branch.code)).all()


def get_branch(db: Session, actor: Actor, branch_id: int) -> Branch:
    branch = db.scalar(_branch_query(actor).where(Branch.id == branch_id))
    if branch is None or not actor.can_see_branch(branch.id):
        raise NotFound("Record not found.")
    ensure_visible(branch, actor)
    return branch


def _branch_code_taken(db: Session, actor: Actor, code: str, exclude_id: int | None = None) -> bool:
    query = select(Branch.id).where(
        Branch.organisation_id == actor.organisation_id, func.lower(Branch.code) == code.lower()
    )
    if exclude_id is not None:
        query = query.where(Branch.id != exclude_id)
    return db.scalar(query) is not None


def create_branch(db: Session, actor: Actor, data: BranchCreate) -> Branch:
    _check_kind(actor, data.kind)
    if _branch_code_taken(db, actor, data.code):
        raise _duplicate_code()
    branch = Branch(organisation_id=actor.organisation_id, is_active=True, **data.model_dump())
    db.add(branch)
    db.flush()
    db.refresh(branch)
    return branch


def update_branch(db: Session, actor: Actor, branch_id: int, data: BranchUpdate) -> Branch:
    branch = get_branch(db, actor, branch_id)
    check_version(branch, data.version)
    changes = data.model_dump(exclude_unset=True, exclude={"version"})
    if "kind" in changes:
        _check_kind(actor, changes["kind"], current=branch.kind)
    if "code" in changes and _branch_code_taken(db, actor, changes["code"], exclude_id=branch.id):
        raise _duplicate_code()
    _apply(branch, changes)
    db.flush()
    return branch


# --- Departments --------------------------------------------------------------------------------


def list_departments(db: Session, actor: Actor, branch_id: int) -> Sequence[Department]:
    branch = get_branch(db, actor, branch_id)
    query = scoped(select(Department), Department, actor, branch_id=branch.id)
    return db.scalars(query.order_by(Department.code)).all()


def get_department(db: Session, actor: Actor, department_id: int) -> Department:
    query = scoped(select(Department).where(Department.id == department_id), Department, actor)
    department = db.scalar(query)
    if department is None:
        raise NotFound("Record not found.")
    ensure_visible(department, actor)
    return department


def _department_code_taken(db: Session, branch_id: int, code: str, exclude_id: int | None = None) -> bool:
    query = select(Department.id).where(
        Department.branch_id == branch_id, func.lower(Department.code) == code.lower()
    )
    if exclude_id is not None:
        query = query.where(Department.id != exclude_id)
    return db.scalar(query) is not None


def create_department(db: Session, actor: Actor, branch_id: int, data: DepartmentCreate) -> Department:
    branch = get_branch(db, actor, branch_id)
    if _department_code_taken(db, branch.id, data.code):
        raise _duplicate_code()
    department = Department(
        organisation_id=branch.organisation_id, branch_id=branch.id, is_active=True, **data.model_dump()
    )
    db.add(department)
    db.flush()
    db.refresh(department)
    return department


def update_department(db: Session, actor: Actor, department_id: int, data: DepartmentUpdate) -> Department:
    department = get_department(db, actor, department_id)
    check_version(department, data.version)
    changes = data.model_dump(exclude_unset=True, exclude={"version"})
    if "code" in changes and _department_code_taken(
        db, department.branch_id, changes["code"], exclude_id=department.id
    ):
        raise _duplicate_code()
    _apply(department, changes)
    db.flush()
    return department

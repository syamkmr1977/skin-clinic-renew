"""Admin › Settings API (F-03-T01; REQ-SET-001 to REQ-SET-003; tech spec #19 Contracts).

Reads need ``admin.settings.view``. A change also needs the setting's own permission (or
``admin.settings.manage``), checked in the service, so a user with only ``admin.settings.billing``
cannot change a Security setting by calling the API directly (inv#3). Changes send the ``version``
they loaded (inv#11); a repeated first value changes nothing.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.permissions import require
from app.core.request_context import Actor
from app.modules.settings import service
from app.modules.settings.schemas import AreaOut, SettingChange, SettingOut, SettingReset
from app.modules.settings.service import Target

router = APIRouter(prefix="/admin/settings", tags=["admin"])

VIEW = "admin.settings.view"


@router.get("/areas", response_model=list[AreaOut])
def list_areas(actor: Actor = require(VIEW)) -> list[dict[str, object]]:
    return service.list_areas(actor)


@router.get("", response_model=list[SettingOut])
def list_settings(
    area: str | None = None,
    branch_id: int | None = None,
    role_id: int | None = None,
    user_id: int | None = None,
    actor: Actor = require(VIEW),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    target = Target(branch_id=branch_id, role_id=role_id, user_id=user_id)
    return service.list_settings(db, actor, area=area, target=target)


@router.put("/{key}", response_model=SettingOut)
def change_setting(
    key: str, body: SettingChange, actor: Actor = require(VIEW), db: Session = Depends(get_db)
) -> dict[str, object]:
    target = Target(branch_id=body.branch_id, role_id=body.role_id, user_id=body.user_id)
    service.set_setting(db, actor, key, value=body.value, version=body.version, target=target)
    db.commit()
    return service.setting_entry(db, actor, key, target)


@router.post("/{key}/reset", response_model=SettingOut)
def reset_setting(
    key: str, body: SettingReset, actor: Actor = require(VIEW), db: Session = Depends(get_db)
) -> dict[str, object]:
    target = Target(branch_id=body.branch_id, role_id=body.role_id, user_id=body.user_id)
    service.reset_setting(db, actor, key, version=body.version, target=target)
    db.commit()
    return service.setting_entry(db, actor, key, target)

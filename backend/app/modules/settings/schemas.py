"""Request and response shapes of the settings API (F-03-T01)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The target: none for an organisation-wide value; one branch, role or user by the scope.
    branch_id: int | None = None
    role_id: int | None = None
    user_id: int | None = None


class SettingChange(_In):
    value: Any  # required; checked against the registry entry (type, range, choices)
    version: int | None  # the copy the screen loaded; null for a first value


class SettingReset(_In):
    version: int | None


class AreaOut(BaseModel):
    code: str
    title: str
    can_change: bool


class SettingOut(BaseModel):
    key: str
    area: str
    label: str
    help: str
    scope: str
    type: str
    default: Any
    minimum: Any
    maximum: Any
    choices: list[str] | None
    nullable: bool
    stage: str
    feature: str | None
    secret: bool
    can_change: bool
    value: Any
    source: str
    version: int | None
    updated_by: int | None
    updated_by_name: str | None
    updated_at: datetime | None

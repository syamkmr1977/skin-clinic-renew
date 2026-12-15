"""Request and response shapes for branches, outside locations and departments (F-02-T01)."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.base import CODE_LEN, NAME_LEN
from app.modules.org.models import BRANCH_KINDS


def _known_kind(value: str | None) -> str | None:
    if value is not None and value not in BRANCH_KINDS:
        raise ValueError(f"Kind must be one of {', '.join(BRANCH_KINDS)}")
    return value


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class _Patch(_In):
    """A partial edit: only the fields sent change. ``version`` is the copy the screen loaded."""

    version: int | None = None

    @field_validator("code", "name", "kind", "is_active", check_fields=False)
    @classmethod
    def _required_fields_are_not_cleared(cls, value: object) -> object:
        if value is None:
            raise ValueError("This field cannot be empty")
        return value


class BranchCreate(_In):
    code: str = Field(min_length=1, max_length=CODE_LEN)
    name: str = Field(min_length=1, max_length=NAME_LEN)
    kind: str = "clinic"
    address: str | None = None
    gstin: str | None = Field(default=None, max_length=15)
    state_id: int | None = None
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=150)
    drug_licence_numbers: str | None = None

    _kind = field_validator("kind")(_known_kind)


class BranchUpdate(_Patch):
    code: str | None = Field(default=None, min_length=1, max_length=CODE_LEN)
    name: str | None = Field(default=None, min_length=1, max_length=NAME_LEN)
    kind: str | None = None
    address: str | None = None
    gstin: str | None = Field(default=None, max_length=15)
    state_id: int | None = None
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=150)
    drug_licence_numbers: str | None = None
    is_active: bool | None = None

    _kind = field_validator("kind")(_known_kind)


class BranchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    kind: str
    address: str | None
    gstin: str | None
    state_id: int | None
    phone: str | None
    email: str | None
    drug_licence_numbers: str | None
    time_zone: str
    is_active: bool
    version: int


class BranchOptionsOut(BaseModel):
    """What the branch form may offer: outside locations only while the setting is on."""

    kinds: list[str]
    outside_enabled: bool


class DepartmentCreate(_In):
    code: str = Field(min_length=1, max_length=CODE_LEN)
    name: str = Field(min_length=1, max_length=NAME_LEN)


class DepartmentUpdate(_Patch):
    code: str | None = Field(default=None, min_length=1, max_length=CODE_LEN)
    name: str | None = Field(default=None, min_length=1, max_length=NAME_LEN)
    is_active: bool | None = None


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    branch_id: int
    code: str
    name: str
    is_active: bool
    version: int

"""Every master, declared once (F-04-T1; tech spec #25 §Architecture, Open architecture decisions 1
and 3; Master PRD §3.2 "Masters").

Read rule: one of ``view`` or ``manage``; write rule: one of ``manage``. Pharmacy masters, and the
lists the pharmacy uses, also accept ``masters.pharmacy.manage``. Locked values are declared in
``system_values``: F-04 declares only ``payment_mode.cash`` and ``appointment_type.consultation``;
later features add the codes they need.

``check_catalogue`` proves the declarations match the models and the permission list (a test runs
it).
"""

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, or_
from sqlalchemy.orm import Session

from app.core.permissions import PERMISSIONS
from app.core.request_context import Actor
from app.modules.masters import billing
from app.modules.masters.framework import FIELD_TYPES, KINDS, FieldDef, FieldError, MasterDef
from app.modules.masters.models.billing import (
    COMMISSION_TYPES,
    CorporateDiscount,
    GstRate,
    ReferralAgent,
    TaxRate,
)
from app.modules.masters.models.lists import (
    BILL_CODE_PATTERN,
    AppointmentType,
    BillCategory,
    EnquirySource,
    Gender,
    PaymentMode,
    PurchaseType,
)

VIEW = "masters.view"
MANAGE = "masters.manage"
PHARMACY = "masters.pharmacy.manage"

_ALL = (VIEW,), (MANAGE,)
_PHARMACY_READ = (VIEW, PHARMACY), (MANAGE,)
_PHARMACY_MASTER = (VIEW, PHARMACY), (MANAGE, PHARMACY)

BILLING = "Billing"
FRONT_DESK = "Front desk"
PHARMACY_GROUP = "Pharmacy"

_PERCENT: dict[str, Any] = {"minimum": Decimal(0), "maximum": Decimal(100)}


def _name(**extra: Any) -> FieldDef:
    return FieldDef("name", "Name", "text", required=True, unique=True, **extra)


def _code(**extra: Any) -> FieldDef:
    return FieldDef("code", "Code", "code", unique=True, **extra)


_ORDER = FieldDef("sort_order", "Order", "int", minimum=0, maximum=9999)


def _simple(
    key: str,
    title: str,
    group: str,
    model: Any,
    rules: tuple[tuple[str, ...], tuple[str, ...]],
    *,
    fields: tuple[FieldDef, ...] = (),
    code: FieldDef | None = None,
    **extra: Any,
) -> MasterDef:
    view, manage = rules
    return MasterDef(
        key=key,
        title=title,
        group=group,
        model=model,
        kind="simple",
        fields=(_name(), code or _code(), *fields, _ORDER),
        match_key=("code", "name"),
        search=("name", "code"),
        view=view,
        manage=manage,
        **extra,
    )


def _tax_rate_dates(row: Mapping[str, Any]) -> FieldError | None:
    start, end = row.get("valid_from"), row.get("valid_to")
    if start is not None and end is not None and end < start:
        return FieldError("valid_to", "invalid_dates", "Valid to must be on or after valid from.")
    return None


def _tax_rate_options(db: Session, actor: Actor) -> list[ColumnElement[bool]]:
    """Offered for new records: valid today, and a cess type only while new bills carry cess
    (setting ``billing.cess_on_new_bills``), so the cess type stays on old records only."""
    from app.modules.settings.service import get_setting

    today = billing.local_today(db, actor.organisation_id)
    clauses: list[ColumnElement[bool]] = [
        or_(TaxRate.valid_from.is_(None), TaxRate.valid_from <= today),
        or_(TaxRate.valid_to.is_(None), TaxRate.valid_to >= today),
    ]
    if not get_setting("billing.cess_on_new_bills", organisation_id=actor.organisation_id, db=db):
        clauses.append(TaxRate.is_cess.is_(False))
    return clauses


def _commission(row: Mapping[str, Any]) -> FieldError | None:
    """A percentage or a fixed amount, matching the commission type; nothing without a type."""
    kind, pct, amount = row.get("commission_type"), row.get("commission_pct"), row.get("commission_amount")
    if kind is None:
        if pct is not None or amount is not None:
            return FieldError(
                "commission_type", "required", "Choose whether the commission is a percent or an amount."
            )
        return None
    needed, other = ("commission_pct", "commission_amount") if kind == "percent" else (
        "commission_amount", "commission_pct"
    )  # fmt: skip
    if row.get(needed) is None:
        return FieldError(needed, "required", "Enter the commission.")
    if row.get(other) is not None:
        return FieldError(other, "invalid_value", f"Leave this empty for a commission by {kind}.")
    return None


_ENTRIES: tuple[MasterDef, ...] = (
    _simple(
        "payment-modes", "Payment modes", BILLING, PaymentMode, _ALL, system_values=(("cash", "Cash"),)
    ),
    _simple(
        "bill-categories", "Bill categories", BILLING, BillCategory, _ALL,
        code=FieldDef(
            "code", "Code", "code", required=True, unique=True, immutable=True, max_length=20,
            pattern=BILL_CODE_PATTERN, pattern_help="Use 1 to 20 letters, digits, - or _.",
        ),
        on_activate=billing.ensure_bill_series,
    ),
    _simple(
        "gst-rates", "GST rates", BILLING, GstRate, _PHARMACY_READ,
        fields=(FieldDef("percent", "Percent", "rate", required=True, unique=True, **_PERCENT),),
    ),
    MasterDef(
        key="tax-rates", title="Tax rates", group=BILLING, model=TaxRate, kind="rich",
        fields=(
            _name(),
            FieldDef("cgst_pct", "CGST %", "rate", required=True, **_PERCENT),
            FieldDef("sgst_pct", "SGST %", "rate", required=True, **_PERCENT),
            FieldDef("igst_pct", "IGST %", "rate", default=Decimal(0), **_PERCENT),
            FieldDef("is_cess", "Cess", "bool", default=False),
            FieldDef("valid_from", "Valid from", "date"),
            FieldDef("valid_to", "Valid to", "date"),
        ),
        match_key=("name",), search=("name",), view=(VIEW,), manage=(MANAGE,),
        check=_tax_rate_dates, options=_tax_rate_options,
    ),
    MasterDef(
        key="referral-agents", title="Referral agents", group=BILLING, model=ReferralAgent, kind="rich",
        fields=(
            _name(),
            FieldDef("agent_type", "Type", "text", max_length=60),
            FieldDef("contact_person", "Contact person", "text"),
            FieldDef("phone", "Phone", "text", max_length=30),
            FieldDef("email", "Email", "text", in_list=False),
            FieldDef("website", "Website", "text", in_list=False),
            FieldDef("address", "Address", "long_text", in_list=False),
            FieldDef("commission_type", "Commission by", "choice", choices=COMMISSION_TYPES),
            FieldDef("commission_pct", "Commission %", "rate", **_PERCENT),
            FieldDef("commission_amount", "Commission amount", "money", minimum=Decimal(0)),
        ),
        match_key=("name",), search=("name", "agent_type", "contact_person", "phone"),
        view=(VIEW,), manage=(MANAGE,), check=_commission,
    ),
    MasterDef(
        key="corporate-discounts", title="Corporate discounts", group=BILLING, model=CorporateDiscount,
        kind="rich",
        fields=(_name(), FieldDef("percent", "Discount %", "rate", required=True, **_PERCENT)),
        match_key=("name",), search=("name",), view=(VIEW,), manage=(MANAGE,),
    ),
    _simple(
        "appointment-types", "Appointment types", FRONT_DESK, AppointmentType, _ALL,
        system_values=(("consultation", "Consultation"),),
    ),
    _simple("genders", "Genders", FRONT_DESK, Gender, _ALL),
    _simple("enquiry-sources", "Enquiry sources", FRONT_DESK, EnquirySource, _ALL),
    _simple("purchase-types", "Purchase types", PHARMACY_GROUP, PurchaseType, _PHARMACY_MASTER),
)  # fmt: skip

MASTERS: dict[str, MasterDef] = {m.key: m for m in _ENTRIES}

_CORE = {"id", "created_at", "created_by", "updated_at", "updated_by", "is_active", "version"}
_SHARED = _CORE | {"organisation_id", "legacy_source", "legacy_table", "legacy_id"}


def check_catalogue(entries: Iterable[MasterDef]) -> list[str]:
    """Problems in the declarations: each field is a column of its model, each reference names a
    declared master, each permission code exists, each table has the shared columns and legacy
    trace. Empty when the catalogue is sound."""
    entries = list(entries)
    keys = [m.key for m in entries]
    problems = [f"{k}: declared twice" for k in sorted({k for k in keys if keys.count(k) > 1})]
    for m in entries:
        columns = set(m.model.__table__.c.keys())
        where = f"{m.key}"
        if m.kind not in KINDS:
            problems.append(f"{where}: unknown kind {m.kind!r}")
        if missing := sorted(_SHARED - columns):
            problems.append(f"{where}: table {m.model.__tablename__} lacks {missing}")
        names = [f.name for f in m.fields]
        for f in m.fields:
            if f.name not in columns:
                problems.append(f"{where}: field {f.name} is not a column of {m.model.__tablename__}")
            if f.type not in FIELD_TYPES:
                problems.append(f"{where}: field {f.name} has unknown type {f.type!r}")
            if f.type == "ref" and f.ref not in keys:
                problems.append(f"{where}: field {f.name} refers to undeclared master {f.ref!r}")
            if f.type != "ref" and f.ref is not None:
                problems.append(f"{where}: field {f.name} names a master but is not a reference")
            if f.type == "choice" and not f.choices:
                problems.append(f"{where}: choice field {f.name} has no choices")
        if len(set(names)) != len(names):
            problems.append(f"{where}: a field is declared twice")
        for attr in ("match_key", "search"):
            if unknown := [n for n in getattr(m, attr) if n not in names]:
                problems.append(f"{where}: {attr} names unknown fields {unknown}")
        if m.display not in columns:
            problems.append(f"{where}: display column {m.display} is not a column")
        for attr in ("view", "manage"):
            codes = getattr(m, attr)
            if not codes:
                problems.append(f"{where}: no {attr} permission")
            for code in codes:
                if code not in PERMISSIONS:
                    problems.append(f"{where}: unknown permission {code}")
        if m.system_values and "system_code" not in columns:
            problems.append(f"{where}: locked values need a system_code column")
    return problems

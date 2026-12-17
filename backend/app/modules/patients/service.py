"""Patient search, the duplicate check and the read side (F-06-T1; PRD #44 req. 1, 2, 3, 9, 12;
tech spec #44 §Architecture).

Every query goes through ``scoped`` (inv#2) and keeps only patients of clinic branches: patients of
outside locations are F-19's and are never searched, matched or read here (REQ-LOC-007). Search and
duplicate-check text arrives in a request body and is never logged (tech spec §Security).
"""

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, case, extract, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.core.request_context import Actor
from app.core.scoping import scoped
from app.modules.files.service import FileLink, issue_link
from app.modules.masters.billing import local_today
from app.modules.masters.models.billing import ReferralAgent
from app.modules.masters.models.clinical import DocumentType
from app.modules.masters.models.doctors import Doctor, DoctorBranch
from app.modules.masters.models.lists import AppointmentType, EnquirySource, Gender
from app.modules.masters.models.pharmacy import Country
from app.modules.masters.service import active_options
from app.modules.org.models import Branch, Department
from app.modules.patients import rules
from app.modules.patients.models import Patient, PatientDocument, PatientLedger, Visit
from app.modules.settings.service import get_setting

CLINIC = "clinic"
FILTERS = ("all", "new_30_days", "closed")
NEW_PATIENT_DAYS = 30  # the "New in 30 days" filter of Reception › Patients (prototype)
SEARCH_MIN_DIGITS = 4
# A technical guard on one duplicate-check answer, not a business value.
MAX_CANDIDATES = 50
SAME_MOBILE = "same_mobile"
SIMILAR_NAME = "similar_name_same_dob"
_SEARCH_SPACING = re.compile(r"[\s+\-]")


# --- Shared parts ---------------------------------------------------------------------------------


def page_size(db: Session, actor: Actor) -> int:
    return int(get_setting("patients.page_size", organisation_id=actor.organisation_id, db=db))


def clinic_patients(actor: Actor) -> Select[Patient]:
    """The patients the actor may see: their organisation and branches, clinic branches only."""
    query = select(Patient).join(Branch, Branch.id == Patient.branch_id).where(Branch.kind == CLINIC)
    return scoped(query, Patient, actor)


def open_patients(actor: Actor) -> Select[Patient]:
    """Visible, active patients that are not closed as duplicates (search and duplicate candidates)."""
    return clinic_patients(actor).where(Patient.is_active.is_(True), Patient.closed_into_id.is_(None))


def get_visible(db: Session, actor: Actor, patient_id: int) -> Patient:
    """A patient by id, or 404 when it is of another organisation, branch or an outside location."""
    patient = db.scalar(clinic_patients(actor).where(Patient.id == patient_id))
    if patient is None:
        raise NotFound("Record not found.")
    return patient


def _names(db: Session, model: Any, ids: Iterable[int | None]) -> dict[int, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return dict(db.execute(select(model.id, model.name).where(model.id.in_(wanted))).all())


def _last_visits(db: Session, actor: Actor, patient_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not patient_ids:
        return {}
    query = (
        select(Visit.patient_id, Visit.visited_at, Doctor.name)
        .join(Doctor, Doctor.id == Visit.doctor_id)
        .where(Visit.patient_id.in_(patient_ids), Visit.is_active.is_(True))
        .distinct(Visit.patient_id)
        .order_by(Visit.patient_id, Visit.visited_at.desc(), Visit.id.desc())
    )
    return {
        pid: {"visited_at": at, "doctor": doctor}
        for pid, at, doctor in db.execute(scoped(query, Visit, actor))
    }


def _links(db: Session, actor: Actor, ids: Iterable[int | None]) -> dict[int, dict[str, Any]]:
    """Number and name of visible patients by id (the closed-duplicate links)."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = db.scalars(clinic_patients(actor).where(Patient.id.in_(wanted))).all()
    return {p.id: {"id": p.id, "patient_number": p.patient_number, "full_name": p.full_name} for p in rows}


def _rows(db: Session, actor: Actor, patients: Sequence[Patient]) -> list[dict[str, Any]]:
    today = local_today(db, actor.organisation_id)
    genders = _names(db, Gender, (p.gender_id for p in patients))
    visits = _last_visits(db, actor, [p.id for p in patients])
    kept = _links(db, actor, (p.closed_into_id for p in patients))
    return [
        {
            "id": p.id,
            "patient_number": p.patient_number,
            "title": p.title,
            "full_name": p.full_name,
            "age": rules.age_on(p.date_of_birth, today),
            "dob_is_estimated": p.dob_is_estimated,
            "gender": genders.get(p.gender_id) if p.gender_id is not None else None,
            "mobile": p.mobile,
            "branch_id": p.branch_id,
            "registered_at": p.registered_at,
            "last_visit": visits.get(p.id),
            "closed_into": kept.get(p.closed_into_id) if p.closed_into_id is not None else None,
        }
        for p in patients
    ]


# --- Search (PRD req. 1; REQ-REG-001, BR-REG-005) -------------------------------------------------


def _text_condition(text: str) -> tuple[ColumnElement[bool], list[ColumnElement[int]]]:
    """The match condition for the typed text and its ordering keys: the exact patient number
    first, then names that start with the text."""
    digits = _SEARCH_SPACING.sub("", text)
    if digits.isascii() and digits.isdigit() and len(digits) >= SEARCH_MIN_DIGITS:
        parts = [
            Patient.mobile.contains(digits, autoescape=True),
            Patient.patient_number.endswith(digits, autoescape=True),
        ]
        normalised = rules.normalise_mobile(text)
        if normalised is not None:
            parts.append(Patient.mobile == normalised)
        return or_(*parts), [case((Patient.patient_number == digits, 0), else_=1)]
    words = text.split()
    condition = or_(
        Patient.patient_number.istartswith(text, autoescape=True),
        and_(*[Patient.full_name.icontains(word, autoescape=True) for word in words]),
    )
    return condition, [
        case((func.lower(Patient.patient_number) == text.lower(), 0), else_=1),
        case((Patient.full_name.istartswith(text, autoescape=True), 0), else_=1),
    ]


def search(db: Session, actor: Actor, *, q: str, filter: str = "all", page: int = 1) -> dict[str, Any]:
    if filter == "closed":
        query = clinic_patients(actor).where(Patient.is_active.is_(True), Patient.closed_into_id.isnot(None))
    else:
        query = open_patients(actor)
    if filter == "new_30_days":
        query = query.where(Patient.registered_at >= datetime.now(UTC) - timedelta(days=NEW_PATIENT_DAYS))
    text = q.strip()
    order: list[ColumnElement[int]] = []
    if text:
        condition, order = _text_condition(text)
        query = query.where(condition)
    total = int(db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0)
    last = (
        scoped(select(Visit.patient_id, func.max(Visit.visited_at).label("last_at")), Visit, actor)
        .where(Visit.is_active.is_(True))
        .group_by(Visit.patient_id)
        .subquery()
    )
    size = page_size(db, actor)
    query = (
        query.outerjoin(last, last.c.patient_id == Patient.id)
        .order_by(*order, last.c.last_at.desc().nulls_last(), func.lower(Patient.full_name), Patient.id)
        .offset((page - 1) * size)
        .limit(size)
    )
    patients = db.scalars(query).all()
    return {"items": _rows(db, actor, patients), "total": total, "page": page, "page_size": size}


# --- Duplicate check (PRD req. 2; BR-REG-006, AC-REG-01) -----------------------------------------


def find_possible_duplicates(
    db: Session,
    actor: Actor,
    *,
    mobile: str | None,
    full_name: str | None,
    date_of_birth: date | None,
    dob_is_estimated: bool,
    exclude_id: int | None = None,
) -> list[dict[str, Any]]:
    """Open, active clinic patients the actor can see with the same normalised mobile, or a similar
    name (``rules.similar_names``) with the same date of birth (``rules.same_birth``). The one
    authority for the live check and, from F-06-T2, the save."""
    base = open_patients(actor)
    if exclude_id is not None:
        base = base.where(Patient.id != exclude_id)
    reasons: dict[int, list[str]] = {}
    found: dict[int, Patient] = {}

    normalised = rules.normalise_mobile(mobile)
    if normalised is not None:
        for p in db.scalars(
            base.where(Patient.mobile == normalised).order_by(Patient.id).limit(MAX_CANDIDATES)
        ):
            found[p.id] = p
            reasons.setdefault(p.id, []).append(SAME_MOBILE)

    if date_of_birth is not None and rules.normalise_name(full_name):
        year = date_of_birth.year
        in_year = extract("year", Patient.date_of_birth) == year
        if dob_is_estimated:
            by_birth: ColumnElement[bool] = in_year
        else:
            by_birth = or_(Patient.date_of_birth == date_of_birth, and_(Patient.dob_is_estimated, in_year))
        candidates = db.scalars(
            base.where(
                Patient.date_of_birth >= date(year, 1, 1),
                Patient.date_of_birth <= date(year, 12, 31),
                by_birth,
            ).order_by(Patient.id)
        )
        for p in candidates:
            if not rules.same_birth(p.date_of_birth, p.dob_is_estimated, date_of_birth, dob_is_estimated):
                continue
            if not rules.similar_names(p.full_name, full_name):
                continue
            found.setdefault(p.id, p)
            reasons.setdefault(p.id, []).append(SIMILAR_NAME)
            if len(found) >= MAX_CANDIDATES:
                break

    ordered = sorted(found.values(), key=lambda p: (SAME_MOBILE not in reasons[p.id], p.patient_number))
    rows = _rows(db, actor, ordered[:MAX_CANDIDATES])
    for row in rows:
        row["reasons"] = reasons[row["id"]]
    return rows


def branch_today(
    db: Session, organisation_id: int, branch_id: int | None, *, now: datetime | None = None
) -> date:
    """Stub (F-06-T2): today at the branch."""
    return local_today(db, organisation_id)


def birth_from_input(
    db: Session, actor: Actor, *, date_of_birth: date | None, age: int | None
) -> tuple[date | None, bool]:
    """A date of birth given, or one worked out from an age (estimated)."""
    if date_of_birth is not None:
        return date_of_birth, False
    if age is not None:
        return rules.date_of_birth_from_age(age, local_today(db, actor.organisation_id)), True
    return None, False


# --- Details, visits and documents (PRD req. 3, 9; inv#12) ---------------------------------------


def _opening_balance(db: Session, actor: Actor, patient_id: int) -> str | None:
    amount = db.scalar(
        scoped(select(PatientLedger.amount), PatientLedger, actor).where(
            PatientLedger.patient_id == patient_id,
            PatientLedger.entry_kind == "opening_balance",
            PatientLedger.is_active.is_(True),
        )
    )
    return None if amount is None else str(amount)


def _documents(db: Session, actor: Actor, patient_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        scoped(select(PatientDocument), PatientDocument, actor)
        .where(PatientDocument.patient_id == patient_id, PatientDocument.is_active.is_(True))
        .order_by(PatientDocument.document_date.desc().nulls_last(), PatientDocument.id.desc())
    ).all()
    types = _names(db, DocumentType, (d.document_type_id for d in rows))
    return [
        {
            "id": d.id,
            "title": d.title,
            "document_type_id": d.document_type_id,
            "document_type": types.get(d.document_type_id) if d.document_type_id is not None else None,
            "document_date": d.document_date,
            "notes": d.notes,
        }
        for d in rows
    ]


def details(db: Session, actor: Actor, patient_id: int) -> dict[str, Any]:
    p = get_visible(db, actor, patient_id)
    today = local_today(db, actor.organisation_id)

    def name_of(model: Any, value: int | None) -> str | None:
        return _names(db, model, [value]).get(value) if value is not None else None

    closed_records = db.scalars(
        clinic_patients(actor).where(Patient.closed_into_id == p.id).order_by(Patient.patient_number)
    ).all()
    return {
        "id": p.id,
        "patient_number": p.patient_number,
        "title": p.title,
        "full_name": p.full_name,
        "mobile": p.mobile,
        "alternate_phone": p.alternate_phone,
        "date_of_birth": p.date_of_birth,
        "dob_is_estimated": p.dob_is_estimated,
        "age": rules.age_on(p.date_of_birth, today),
        "gender_id": p.gender_id,
        "gender": name_of(Gender, p.gender_id),
        "email": p.email,
        "address": p.address,
        "country_id": p.country_id,
        "country": name_of(Country, p.country_id),
        "notes": p.notes,
        "enquiry_source_id": p.enquiry_source_id,
        "enquiry_source": name_of(EnquirySource, p.enquiry_source_id),
        "referral_agent_id": p.referral_agent_id,
        "referral_agent": name_of(ReferralAgent, p.referral_agent_id),
        "referred_by": p.referred_by,
        "first_visit_date": p.first_visit_date,
        "registered_at": p.registered_at,
        "branch_id": p.branch_id,
        "is_active": p.is_active,
        "version": p.version,
        "opening_balance": _opening_balance(db, actor, p.id),
        "closed_into": _links(db, actor, [p.closed_into_id]).get(p.closed_into_id)
        if p.closed_into_id is not None
        else None,
        "closed_at": p.closed_at,
        "closed_reason": p.closed_reason,
        "closed_records": [
            {"id": c.id, "patient_number": c.patient_number, "full_name": c.full_name} for c in closed_records
        ],
        "documents": _documents(db, actor, p.id),
    }


def visits(db: Session, actor: Actor, patient_id: int, *, page: int = 1) -> dict[str, Any]:
    patient = get_visible(db, actor, patient_id)
    base = scoped(select(Visit), Visit, actor).where(
        Visit.patient_id == patient.id, Visit.is_active.is_(True)
    )
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    size = page_size(db, actor)
    rows = db.execute(
        base.add_columns(Doctor.name, Branch.name, Department.name, AppointmentType.name)
        .join(Doctor, Doctor.id == Visit.doctor_id)
        .join(Branch, Branch.id == Visit.branch_id)
        .outerjoin(Department, Department.id == Visit.department_id)
        .outerjoin(AppointmentType, AppointmentType.id == Visit.appointment_type_id)
        .order_by(Visit.visited_at.desc(), Visit.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = [
        {
            "id": v.id,
            "visit_number": v.visit_number,
            "visited_at": v.visited_at,
            "doctor_id": v.doctor_id,
            "doctor": doctor,
            "branch_id": v.branch_id,
            "branch": branch,
            "department_id": v.department_id,
            "department": department,
            "appointment_type_id": v.appointment_type_id,
            "visit_type": visit_type,
            "consultation_fee_due": str(v.consultation_fee_due),
            "registration_fee_due": str(v.registration_fee_due),
        }
        for v, doctor, branch, department, visit_type in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": size}


def document_link(
    db: Session, actor: Actor, patient_id: int, document_id: int, *, api_prefix: str
) -> FileLink:
    """A signed, expiring link to a patient's document after the patient's scope check (inv#12)."""
    patient = get_visible(db, actor, patient_id)
    document = db.scalar(
        scoped(select(PatientDocument), PatientDocument, actor).where(
            PatientDocument.id == document_id,
            PatientDocument.patient_id == patient.id,
            PatientDocument.is_active.is_(True),
        )
    )
    if document is None:
        raise NotFound("Record not found.")
    return issue_link(db, actor, document.stored_file_id, variant="view", api_prefix=api_prefix)


# --- Registration options -------------------------------------------------------------------------


def _option(row: Any) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "system_code": getattr(row, "system_code", None)}


def options(db: Session, actor: Actor) -> dict[str, Any]:
    """The pickers of Reception › Register: masters of the organisation, and the doctors and
    departments of the active branch."""
    branch_id = actor.active_branch_id
    doctors: list[dict[str, Any]] = []
    departments: list[dict[str, Any]] = []
    if branch_id is not None:
        links = scoped(select(DoctorBranch.doctor_id), DoctorBranch, actor, branch_id=branch_id).where(
            DoctorBranch.is_active.is_(True)
        )
        doctors = [
            {"id": d.id, "name": d.name, "department_id": d.department_id}
            for d in db.scalars(
                select(Doctor)
                .where(
                    Doctor.organisation_id == actor.organisation_id,
                    Doctor.is_active.is_(True),
                    Doctor.id.in_(links),
                )
                .order_by(func.lower(Doctor.name))
            )
        ]
        departments = [
            {"id": d.id, "name": d.name}
            for d in db.scalars(
                scoped(select(Department), Department, actor, branch_id=branch_id)
                .where(Department.is_active.is_(True))
                .order_by(func.lower(Department.name))
            )
        ]
    return {
        "genders": [_option(r) for r in active_options(db, actor, "genders")],
        "enquiry_sources": [_option(r) for r in active_options(db, actor, "enquiry-sources")],
        "referral_agents": [_option(r) for r in active_options(db, actor, "referral-agents")],
        "countries": [_option(r) for r in active_options(db, actor, "countries")],
        "appointment_types": [_option(r) for r in active_options(db, actor, "appointment-types")],
        "doctors": doctors,
        "departments": departments,
        "page_size": page_size(db, actor),
    }

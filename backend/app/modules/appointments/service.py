"""Appointments service (F-08-T1): the day view and the slots of a doctor, clinic holidays and doctors'
leave with their clashes, and the Needs attention list (PRD #55 req. 1 to 4, 16, 20 to 22; tech spec
#55 §Architecture).

- Every query is scoped to the organisation and the actor's branches (inv#2); a record of another
  organisation or branch answers 404. The diary is kept at clinic branches only (REQ-LOC-007).
- A user without ``appointments.view_all`` sees only the doctor linked to their own account
  (``visible_doctor_ids``); another doctor's records answer 404 as another branch's do.
- A patient's name and number appear only for an actor holding ``patients.view``.
- Slots come from ``rules.slots_for`` and blocked periods from ``rules.blocked_by``: the day view,
  the clashes of a holiday or leave save and the Needs attention list use the same rule.
- A holiday or leave saved over Scheduled appointments succeeds and lists them; nothing is moved,
  cancelled or messaged. Holidays and leave are deactivated, never deleted (inv#5). Every change is
  audited by the session hook (inv#6); writes run in the caller's transaction.
"""

import hashlib
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, exists, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.core.request_context import Actor
from app.core.scoping import scoped
from app.core.versioning import check_version
from app.modules.access.models import AppUser
from app.modules.appointments import rules
from app.modules.appointments.models import CANCELLED, HOLDING, SCHEDULED, Appointment, DoctorLeave, Holiday
from app.modules.appointments.schemas import HolidayEditIn, HolidayIn, LeaveEditIn, LeaveIn
from app.modules.masters.models.doctors import Doctor, DoctorBranch, DoctorSchedule
from app.modules.masters.models.lists import AppointmentType
from app.modules.org.models import Branch
from app.modules.patients.models import Patient
from app.modules.patients.service import branch_zone
from app.modules.settings.service import get_setting

CLINIC = "clinic"
VIEW_ALL = "appointments.view_all"
PATIENTS_VIEW = "patients.view"
SLOT_SETTING = "appointments.slot_minutes"
OUTSIDE_LOCATION = "Appointments are made only at clinic branches."
FREE, TAKEN, PAST = "free", "taken", "past"


# --- Shared parts ---------------------------------------------------------------------------------


def _required(field: str, label: str) -> AppError:
    return AppError(f"{label} is required.", code="required", status_code=422, field=field)


def _invalid(message: str, code: str, field: str | None) -> AppError:
    return AppError(message, code=code, status_code=422, field=field)


def _hhmm(at: time | None) -> str | None:
    return None if at is None else at.strftime("%H:%M")


def _lock(db: Session, *parts: object) -> None:
    """A transaction lock on a key worked out here, so no value is sent to the database as text
    (as ``patients.service.lock_mobile``). Released at commit or rollback."""
    digest = hashlib.blake2b(":".join(map(str, parts)).encode(), digest_size=8).digest()
    db.execute(select(func.pg_advisory_xact_lock(int.from_bytes(digest, "big", signed=True))))


def _flush(db: Session, conflict: AppError) -> None:
    """Flush; a uniqueness race past the checks answers ``conflict``, never the database's text."""
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise conflict from None
        raise _invalid("A value is not valid for this record.", "invalid_value", None) from None


def diary_branch(db: Session, actor: Actor, branch_id: int | None = None) -> Branch:
    """The branch whose diary is read or changed: ``branch_id``, else the active branch. It must be
    an active branch of the organisation that the actor holds (404 otherwise) and a clinic."""
    wanted = branch_id if branch_id is not None else actor.active_branch_id
    if wanted is None:
        raise _invalid("Choose a branch first.", "branch_required", None)
    branch = db.scalar(
        select(Branch).where(
            Branch.id == wanted, Branch.organisation_id == actor.organisation_id, Branch.is_active.is_(True)
        )
    )
    if branch is None or not actor.can_see_branch(branch.id):
        raise NotFound("Record not found.")
    if branch.kind != CLINIC:
        raise Conflict(OUTSIDE_LOCATION, code="outside_location")
    return branch


def visible_doctor_ids(db: Session, actor: Actor) -> set[int] | None:
    """The doctors whose diary the actor may see: every doctor (None) with ``appointments.view_all``,
    else only the doctor linked to their own account, or none (PRD req. 21)."""
    if actor.can(VIEW_ALL):
        return None
    if actor.user_id is None:
        return set()
    doctor_id = db.scalar(select(AppUser.doctor_id).where(AppUser.id == actor.user_id))
    return {doctor_id} if doctor_id is not None else set()


def _doctor_filter(column: Any, visible: set[int] | None) -> ColumnElement[bool]:
    condition: ColumnElement[bool]
    if visible is None:
        condition = column.isnot(None)
    else:
        condition = column.in_(visible) if visible else false()
    return condition


def _branch_doctors(db: Session, actor: Actor, branch: Branch, visible: set[int] | None) -> list[Doctor]:
    """Active doctors with an active link to ``branch`` that the actor may see, by name."""
    links = scoped(select(DoctorBranch.doctor_id), DoctorBranch, actor, branch_id=branch.id).where(
        DoctorBranch.is_active.is_(True)
    )
    return list(
        db.scalars(
            select(Doctor)
            .where(
                Doctor.organisation_id == actor.organisation_id,
                Doctor.is_active.is_(True),
                Doctor.id.in_(links),
                _doctor_filter(Doctor.id, visible),
            )
            .order_by(func.lower(Doctor.name), Doctor.id)
        )
    )


def doctor_at(db: Session, actor: Actor, branch: Branch, doctor_id: int, field: str = "doctor_id") -> Doctor:
    """A doctor the actor may see, working at ``branch``. A doctor of another organisation, one the
    actor may not see, or one working only at branches the actor does not hold answers 404; one
    working at another of the actor's branches answers 422 ``doctor_not_at_branch``."""
    visible = visible_doctor_ids(db, actor)
    doctor = db.scalar(
        select(Doctor).where(
            Doctor.id == doctor_id,
            Doctor.organisation_id == actor.organisation_id,
            Doctor.is_active.is_(True),
        )
    )
    if doctor is None or (visible is not None and doctor.id not in visible):
        raise NotFound("Record not found.")
    links = set(
        db.scalars(
            select(DoctorBranch.branch_id).where(
                DoctorBranch.doctor_id == doctor.id,
                DoctorBranch.organisation_id == actor.organisation_id,
                DoctorBranch.is_active.is_(True),
            )
        )
    )
    if not any(actor.can_see_branch(b) for b in links):
        raise NotFound("Record not found.")
    if branch.id not in links:
        raise _invalid("This doctor does not work at this branch.", "doctor_not_at_branch", field)
    return doctor


def _now() -> datetime:
    return datetime.now(UTC)


def _holidays(
    db: Session, actor: Actor, branch_id: int, day_from: date, day_to: date
) -> list[rules.HolidayPeriod]:
    rows = db.scalars(
        scoped(select(Holiday), Holiday, actor, branch_id=branch_id).where(
            Holiday.is_active.is_(True), Holiday.holiday_date >= day_from, Holiday.holiday_date <= day_to
        )
    )
    return [rules.HolidayPeriod(h.id, h.holiday_date, h.name) for h in rows]


def _period(row: DoctorLeave) -> rules.LeavePeriod:
    return rules.LeavePeriod(row.id, row.doctor_id, row.date_from, row.date_to, row.from_time, row.to_time)


def _leave_rows(
    db: Session, actor: Actor, branch_id: int, day_from: date, day_to: date, visible: set[int] | None
) -> list[DoctorLeave]:
    return list(
        db.scalars(
            scoped(select(DoctorLeave), DoctorLeave, actor, branch_id=branch_id)
            .where(
                DoctorLeave.is_active.is_(True),
                DoctorLeave.date_from <= day_to,
                DoctorLeave.date_to >= day_from,
                _doctor_filter(DoctorLeave.doctor_id, visible),
            )
            .order_by(DoctorLeave.date_from, DoctorLeave.from_time.nulls_first(), DoctorLeave.id)
        )
    )


def _slot_minutes(db: Session, organisation_id: int) -> int:
    return int(get_setting(SLOT_SETTING, organisation_id=organisation_id, db=db))


def _timings(
    db: Session, actor: Actor, branch_id: int, doctor_ids: Iterable[int]
) -> dict[int, list[DoctorSchedule]]:
    wanted = set(doctor_ids)
    found: dict[int, list[DoctorSchedule]] = {d: [] for d in wanted}
    if not wanted:
        return found
    for row in db.scalars(
        scoped(select(DoctorSchedule), DoctorSchedule, actor, branch_id=branch_id).where(
            DoctorSchedule.is_active.is_(True), DoctorSchedule.doctor_id.in_(wanted)
        )
    ):
        found[row.doctor_id].append(row)
    return found


# --- Appointment rows -----------------------------------------------------------------------------


def _names(db: Session, model: Any, ids: Iterable[int | None]) -> dict[int, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return dict(db.execute(select(model.id, model.name).where(model.id.in_(wanted))).all())


def _block_out(block: rules.Block | None) -> dict[str, Any] | None:
    return None if block is None else {"kind": block.kind, "id": block.id, "name": block.name}


def _times(row: Appointment, zone: str) -> tuple[time, time]:
    return rules.local_time(row.starts_at, zone), rules.local_time(row.ends_at, zone)


def _clash(
    row: Appointment,
    zone: str,
    holidays: Sequence[rules.HolidayPeriod],
    leave: Sequence[rules.LeavePeriod],
) -> rules.Block | None:
    """The holiday or leave a Scheduled appointment falls in (``rules.blocked_by``), or None."""
    if row.status != SCHEDULED:
        return None
    start, end = _times(row, zone)
    return rules.blocked_by(row.doctor_id, row.local_date, start, end, holidays, leave)


def _appointment_rows(
    db: Session,
    actor: Actor,
    rows: Sequence[Appointment],
    zone: str,
    holidays: Sequence[rules.HolidayPeriod] = (),
    leave: Sequence[rules.LeavePeriod] = (),
) -> list[dict[str, Any]]:
    """Appointments as the screens show them. Patient fields only with ``patients.view``."""
    see_patients = actor.can(PATIENTS_VIEW)
    patients: dict[int, Patient] = {}
    if see_patients and rows:
        patients = {
            p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_({r.patient_id for r in rows})))
        }
    doctors = _names(db, Doctor, (r.doctor_id for r in rows))
    types = _names(db, AppointmentType, (r.appointment_type_id for r in rows))
    out = []
    for r in rows:
        start, end = _times(r, zone)
        patient = patients.get(r.patient_id)
        out.append(
            {
                "id": r.id,
                "branch_id": r.branch_id,
                "doctor_id": r.doctor_id,
                "doctor": doctors.get(r.doctor_id),
                "patient_id": r.patient_id if see_patients else None,
                "patient_name": patient.full_name if patient else None,
                "patient_number": patient.patient_number if patient else None,
                "appointment_type_id": r.appointment_type_id,
                "appointment_type": types.get(r.appointment_type_id),
                "local_date": r.local_date,
                "start": _hhmm(start),
                "end": _hhmm(end),
                "starts_at": r.starts_at,
                "ends_at": r.ends_at,
                "status": r.status,
                "source": r.source,
                "overbooked": r.overbooked,
                "note": r.note,
                "version": r.version,
                "clash": _block_out(_clash(r, zone, holidays, leave)),
            }
        )
    return out


# --- Day view and slots (PRD req. 1, 20) ----------------------------------------------------------


def _slot_rows(
    doctor: Doctor,
    timings: Sequence[DoctorSchedule],
    day: date,
    zone: str,
    now: datetime,
    default_minutes: int,
    holding: Sequence[Appointment],
    holidays: Sequence[rules.HolidayPeriod],
    leave: Sequence[rules.LeavePeriod],
) -> list[dict[str, Any]]:
    """A doctor's slots on ``day`` with their state: blocked (holiday, leave) first, then taken (it
    holds a Scheduled or Arrived appointment), then past, else free. Every slot lists the holding
    appointments that start in it."""
    out = []
    for slot in rules.slots_for(timings, day, default_minutes, doctor_minutes=doctor.slot_minutes):
        begin = rules.moment(day, slot.start, zone)
        end = rules.slot_end(day, slot, zone)
        inside = [a.id for a in holding if a.doctor_id == doctor.id and begin <= a.starts_at < end]
        block = rules.blocked_by(doctor.id, day, slot.start, slot.end, holidays, leave)
        if block is not None:
            state: str = block.kind
        elif inside:
            state = TAKEN
        elif rules.is_past(day, slot, zone, now):
            state = PAST
        else:
            state = FREE
        out.append(
            {
                "start": _hhmm(slot.start),
                "end": _hhmm(slot.end),
                "minutes": slot.minutes,
                "state": state,
                "appointment_ids": inside,
                "block": _block_out(block),
            }
        )
    return out


def _holiday_out(row: Holiday) -> dict[str, Any]:
    return {
        "id": row.id,
        "branch_id": row.branch_id,
        "holiday_date": row.holiday_date,
        "name": row.name,
        "is_active": row.is_active,
        "version": row.version,
    }


def _leave_out(row: DoctorLeave, doctors: dict[int, str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "branch_id": row.branch_id,
        "doctor_id": row.doctor_id,
        "doctor": doctors.get(row.doctor_id),
        "date_from": row.date_from,
        "date_to": row.date_to,
        "from_time": _hhmm(row.from_time),
        "to_time": _hhmm(row.to_time),
        "reason": row.reason,
        "is_active": row.is_active,
        "version": row.version,
    }


def day_view(db: Session, actor: Actor, day: date | None = None) -> dict[str, Any]:
    """One day of the active branch: a column per visible doctor working there that day (or holding
    an appointment that day) with their slots, the day's appointments with their clash marks, the
    cancelled ones, the holiday and the leave."""
    branch = diary_branch(db, actor)
    zone = branch_zone(db, actor.organisation_id, branch.id)
    now = _now()
    today = now.astimezone(ZoneInfo(zone)).date()
    day = day or today
    visible = visible_doctor_ids(db, actor)
    rows = list(
        db.scalars(
            scoped(select(Appointment), Appointment, actor, branch_id=branch.id)
            .where(
                Appointment.local_date == day,
                Appointment.is_active.is_(True),
                _doctor_filter(Appointment.doctor_id, visible),
            )
            .order_by(Appointment.starts_at, Appointment.id)
        )
    )
    doctors = {d.id: d for d in _branch_doctors(db, actor, branch, visible)}
    missing = {r.doctor_id for r in rows} - set(doctors)
    if missing:
        doctors.update(
            {
                d.id: d
                for d in db.scalars(
                    select(Doctor).where(
                        Doctor.id.in_(missing), Doctor.organisation_id == actor.organisation_id
                    )
                )
            }
        )
    holidays = _holidays(db, actor, branch.id, day, day)
    leave_rows = _leave_rows(db, actor, branch.id, day, day, visible)
    leave = [_period(r) for r in leave_rows]
    timings = _timings(db, actor, branch.id, doctors)
    default_minutes = _slot_minutes(db, actor.organisation_id)
    holding = [r for r in rows if r.status in HOLDING]
    columns = []
    for doctor in sorted(doctors.values(), key=lambda d: (d.name.lower(), d.id)):
        slots = _slot_rows(
            doctor, timings[doctor.id], day, zone, now, default_minutes, holding, holidays, leave
        )
        if slots or any(r.doctor_id == doctor.id for r in rows):
            columns.append({"doctor_id": doctor.id, "doctor": doctor.name, "slots": slots})
    names = {d.id: d.name for d in doctors.values()}
    holiday_rows = [h for h in holidays if h.day == day]
    return {
        "date": day,
        "today": today,
        "branch_id": branch.id,
        "holiday": {"id": holiday_rows[0].id, "name": holiday_rows[0].name} if holiday_rows else None,
        "columns": columns,
        "appointments": _appointment_rows(
            db, actor, [r for r in rows if r.status != CANCELLED], zone, holidays, leave
        ),
        "cancelled": _appointment_rows(db, actor, [r for r in rows if r.status == CANCELLED], zone),
        "leave": [_leave_out(r, names) for r in leave_rows],
    }


def slots(
    db: Session, actor: Actor, doctor_id: int, day: date, branch_id: int | None = None
) -> dict[str, Any]:
    """The slots of one doctor on ``day`` at a branch (default the active one), with their state."""
    branch = diary_branch(db, actor, branch_id)
    doctor = doctor_at(db, actor, branch, doctor_id)
    zone = branch_zone(db, actor.organisation_id, branch.id)
    holding = list(
        db.scalars(
            scoped(select(Appointment), Appointment, actor, branch_id=branch.id).where(
                Appointment.doctor_id == doctor.id,
                Appointment.local_date == day,
                Appointment.is_active.is_(True),
                Appointment.status.in_(HOLDING),
            )
        )
    )
    leave = [_period(r) for r in _leave_rows(db, actor, branch.id, day, day, {doctor.id})]
    rows = _slot_rows(
        doctor,
        _timings(db, actor, branch.id, [doctor.id])[doctor.id],
        day,
        zone,
        _now(),
        _slot_minutes(db, actor.organisation_id),
        holding,
        _holidays(db, actor, branch.id, day, day),
        leave,
    )
    return {"doctor_id": doctor.id, "doctor": doctor.name, "branch_id": branch.id, "date": day, "slots": rows}


# --- Clashes and Needs attention (PRD req. 4) -----------------------------------------------------


def _scheduled(db: Session, actor: Actor, branch_id: int, visible: set[int] | None) -> Any:
    return scoped(select(Appointment), Appointment, actor, branch_id=branch_id).where(
        Appointment.status == SCHEDULED,
        Appointment.is_active.is_(True),
        _doctor_filter(Appointment.doctor_id, visible),
    )


def _clashes(
    db: Session,
    actor: Actor,
    branch_id: int,
    query: Any,
    holidays: Sequence[rules.HolidayPeriod],
    leave: Sequence[rules.LeavePeriod],
) -> list[dict[str, Any]]:
    """The Scheduled appointments of ``query`` that fall in ``holidays`` or ``leave``, unchanged."""
    zone = branch_zone(db, actor.organisation_id, branch_id)
    rows = db.scalars(query.order_by(Appointment.starts_at, Appointment.id)).all()
    hit = [r for r in rows if _clash(r, zone, holidays, leave) is not None]
    return _appointment_rows(db, actor, hit, zone, holidays, leave)


def _holiday_clashes(db: Session, actor: Actor, row: Holiday) -> list[dict[str, Any]]:
    if not row.is_active:
        return []
    query = _scheduled(db, actor, row.branch_id, visible_doctor_ids(db, actor)).where(
        Appointment.local_date == row.holiday_date
    )
    return _clashes(
        db, actor, row.branch_id, query, [rules.HolidayPeriod(row.id, row.holiday_date, row.name)], []
    )


def _leave_clashes(db: Session, actor: Actor, row: DoctorLeave) -> list[dict[str, Any]]:
    if not row.is_active:
        return []
    query = _scheduled(db, actor, row.branch_id, visible_doctor_ids(db, actor)).where(
        Appointment.doctor_id == row.doctor_id,
        Appointment.local_date >= row.date_from,
        Appointment.local_date <= row.date_to,
    )
    return _clashes(db, actor, row.branch_id, query, [], [_period(row)])


def attention(db: Session, actor: Actor) -> dict[str, Any]:
    """Scheduled appointments of the active branch from today on that fall in an active holiday or
    leave. Each stays until it is rescheduled or cancelled, or the holiday or leave is deactivated."""
    branch = diary_branch(db, actor)
    zone = branch_zone(db, actor.organisation_id, branch.id)
    today = _now().astimezone(ZoneInfo(zone)).date()
    visible = visible_doctor_ids(db, actor)
    on_holiday = exists().where(
        Holiday.branch_id == Appointment.branch_id,
        Holiday.organisation_id == Appointment.organisation_id,
        Holiday.holiday_date == Appointment.local_date,
        Holiday.is_active.is_(True),
    )
    on_leave = exists().where(
        DoctorLeave.branch_id == Appointment.branch_id,
        DoctorLeave.organisation_id == Appointment.organisation_id,
        DoctorLeave.doctor_id == Appointment.doctor_id,
        DoctorLeave.date_from <= Appointment.local_date,
        DoctorLeave.date_to >= Appointment.local_date,
        DoctorLeave.is_active.is_(True),
    )
    query = _scheduled(db, actor, branch.id, visible).where(
        Appointment.local_date >= today, or_(on_holiday, on_leave)
    )
    rows = db.scalars(query.order_by(Appointment.starts_at, Appointment.id)).all()
    if not rows:
        return {"items": []}
    last = max(r.local_date for r in rows)
    holidays = _holidays(db, actor, branch.id, today, last)
    leave = [_period(r) for r in _leave_rows(db, actor, branch.id, today, last, visible)]
    hit = [r for r in rows if _clash(r, zone, holidays, leave) is not None]
    return {"items": _appointment_rows(db, actor, hit, zone, holidays, leave)}


# --- Writes --------------------------------------------------------------------------------------


def _write[T](db: Session, row: Any, change: Callable[[], T]) -> T:
    """Run a holiday or leave change: no query flushes it early, and a refused change leaves the
    session as it was, so a refusal changes nothing (the new row is dropped, an existing one is
    read again)."""
    try:
        with db.no_autoflush, db.begin_nested():
            return change()
    except AppError:
        if row.id is not None and row in db:
            db.expire(row)
        raise


# --- Holidays (PRD req. 2) ------------------------------------------------------------------------


def _holiday_exists() -> Conflict:
    return Conflict("This branch already has a holiday on this date.", code="holiday_exists")


def _check_free_date(db: Session, row: Holiday) -> None:
    query = select(Holiday.id).where(
        Holiday.branch_id == row.branch_id,
        Holiday.holiday_date == row.holiday_date,
        Holiday.is_active.is_(True),
    )
    if row.id is not None:
        query = query.where(Holiday.id != row.id)
    if db.scalar(query) is not None:
        raise _holiday_exists()


def _holiday_for(db: Session, actor: Actor, holiday_id: int) -> Holiday:
    row = db.scalar(scoped(select(Holiday), Holiday, actor).where(Holiday.id == holiday_id))
    if row is None:
        raise NotFound("Record not found.")
    return row


def list_holidays(
    db: Session, actor: Actor, day_from: date | None = None, day_to: date | None = None
) -> dict[str, Any]:
    branch = diary_branch(db, actor)
    query = scoped(select(Holiday), Holiday, actor, branch_id=branch.id)
    if day_from is not None:
        query = query.where(Holiday.holiday_date >= day_from)
    if day_to is not None:
        query = query.where(Holiday.holiday_date <= day_to)
    rows = db.scalars(query.order_by(Holiday.holiday_date, Holiday.id)).all()
    return {"items": [_holiday_out(r) for r in rows]}


def _holiday_name(value: str | None) -> str:
    name = (value or "").strip()
    if not name:
        raise _required("name", "Name")
    return name


def _holiday_saved(
    db: Session, actor: Actor, row: Holiday, values: dict[str, Any] | None = None
) -> dict[str, Any]:
    def change() -> None:
        for field, value in (values or {}).items():
            setattr(row, field, value)
        db.add(row)
        _lock(db, "holiday", actor.organisation_id, row.branch_id, row.holiday_date)
        if row.is_active:
            _check_free_date(db, row)
        _flush(db, _holiday_exists())

    _write(db, row, change)
    return {"holiday": _holiday_out(row), "clashes": _holiday_clashes(db, actor, row)}


def add_holiday(db: Session, actor: Actor, body: HolidayIn) -> dict[str, Any]:
    branch = diary_branch(db, actor)
    if body.holiday_date is None:
        raise _required("holiday_date", "Date")
    row = Holiday(
        organisation_id=actor.organisation_id,
        branch_id=branch.id,
        holiday_date=body.holiday_date,
        name=_holiday_name(body.name),
        is_active=True,
    )
    return _holiday_saved(db, actor, row)


def edit_holiday(db: Session, actor: Actor, holiday_id: int, body: HolidayEditIn) -> dict[str, Any]:
    row = _holiday_for(db, actor, holiday_id)
    check_version(row, body.version)
    given = body.model_fields_set
    if "holiday_date" in given and body.holiday_date is None:
        raise _required("holiday_date", "Date")
    values: dict[str, Any] = {}
    if body.holiday_date is not None:
        values["holiday_date"] = body.holiday_date
    if "name" in given:
        values["name"] = _holiday_name(body.name)
    return _holiday_saved(db, actor, row, values)


def set_holiday_active(
    db: Session, actor: Actor, holiday_id: int, version: int | None, *, active: bool
) -> dict[str, Any]:
    row = _holiday_for(db, actor, holiday_id)
    check_version(row, version)
    return _holiday_saved(db, actor, row, {"is_active": active})


# --- Doctors' leave (PRD req. 3) ------------------------------------------------------------------


def _leave_for(db: Session, actor: Actor, leave_id: int) -> DoctorLeave:
    visible = visible_doctor_ids(db, actor)
    row = db.scalar(
        scoped(select(DoctorLeave), DoctorLeave, actor).where(
            DoctorLeave.id == leave_id, _doctor_filter(DoctorLeave.doctor_id, visible)
        )
    )
    if row is None:
        raise NotFound("Record not found.")
    return row


def list_leave(
    db: Session,
    actor: Actor,
    day_from: date | None = None,
    day_to: date | None = None,
    doctor_id: int | None = None,
) -> dict[str, Any]:
    branch = diary_branch(db, actor)
    query = scoped(select(DoctorLeave), DoctorLeave, actor, branch_id=branch.id).where(
        _doctor_filter(DoctorLeave.doctor_id, visible_doctor_ids(db, actor))
    )
    if doctor_id is not None:
        query = query.where(DoctorLeave.doctor_id == doctor_id)
    if day_from is not None:
        query = query.where(DoctorLeave.date_to >= day_from)
    if day_to is not None:
        query = query.where(DoctorLeave.date_from <= day_to)
    rows = db.scalars(
        query.order_by(DoctorLeave.date_from, DoctorLeave.from_time.nulls_first(), DoctorLeave.id)
    ).all()
    names = _names(db, Doctor, (r.doctor_id for r in rows))
    return {"items": [_leave_out(r, names) for r in rows]}


def _check_leave_values(row: DoctorLeave) -> None:
    """Dates in order; part-day leave has both times, the first before the second, on one date."""
    if row.date_to < row.date_from:
        raise _invalid("The last day cannot be before the first day.", "invalid_dates", "date_to")
    if (row.from_time is None) != (row.to_time is None):
        field = "to_time" if row.to_time is None else "from_time"
        raise _invalid("Give both times for part-day leave, or neither.", "invalid_times", field)
    if row.from_time is not None and row.to_time is not None:
        if row.from_time >= row.to_time:
            raise _invalid("The end time must be after the start time.", "invalid_times", "to_time")
        if row.date_from != row.date_to:
            raise _invalid("Part-day leave covers one date only.", "invalid_times", "date_to")


def _check_no_overlap(db: Session, row: DoctorLeave) -> None:
    query = select(DoctorLeave).where(
        DoctorLeave.organisation_id == row.organisation_id,
        DoctorLeave.branch_id == row.branch_id,
        DoctorLeave.doctor_id == row.doctor_id,
        DoctorLeave.is_active.is_(True),
        DoctorLeave.date_from <= row.date_to,
        DoctorLeave.date_to >= row.date_from,
    )
    if row.id is not None:
        query = query.where(DoctorLeave.id != row.id)
    others = db.scalars(query)
    mine = _period(row)
    if any(rules.leave_overlaps(mine, _period(other)) for other in others):
        raise _invalid("This doctor already has leave in this period.", "leave_overlap", "date_from")


def _leave_saved(
    db: Session, actor: Actor, row: DoctorLeave, values: dict[str, Any] | None = None
) -> dict[str, Any]:
    def change() -> None:
        for field, value in (values or {}).items():
            setattr(row, field, value)
        _check_leave_values(row)
        db.add(row)
        if row.is_active:
            # Saves for one doctor and branch run one after the other, so two overlapping leaves
            # saved at once cannot both pass the check.
            _lock(db, "doctor_leave", row.organisation_id, row.doctor_id, row.branch_id)
            _check_no_overlap(db, row)
        _flush(db, _invalid("A value is not valid for this record.", "invalid_value", None))

    _write(db, row, change)
    names = _names(db, Doctor, [row.doctor_id])
    return {"leave": _leave_out(row, names), "clashes": _leave_clashes(db, actor, row)}


def add_leave(db: Session, actor: Actor, body: LeaveIn) -> dict[str, Any]:
    branch = diary_branch(db, actor)
    if body.doctor_id is None:
        raise _required("doctor_id", "Doctor")
    if body.date_from is None:
        raise _required("date_from", "From date")
    row = DoctorLeave(
        organisation_id=actor.organisation_id,
        branch_id=branch.id,
        doctor_id=body.doctor_id,
        date_from=body.date_from,
        date_to=body.date_to or body.date_from,
        from_time=body.from_time,
        to_time=body.to_time,
        reason=(body.reason or "").strip() or None,
        is_active=True,
    )
    _check_leave_values(row)
    doctor_at(db, actor, branch, body.doctor_id)
    return _leave_saved(db, actor, row)


def edit_leave(db: Session, actor: Actor, leave_id: int, body: LeaveEditIn) -> dict[str, Any]:
    row = _leave_for(db, actor, leave_id)
    check_version(row, body.version)
    given = body.model_fields_set
    values: dict[str, Any] = {}
    if "doctor_id" in given:
        if body.doctor_id is None:
            raise _required("doctor_id", "Doctor")
        if body.doctor_id != row.doctor_id:
            doctor_at(db, actor, diary_branch(db, actor, row.branch_id), body.doctor_id)
        values["doctor_id"] = body.doctor_id
    if "date_from" in given:
        if body.date_from is None:
            raise _required("date_from", "From date")
        values["date_from"] = body.date_from
    if "date_to" in given:
        values["date_to"] = body.date_to or values.get("date_from", row.date_from)
    for field in ("from_time", "to_time"):
        if field in given:
            values[field] = getattr(body, field)
    if "reason" in given:
        values["reason"] = (body.reason or "").strip() or None
    return _leave_saved(db, actor, row, values)


def set_leave_active(
    db: Session, actor: Actor, leave_id: int, version: int | None, *, active: bool
) -> dict[str, Any]:
    row = _leave_for(db, actor, leave_id)
    check_version(row, version)
    return _leave_saved(db, actor, row, {"is_active": active})


# --- Booking, reschedule, cancel and arrival (F-08-T2) -------------------------------------------
# Stubs: the tests are written first (task #57); the rules follow in the next commits.


def book(db: Session, actor: Actor, body: Any) -> dict[str, Any]:
    raise NotImplementedError


def reschedule(db: Session, actor: Actor, appointment_id: int, body: Any) -> dict[str, Any]:
    raise NotImplementedError


def cancel(db: Session, actor: Actor, appointment_id: int, body: Any) -> dict[str, Any]:
    raise NotImplementedError


def arrive(db: Session, actor: Actor, appointment_id: int, body: Any) -> dict[str, Any]:
    raise NotImplementedError


def arrived_today(db: Session, actor: Actor, doctor_id: int | None = None) -> dict[str, Any]:
    raise NotImplementedError


def appointment_details(db: Session, actor: Actor, appointment_id: int) -> dict[str, Any]:
    raise NotImplementedError

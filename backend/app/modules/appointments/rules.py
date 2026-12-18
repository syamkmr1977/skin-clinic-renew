"""Appointment rules without a database (F-08-T1). Stub: the rules arrive with the implementation."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

MOVES: dict[str, frozenset[str]] = {}


@dataclass(frozen=True)
class Timing:
    weekday: int
    start_time: time
    end_time: time
    slot_minutes: int | None = None
    break_start: time | None = None
    break_end: time | None = None
    valid_from: date | None = None
    valid_to: date | None = None


@dataclass(frozen=True)
class Slot:
    start: time
    end: time
    minutes: int


@dataclass(frozen=True)
class HolidayPeriod:
    id: int
    day: date
    name: str


@dataclass(frozen=True)
class LeavePeriod:
    id: int
    doctor_id: int
    date_from: date
    date_to: date
    from_time: time | None = None
    to_time: time | None = None


@dataclass(frozen=True)
class Block:
    kind: str
    id: int
    name: str | None


def slot_length(timing_minutes: int | None, doctor_minutes: int | None, default_minutes: int) -> int:
    return 0


def slots_for(
    timings: Iterable[Any], day: date, default_minutes: int, *, doctor_minutes: int | None = None
) -> list[Slot]:
    return []


def moment(day: date, at: time, zone: str) -> datetime:
    return datetime.combine(day, at, UTC)


def is_past(day: date, slot: Slot, zone: str, now: datetime) -> bool:
    return False


def blocked_by(
    doctor_id: int,
    day: date,
    start: time,
    end: time,
    holidays: Iterable[HolidayPeriod],
    leave: Iterable[LeavePeriod],
) -> Block | None:
    return None


def can_move(current: str, target: str) -> bool:
    return True

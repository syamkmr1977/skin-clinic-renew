"""Patient rules without a database (F-06-T1; tech spec #44 §Architecture, module layout).

One semantic authority for each rule, unit-tested directly in tests/test_patient_rules.py.
"""

from datetime import date


def normalise_mobile(value: str | None) -> str | None:
    raise NotImplementedError


def normalise_name(value: str | None) -> list[str]:
    raise NotImplementedError


def similar_names(first: str | None, second: str | None) -> bool:
    raise NotImplementedError


def date_of_birth_from_age(age: int, today: date) -> date:
    raise NotImplementedError


def age_on(date_of_birth: date | None, today: date) -> int | None:
    raise NotImplementedError


def same_birth(first: date | None, first_estimated: bool, second: date | None, second_estimated: bool) -> bool:
    raise NotImplementedError

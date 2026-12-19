"""Journey rules without a database (F-10-T1; PRD #62 req. 2, 3, 3a, 6, 21; tech spec #62 §Testing T1;
inv#9): the statuses and their display order, the moves table with the permission each move needs,
the start-date bound, the treatment-required rule and the planned-sessions bound."""

from datetime import date, timedelta
from itertools import product

import pytest

from app.core.permissions import PERMISSIONS
from app.modules.journeys import rules

A, H, C, D = rules.ACTIVE, rules.ON_HOLD, rules.COMPLETED, rules.DISCONTINUED

# (from, to) -> the one action that makes the move, and the permission it needs.
ALLOWED = {
    (A, H): ("hold", "journeys.edit"),
    (H, A): ("resume", "journeys.edit"),
    (A, C): ("complete", "journeys.close"),
    (H, C): ("complete", "journeys.close"),
    (A, D): ("discontinue", "journeys.cancel"),
    (H, D): ("discontinue", "journeys.cancel"),
    (C, A): ("reopen", "journeys.reopen"),
    (D, A): ("reopen", "journeys.reopen"),
}


def test_the_four_statuses_with_labels_in_display_order():
    assert rules.STATUSES == (A, H, C, D)
    assert rules.STATUS_LABELS == {
        A: "Active", H: "On hold", C: "Completed", D: "Discontinued"
    }  # fmt: skip
    assert sorted([D, C, H, A], key=rules.status_rank) == [A, H, C, D]
    assert len({rules.status_rank(s) for s in rules.STATUSES}) == 4


@pytest.mark.parametrize(("source", "target"), list(product(rules.STATUSES, rules.STATUSES)))
def test_every_pair_of_statuses_is_allowed_or_refused_by_the_table(source, target):
    moves = rules.moves_between(source, target)
    if (source, target) in ALLOWED:
        action, permission = ALLOWED[(source, target)]
        assert [m.action for m in moves] == [action]
        assert moves[0].permission == permission
        assert rules.move_for(source, action) == moves[0]
    else:
        assert moves == ()


def test_completed_and_discontinued_reach_active_only_by_reopen():
    for closed in (C, D):
        assert [m.action for m in rules.moves_between(closed, A)] == ["reopen"]
        for action in ("hold", "resume", "complete", "discontinue"):
            assert rules.move_for(closed, action) is None, (closed, action)
        assert rules.moves_between(closed, H) == ()
    assert rules.moves_between(C, D) == () and rules.moves_between(D, C) == ()


def test_each_move_names_its_permission_event_and_required_text():
    assert set(rules.MOVES) == {"hold", "resume", "complete", "discontinue", "reopen"}
    expected = {
        "hold": ("journeys.edit", "held", None, H),
        "resume": ("journeys.edit", "resumed", None, A),
        "complete": ("journeys.close", "completed", "notes", C),
        "discontinue": ("journeys.cancel", "discontinued", "notes", D),
        "reopen": ("journeys.reopen", "reopened", "reason", A),
    }
    for action, (permission, event, text_field, to) in expected.items():
        move = rules.MOVES[action]
        assert (move.permission, move.event, move.text_field, move.to) == (permission, event, text_field, to)
        assert move.permission in PERMISSIONS
        assert move.event in rules.EVENT_KINDS


def test_a_move_not_in_the_table_is_refused():
    assert rules.move_for(A, "resume") is None
    assert rules.move_for(H, "hold") is None
    assert rules.move_for(A, "reopen") is None
    assert rules.move_for(A, "unknown") is None


def test_only_open_journeys_are_editable():
    assert [s for s in rules.STATUSES if rules.editable(s)] == [A, H]


TODAY = date(2026, 12, 19)


@pytest.mark.parametrize(
    ("start", "max_days", "ok"),
    [
        (TODAY, 0, True),  # the limit 0 allows today
        (TODAY + timedelta(days=1), 0, False),  # one day past the limit 0
        (TODAY - timedelta(days=1), 0, True),
        (TODAY + timedelta(days=30), 30, True),  # at the limit
        (TODAY + timedelta(days=31), 30, False),  # one day past it
        (TODAY - timedelta(days=3650), 30, True),  # no lower bound
    ],
)
def test_the_start_date_bound(start, max_days, ok):
    assert rules.start_date_ok(start, TODAY, max_days) is ok


def test_the_treatment_is_required_only_while_the_setting_is_on():
    assert rules.treatment_required(True, None) is True
    assert rules.treatment_required(True, 5) is False
    assert rules.treatment_required(False, None) is False
    assert rules.treatment_required(False, 5) is False


@pytest.mark.parametrize(("value", "ok"), [(None, True), (1, True), (6, True), (999, True), (0, False),
                                           (-1, False), (1000, False)])  # fmt: skip
def test_planned_sessions_are_empty_or_one_to_the_cap(value, ok):
    assert rules.planned_sessions_ok(value) is ok

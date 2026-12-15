"""Alert rules: 5% drop from the reference, crossing the target, never the same price twice."""

from dataclasses import replace

import pytest

from app.alerts import AlertState, evaluate, start_state, with_target


def run(state, *prices):
    """Feed prices in order; return the final state and the list of (reasons, old, new, percent)."""
    fired = []
    for price in prices:
        state, decision = evaluate(state, price)
        if decision:
            fired.append((decision.reasons, decision.old_price, decision.new_price, decision.percent))
    return state, fired


# --- start ----------------------------------------------------------------------

def test_reference_is_the_price_when_marked():
    state = start_state(current=100_000, target=None)
    assert state.reference_price == 100_000
    assert state.target_armed is True


def test_target_already_reached_when_marked_does_not_fire_until_it_crosses_again():
    state = start_state(current=80_000, target=90_000)
    assert state.target_armed is False
    _, fired = run(state, 85_000, 80_000)
    assert fired == []
    _, fired = run(state, 95_000, 89_000)
    assert [f[0] for f in fired] == [("objetivo",)]


def test_marked_while_out_of_stock_takes_first_price_as_reference_without_alert():
    state = start_state(current=None, target=None)
    state, fired = run(state, 50_000)
    assert fired == [] and state.reference_price == 50_000


# --- 5% drop --------------------------------------------------------------------

def test_drop_of_exactly_5_percent_alerts():
    _, fired = run(start_state(100_000, None), 95_000)
    assert fired == [(("baja",), 100_000, 95_000, 5)]


def test_drop_just_under_5_percent_does_not_alert():
    _, fired = run(start_state(100_000, None), 95_001)
    assert fired == []


def test_rounding_uses_integers_not_floats():
    # 5% of 99.990 is 4.999,5: 94.990 is a drop of 5,0005% -> alerts; 94.991 is 4,9995% -> does not.
    assert run(start_state(99_990, None), 94_990)[1] != []
    assert run(start_state(99_990, None), 94_991)[1] == []


def test_reference_moves_to_the_price_of_the_last_alert():
    state, fired = run(start_state(100_000, None), 94_000, 92_000, 89_300)
    # 94.000 alerts (-6%). 92.000 is only -2,1% from 94.000. 89.300 is -5% from 94.000.
    assert [(f[1], f[2]) for f in fired] == [(100_000, 94_000), (94_000, 89_300)]
    assert state.reference_price == 89_300


def test_slow_decline_alerts_once_the_total_reaches_5_percent():
    _, fired = run(start_state(100_000, None), 99_000, 98_000, 97_000, 96_000, 95_000)
    assert fired == [(("baja",), 100_000, 95_000, 5)]


def test_rise_does_not_move_the_reference():
    _, fired = run(start_state(100_000, None), 120_000, 114_000)
    assert fired == []  # 114.000 is above the reference of 100.000


# --- target -----------------------------------------------------------------------

def test_crossing_the_target_alerts_even_if_the_drop_is_small():
    _, fired = run(start_state(100_000, 99_000), 98_990)
    assert fired == [(("objetivo",), 100_000, 98_990, 1)]


def test_target_alerts_once_and_rearms_only_above_the_target():
    state = start_state(100_000, 90_000)
    state, fired = run(state, 89_000, 88_000, 90_000, 87_000)
    # 89.000 crosses (and is 11% below 100.000). 88.000 and 87.000 stay below
    # (90.000 is not above the target), and neither is 5% below 89.000.
    assert [f[0] for f in fired] == [("baja", "objetivo")]
    state, fired = run(state, 90_001, 89_500)
    assert [(f[0], f[2]) for f in fired] == [(("objetivo",), 89_500)]


def test_drop_and_target_at_once_is_one_alert_with_both_reasons():
    _, fired = run(start_state(100_000, 95_000), 94_000)
    assert fired == [(("baja", "objetivo"), 100_000, 94_000, 6)]


def test_target_alert_after_a_rise_compares_with_the_last_price_seen():
    # Marked at 80.000 under a 90.000 target, then it rises and falls back under the target.
    state = start_state(80_000, 90_000)
    _, fired = run(state, 95_000, 85_000)
    assert fired == [(("objetivo",), 95_000, 85_000, 10)]


# --- never twice the same price ------------------------------------------------------

def test_same_price_is_never_alerted_twice_in_a_row():
    state = start_state(100_000, 90_000)
    state, fired = run(state, 89_000, 95_000, 89_000)
    # The second crossing comes back to the price already alerted: no new alert.
    assert [f[2] for f in fired] == [89_000]
    assert state.last_alert_price == 89_000


def test_repeated_readings_of_the_same_price_do_not_repeat_the_alert():
    _, fired = run(start_state(100_000, None), 90_000, 90_000, 90_000)
    assert len(fired) == 1


# --- no stock / no price ----------------------------------------------------------------

@pytest.mark.parametrize("missing", [None, 0, -1])
def test_out_of_stock_or_invalid_price_is_not_a_drop_and_changes_nothing(missing):
    state = start_state(100_000, 90_000)
    after, fired = run(state, missing)
    assert fired == [] and after == state


def test_coming_back_in_stock_at_the_same_price_is_not_a_drop():
    _, fired = run(start_state(100_000, None), None, 100_000)
    assert fired == []


# --- changing the target ------------------------------------------------------------------

def test_new_target_above_current_price_is_armed_below_is_not():
    state = start_state(100_000, None)
    assert with_target(state, 90_000, current=100_000).target_armed is True
    assert with_target(state, 120_000, current=100_000).target_armed is False
    assert with_target(state, None, current=100_000).target_price is None


def test_state_is_immutable():
    state = AlertState(reference_price=100, target_price=None, target_armed=True, last_price=100, last_alert_price=None)
    evaluate(state, 50)
    assert state == replace(state)
    assert state.reference_price == 100

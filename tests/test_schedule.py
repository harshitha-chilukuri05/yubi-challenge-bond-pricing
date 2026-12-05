from datetime import date
from fractions import Fraction

import pytest
from hypothesis import given, settings

from bondengine import Bond, DayCount
from bondengine.schedule import add_months, is_month_end

from .strategies import bonds_with_settle


def test_add_months_never_drifts():
    start = date(2024, 1, 31)
    seq = [add_months(start, k, eom=False) for k in range(13)]
    assert seq[1] == date(2024, 2, 29) and seq[2] == date(2024, 3, 31)  # anchor-based, no drift
    eom = [add_months(date(2023, 2, 28), k, eom=True) for k in range(4)]
    assert eom == [date(2023, 2, 28), date(2023, 3, 31), date(2023, 4, 30), date(2023, 5, 31)]


def test_regular_schedule_shape():
    b = Bond(date(2024, 3, 15), date(2029, 3, 15), 0.05, 2, DayCount.ACT_ACT_ICMA)
    ps = b.periods
    assert len(ps) == 10 and all(p.regular for p in ps)
    assert ps[0].start == b.issue_date and ps[-1].end == b.maturity_date
    assert all(c == Fraction(5, 2) for c in b.coupon_amounts)


def test_short_front_stub():
    b = Bond(date(2026, 3, 3), date(2031, 6, 15), 0.05, 2, DayCount.ACT_ACT_ICMA)
    p0 = b.periods[0]
    assert not p0.regular and p0.end == date(2026, 6, 15)
    # 104 days of a 182-day notional period, semi-annual 5% coupon
    assert b.coupon_amounts[0] == Fraction(5, 2) * Fraction(104, 182)


def test_long_front_stub_spans_two_notional_periods():
    b = Bond(date(2026, 3, 3), date(2031, 6, 15), 0.05, 2, DayCount.ACT_ACT_ICMA,
             first_coupon_date=date(2026, 12, 15))
    p0 = b.periods[0]
    assert len(p0.notionals) == 2 and not p0.regular
    assert b.coupon_amounts[0] == Fraction(5, 2) * (1 + Fraction(104, 182))


def test_back_stub_forward_generation():
    b = Bond(date(2026, 3, 3), date(2031, 6, 15), 0.05, 2, DayCount.ACT_ACT_ICMA, stub="forward")
    assert b.periods[0].regular and not b.periods[-1].regular
    assert b.periods[-1].end == date(2031, 6, 15)


def test_off_cycle_first_coupon_rejected():
    with pytest.raises(ValueError, match="cycle"):
        Bond(date(2026, 3, 3), date(2031, 6, 15), 0.05, 2, first_coupon_date=date(2026, 11, 1)).periods


@pytest.mark.parametrize("kwargs", [
    dict(maturity_date=date(2020, 1, 1)),
    dict(coupon_rate=-0.01), dict(coupon_rate=1.5), dict(frequency=3),
    dict(frequency=0, coupon_rate=0.05), dict(redemption=0), dict(ex_coupon_days=-1),
])
def test_invalid_term_sheets(kwargs):
    base = dict(issue_date=date(2024, 1, 1), maturity_date=date(2030, 1, 1), coupon_rate=0.05, frequency=2)
    base.update(kwargs)
    with pytest.raises(ValueError):
        Bond(**base)


@settings(max_examples=300, deadline=None)
@given(bonds_with_settle(allow_zero=False))
def test_schedule_invariants(bs):
    bond, _ = bs
    ps = bond.periods
    assert ps[0].start == bond.issue_date
    assert ps[-1].end == bond.maturity_date
    for a, b in zip(ps[:-1], ps[1:]):
        assert a.end == b.start                       # contiguous, no gaps/overlaps
    for p in ps:
        assert p.start < p.end
        assert p.payment >= p.end or p.payment.month == p.end.month  # roll stays sane
        full = p.period_count(p.start, p.end, bond.day_count)
        if p.regular:
            assert full == 1
        assert 0 < full < bond.frequency + 2          # stubs bounded
        # notional periods fully cover the accrual period
        assert p.notionals[0][0] <= p.start and p.notionals[-1][1] >= p.end
    if bond.end_of_month and is_month_end(bond.maturity_date) and bond.stub == "backward":
        assert all(is_month_end(p.end) for p in ps[1:])

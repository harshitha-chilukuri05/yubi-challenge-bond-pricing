"""Core numerical invariants of the pricing kernel."""
import math
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondengine import Bond, DayCount, price_from_yield, yield_from_price
from bondengine.bond import clear_caches
from bondengine.pricing import PRICE_TOL, dirty_price, risk, solve_yield
from bondengine.reference import dirty_price_exact
from bondengine.schedule import add_months

from .strategies import bonds_with_settle, yields

TEXTBOOK = Bond(date(2020, 1, 15), date(2025, 1, 15), 0.06, 2, DayCount.THIRTY_360)


# ------------------------------------------------------------ reference values
def test_textbook_price():
    # 5y 6% semi-annual bond at 8% yield: 91.889 (Fabozzi)
    r = price_from_yield(TEXTBOOK, date(2020, 1, 15), 0.08)
    assert r.clean_price == pytest.approx(91.8891042206, abs=1e-9)
    assert r.accrued_interest == 0.0


def test_zero_coupon_closed_form():
    z = Bond(date(2026, 1, 1), date(2031, 1, 1), 0.0, 0, DayCount.ACT_365F)
    s = date(2026, 6, 1)
    t = (date(2031, 1, 1) - s).days / 365
    assert price_from_yield(z, s, 0.07).clean_price == pytest.approx(100 / 1.07 ** t, rel=1e-15)
    assert risk(z.cashflows(s), 0.07).macaulay_duration == pytest.approx(t, rel=1e-14)


def test_india_gsec_accrued_30_360():
    b = Bond(date(2023, 8, 14), date(2033, 8, 14), 0.0718, 2, DayCount.THIRTY_360, calendar="IN")
    cf = b.cashflows(date(2026, 12, 7))
    # 113 days (30/360) since 14-Aug-2026 at 7.18%
    assert float(cf.accrued) == pytest.approx(7.18 * 113 / 360, abs=1e-13)


# ---------------------------------------------------------- algebraic identities
@settings(max_examples=400, deadline=None)
@given(bonds_with_settle(), yields)
def test_clean_plus_accrued_equals_dirty(bs, y):
    bond, settle = bs
    r = price_from_yield(bond, settle, y)
    assert r.clean_price + r.accrued_interest == pytest.approx(r.dirty_price, abs=1e-12)
    assert sum(c.present_value for c in r.cashflows) == pytest.approx(r.dirty_price, rel=1e-12)


@settings(max_examples=400, deadline=None)
@given(bonds_with_settle(), yields)
def test_yield_price_round_trip(bs, y):
    bond, settle = bs
    cf = bond.cashflows(settle)
    assume(cf.times.max() > 1e-3)  # a flow due tomorrow carries ~no yield information
    p = price_from_yield(bond, settle, y)
    back = yield_from_price(bond, settle, p.clean_price)
    assert abs(dirty_price(cf, back.yield_to_maturity) - p.dirty_price) < PRICE_TOL
    if cf.times.max() > 0.25:
        assert back.yield_to_maturity == pytest.approx(y, abs=1e-9)


@settings(max_examples=300, deadline=None)
@given(st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)),
       st.sampled_from([1, 2, 4, 12]), st.integers(1, 120),
       st.sampled_from([DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360, DayCount.THIRTY_E_360]),
       st.floats(0.0, 0.2).map(lambda x: round(x, 5)), st.booleans(), st.data())
def test_par_bond_on_coupon_date(issue, freq, n, dc, coupon, eom, data):
    """Yield == coupon on a coupon date => clean price == 100 (regular schedule)."""
    maturity = add_months(issue, n * 12 // freq, eom)
    bond = Bond(issue, maturity, coupon, freq, dc, end_of_month=eom)
    assume(all(p.regular for p in bond.periods))
    k = data.draw(st.integers(0, len(bond.periods) - 1))
    settle = bond.periods[k].start
    r = price_from_yield(bond, settle, coupon)
    assert r.accrued_interest == 0
    assert r.clean_price == pytest.approx(100.0, abs=1e-9)


@settings(max_examples=300, deadline=None)
@given(bonds_with_settle(), yields)
def test_monotone_and_convex(bs, y):
    bond, settle = bs
    cf = bond.cashflows(settle)
    assume(cf.amounts.sum() > 0 and cf.times.max() > 0.01)
    h = 1e-3
    p_lo, p0, p_hi = dirty_price(cf, y - h), dirty_price(cf, y), dirty_price(cf, y + h)
    assert p_lo > p0 > p_hi                         # strictly decreasing
    assert p_lo + p_hi - 2 * p0 >= -1e-9 * p0       # convex


@settings(max_examples=300, deadline=None)
@given(bonds_with_settle(), yields)
def test_analytic_risk_matches_finite_difference(bs, y):
    bond, settle = bs
    cf = bond.cashflows(settle)
    assume(cf.amounts.sum() > 0 and cf.times.max() > 0.05)
    r = risk(cf, y)
    h = 1e-5
    p0, up, dn = dirty_price(cf, y), dirty_price(cf, y + h), dirty_price(cf, y - h)
    eff_dur = (dn - up) / (2 * h * p0)
    eff_cvx = (up + dn - 2 * p0) / (h * h * p0)
    assert r.modified_duration == pytest.approx(eff_dur, rel=1e-6, abs=1e-8)
    assert r.convexity == pytest.approx(eff_cvx, rel=1e-3, abs=1e-3)
    assert r.dv01 > 0
    # Macaulay duration never exceeds the last cash-flow time
    assert r.macaulay_duration <= cf.times.max() / cf.comp_freq + 1e-12


@settings(max_examples=250, deadline=None)
@given(bonds_with_settle(), yields)
def test_float_kernel_parity_with_50_digit_decimal(bs, y):
    bond, settle = bs
    cf = bond.cashflows(settle)
    exact = dirty_price_exact(cf, repr(y))
    fast = dirty_price(cf, y)
    assert abs(Decimal(repr(fast)) - exact) <= Decimal("1e-12") * max(Decimal(1), exact)


def test_determinism_bit_identical():
    b = Bond(date(2023, 8, 14), date(2053, 8, 14), 0.0731, 2, DayCount.THIRTY_360, calendar="IN")
    s = date(2026, 12, 7)
    runs = {price_from_yield(b, s, 0.0712).dirty_price.hex() for _ in range(20)}
    clear_caches()  # cold path (fresh schedule build) must give the same bits as warm path
    fresh = Bond(b.issue_date, b.maturity_date, b.coupon_rate, b.frequency, b.day_count, calendar="IN")
    runs.add(price_from_yield(fresh, s, 0.0712).dirty_price.hex())
    assert len(runs) == 1


# ------------------------------------------------------------- settlement edges
def test_accrued_resets_on_coupon_date_and_is_full_just_before():
    b = Bond(date(2024, 3, 15), date(2029, 3, 15), 0.06, 2, DayCount.THIRTY_360)
    assert float(b.cashflows(date(2026, 9, 15)).accrued) == 0.0
    assert float(b.cashflows(date(2026, 9, 14)).accrued) == pytest.approx(3.0 * 179 / 180, abs=1e-14)


def test_ex_coupon_dirty_price_gap_equals_pv_of_coupon():
    cum = Bond(date(2021, 12, 15), date(2031, 12, 15), 0.045, 2, DayCount.ACT_ACT_ICMA)
    ex = Bond(date(2021, 12, 15), date(2031, 12, 15), 0.045, 2, DayCount.ACT_ACT_ICMA, ex_coupon_days=7)
    s, y = date(2026, 12, 7), 0.041
    cf_c, cf_e = cum.cashflows(s), ex.cashflows(s)
    assert cf_e.ex_coupon and not cf_c.ex_coupon
    assert cf_e.accrued < 0
    gap = dirty_price(cf_c, y) - dirty_price(cf_e, y)
    assert gap == pytest.approx(2.25 * (1 + y / 2) ** -cf_c.times[0], abs=1e-12)
    # clean prices differ only by the time value of the withheld coupon
    df = (1 + y / 2) ** -cf_c.times[0]
    clean_gap = (dirty_price(cf_e, y) - float(cf_e.accrued)) - (dirty_price(cf_c, y) - float(cf_c.accrued))
    assert clean_gap == pytest.approx(2.25 * (1 - df), abs=1e-12)


@pytest.mark.parametrize("settle", [date(2019, 12, 31), date(2025, 1, 15), date(2030, 1, 1)])
def test_settlement_outside_life_rejected(settle):
    with pytest.raises(ValueError):
        TEXTBOOK.cashflows(settle)


@pytest.mark.parametrize("bad", [0.0, -5.0, math.nan, math.inf])
def test_bad_prices_rejected(bad):
    with pytest.raises(ValueError):
        yield_from_price(TEXTBOOK, date(2021, 3, 1), bad)


def test_yield_below_domain_rejected():
    with pytest.raises(ValueError):
        price_from_yield(TEXTBOOK, date(2021, 3, 1), -2.5)


@pytest.mark.parametrize("price", [0.01, 1.0, 20.0, 180.0, 400.0, 2000.0])
def test_solver_survives_extreme_prices(price):
    long = Bond(date(2021, 11, 11), date(2061, 4, 6), 0.00437, 2, DayCount.ACT_360, calendar="US-GOVT")
    for bond in (TEXTBOOK, long):
        s = date(2022, 1, 3)
        cf = bond.cashflows(s)
        y, it = solve_yield(cf, price + cf.accrued_float)
        assert it <= 40
        assert dirty_price(cf, y) == pytest.approx(price + cf.accrued_float, rel=1e-12)


def test_one_day_before_maturity():
    s = TEXTBOOK.maturity_date - timedelta(days=1)
    r = price_from_yield(TEXTBOOK, s, 0.05)
    assert r.dirty_price == pytest.approx(103.0, rel=1e-3)
    assert len(r.cashflows) == 1


def test_negative_yield_premium():
    b = Bond(date(2019, 5, 15), date(2029, 5, 15), 0.0, 1, DayCount.ACT_ACT_ICMA, calendar="TARGET")
    r = price_from_yield(b, date(2020, 6, 1), -0.005)
    assert r.clean_price > 100
    assert np.isfinite(r.risk.convexity)

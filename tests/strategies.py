"""Hypothesis strategies generating random (but valid) term sheets."""
from __future__ import annotations

from datetime import date, timedelta

from hypothesis import strategies as st

from bondengine import Bond, DayCount

DAY_COUNTS = list(DayCount)
CALENDARS = ["WEEKENDS", "US-GOVT", "IN", "TARGET"]


@st.composite
def bonds_with_settle(draw, allow_zero: bool = True, max_years: int = 40):
    issue = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)))
    tenor_days = draw(st.integers(min_value=35, max_value=365 * max_years))
    maturity = issue + timedelta(days=tenor_days)
    freq = draw(st.sampled_from([0, 1, 2, 4, 12] if allow_zero else [1, 2, 4, 12]))
    coupon = 0.0 if freq == 0 else draw(st.floats(min_value=0.0, max_value=0.2,
                                                  allow_nan=False).map(lambda x: round(x, 5)))
    bond = Bond(
        issue, maturity, coupon, freq, draw(st.sampled_from(DAY_COUNTS)),
        calendar=draw(st.sampled_from(CALENDARS)),
        end_of_month=draw(st.booleans()),
        stub=draw(st.sampled_from(["backward", "forward"])) if freq else "backward",
        ex_coupon_days=draw(st.sampled_from([0, 0, 0, 5])) if freq else 0,
    )
    settle = issue + timedelta(days=draw(st.integers(min_value=0, max_value=tenor_days - 1)))
    return bond, settle


yields = st.floats(min_value=-0.02, max_value=0.35, allow_nan=False, allow_infinity=False)

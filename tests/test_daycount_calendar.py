from datetime import date, timedelta
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from bondengine.calendar import BusinessDayConvention as BDC
from bondengine.calendar import HolidayCalendar
from bondengine.daycount import DayCount, year_fraction


# ---------------------------------------------------------------- day counts
@pytest.mark.parametrize("d1,d2,dc,expected", [
    # ISDA 2006 / standard published examples
    (date(2003, 11, 1), date(2004, 5, 1), DayCount.ACT_ACT_ISDA, Fraction(61, 365) + Fraction(121, 366)),
    (date(2007, 1, 31), date(2007, 2, 28), DayCount.THIRTY_360, Fraction(28, 360)),
    (date(2007, 1, 31), date(2007, 3, 31), DayCount.THIRTY_360, Fraction(60, 360)),
    (date(2007, 2, 28), date(2007, 3, 31), DayCount.THIRTY_360, Fraction(33, 360)),
    (date(2007, 2, 28), date(2007, 3, 31), DayCount.THIRTY_E_360, Fraction(32, 360)),
    (date(2007, 8, 31), date(2008, 2, 29), DayCount.THIRTY_E_360, Fraction(179, 360)),
    (date(2024, 1, 1), date(2024, 7, 1), DayCount.ACT_360, Fraction(182, 360)),
    (date(2024, 1, 1), date(2024, 7, 1), DayCount.ACT_365F, Fraction(182, 365)),
    (date(2023, 7, 1), date(2025, 7, 1), DayCount.ACT_ACT_ISDA,
     Fraction(184, 365) + 1 + Fraction(181, 365)),
])
def test_known_year_fractions(d1, d2, dc, expected):
    assert year_fraction(d1, d2, dc) == expected


def test_isda_known_decimal():
    assert float(year_fraction(date(2003, 11, 1), date(2004, 5, 1), "ACT/ACT ISDA")) == \
        pytest.approx(0.497724380567, abs=1e-12)


@pytest.mark.parametrize("alias,dc", [("Actual/360", DayCount.ACT_360), ("ACT/365", DayCount.ACT_365F),
                                      ("act/act", DayCount.ACT_ACT_ICMA), ("30/360 US", DayCount.THIRTY_360),
                                      ("Eurobond", DayCount.THIRTY_E_360), ("isda", DayCount.ACT_ACT_ISDA)])
def test_aliases(alias, dc):
    assert DayCount.parse(alias) is dc


def test_unknown_daycount_rejected():
    with pytest.raises(ValueError):
        DayCount.parse("ACT/999")


dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2080, 12, 31))


@given(dates, dates, st.sampled_from(list(DayCount)))
def test_antisymmetry(a, b, dc):
    assert year_fraction(a, b, dc) == -year_fraction(b, a, dc)


@given(dates, dates, dates, st.sampled_from([DayCount.ACT_ACT_ISDA, DayCount.ACT_360, DayCount.ACT_365F]))
def test_actual_conventions_are_additive(a, b, c, dc):
    a, b, c = sorted([a, b, c])
    assert year_fraction(a, b, dc) + year_fraction(b, c, dc) == year_fraction(a, c, dc)


@given(dates, st.integers(0, 3650))
def test_act_act_isda_within_one_day_of_years(a, n):
    b = a + timedelta(days=n)
    yf = year_fraction(a, b, DayCount.ACT_ACT_ISDA)
    assert abs(yf - Fraction(n, 365)) <= Fraction(n, 365) * Fraction(1, 365) + Fraction(1, 365)


# ----------------------------------------------------------------- calendars
def test_us_rule_based_holidays_any_year():
    cal = HolidayCalendar("US-GOVT")
    assert cal.is_holiday(date(2026, 11, 26))      # Thanksgiving 2026
    assert cal.is_holiday(date(2027, 6, 18))       # Juneteenth (Sat) observed Friday
    assert cal.is_holiday(date(2033, 5, 30))       # Memorial Day 2033 (last Mon of May)
    assert not cal.is_holiday(date(2026, 11, 27))


def test_target_easter():
    cal = HolidayCalendar("TARGET")
    assert cal.is_holiday(date(2026, 4, 3)) and cal.is_holiday(date(2026, 4, 6))  # Good Fri / Easter Mon
    assert cal.is_holiday(date(2030, 4, 19))  # Good Friday 2030


def test_roll_conventions():
    cal = HolidayCalendar("WEEKENDS")
    sat = date(2026, 1, 31)  # Saturday, month end
    assert cal.adjust(sat, BDC.FOLLOWING) == date(2026, 2, 2)
    assert cal.adjust(sat, BDC.MODIFIED_FOLLOWING) == date(2026, 1, 30)
    assert cal.adjust(sat, BDC.PRECEDING) == date(2026, 1, 30)
    assert cal.adjust(date(2026, 8, 1), BDC.MODIFIED_PRECEDING) == date(2026, 8, 3)
    assert cal.adjust(sat, BDC.UNADJUSTED) == sat


def test_extra_holidays_and_business_day_arithmetic():
    cal = HolidayCalendar("IN", extra_holidays=[date(2026, 12, 8)])
    assert cal.add_business_days(date(2026, 12, 4), 1) == date(2026, 12, 7)
    assert cal.add_business_days(date(2026, 12, 7), 1) == date(2026, 12, 9)
    assert cal.add_business_days(date(2026, 12, 9), -2) == date(2026, 12, 4)
    assert not cal.is_business_day(date(2027, 1, 26))  # Republic Day


@given(dates, st.sampled_from(list(BDC)), st.sampled_from(["WEEKENDS", "US-GOVT", "IN", "TARGET"]))
def test_adjusted_dates_are_business_days_and_close(d, conv, name):
    cal = HolidayCalendar(name)
    out = cal.adjust(d, conv)
    if conv is not BDC.UNADJUSTED:
        assert cal.is_business_day(out)
        assert abs((out - d).days) <= 7
    if conv in (BDC.MODIFIED_FOLLOWING, BDC.MODIFIED_PRECEDING):
        assert out.month == d.month


def test_unknown_calendar():
    with pytest.raises(ValueError):
        HolidayCalendar("MARS")

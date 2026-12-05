"""Coupon schedule generation with stub handling and notional (quasi-coupon) periods.

Design rules
------------
* Every date is generated as ``anchor +/- k * months`` (never iteratively), so
  day-of-month never drifts (31 Jan -> 28 Feb -> 28 Mar bug is impossible).
* Each accrual period carries the *notional* regular periods that cover it. This
  makes short and long stubs first-class: ICMA year fractions and discount
  exponents are computed by summing over notional periods.
* Accrual uses unadjusted dates; payments use business-day-adjusted dates
  (standard for fixed-rate bonds).
"""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from .calendar import BusinessDayConvention, HolidayCalendar
from .daycount import DayCount, day_count_days, year_fraction


_DIM = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def days_in_month(y: int, m: int) -> int:
    if m == 2 and _cal.isleap(y):
        return 29
    return _DIM[m - 1]


def is_month_end(d: date) -> bool:
    return d.day == days_in_month(d.year, d.month)


def add_months(d: date, months: int, eom: bool = False) -> date:
    total = d.year * 12 + (d.month - 1) + months
    y, m = divmod(total, 12)
    m += 1
    last = days_in_month(y, m)
    day = last if (eom and is_month_end(d)) else min(d.day, last)
    return date(y, m, day)


_ONE = Fraction(1)


@dataclass(frozen=True, slots=True)
class Period:
    start: date
    end: date
    payment: date
    notionals: tuple[tuple[date, date], ...]
    regular: bool

    def period_count(self, a: date, b: date, dc: DayCount) -> Fraction:
        """Number of regular periods between a and b (a<=b inside this period).

        Equals 1 for a full regular period, <1 for short stubs and >1 for long stubs.
        """
        if self.regular and a == self.start and b == self.end:
            return _ONE
        total = Fraction(0)
        for qs, qe in self.notionals:
            lo, hi = max(a, qs), min(b, qe)
            if hi > lo:
                num = day_count_days(lo, hi, dc)
                den = day_count_days(qs, qe, dc)
                total += Fraction(num, den)
        return total

    def year_fraction(self, a: date, b: date, dc: DayCount, freq: int) -> Fraction:
        if dc is DayCount.ACT_ACT_ICMA:
            return self.period_count(a, b, dc) / freq
        return year_fraction(a, b, dc)


def build_schedule(issue: date, maturity: date, freq: int, cal: HolidayCalendar,
                   bdc: BusinessDayConvention, eom: bool = True,
                   first_coupon: date | None = None, stub: str = "backward") -> tuple[Period, ...]:
    if maturity <= issue:
        raise ValueError("maturity must be after issue date")
    if freq not in (1, 2, 4, 12):
        raise ValueError("coupon frequency must be one of 1, 2, 4, 12")
    months = 12 // freq

    if stub == "backward":
        quasi = [maturity]
        k = 1
        while quasi[-1] > issue:
            quasi.append(add_months(maturity, -k * months, eom))
            k += 1
        quasi.reverse()  # ascending, quasi[0] <= issue
        if first_coupon is not None:
            if not (issue < first_coupon <= maturity):
                raise ValueError("first coupon date must lie in (issue, maturity]")
            if first_coupon not in quasi:
                # long front stub may need quasi dates before issue; check on-cycle only
                raise ValueError("first coupon date is not on the maturity coupon cycle")
            coupons = [q for q in quasi if q >= first_coupon]
        else:
            coupons = [q for q in quasi if q > issue]
    elif stub == "forward":
        if first_coupon is not None:
            raise ValueError("first_coupon_date is only supported with backward generation")
        quasi = [issue]
        k = 1
        while quasi[-1] < maturity:
            quasi.append(add_months(issue, k * months, eom))
            k += 1
        coupons = [q for q in quasi if issue < q < maturity] + [maturity]
    else:
        raise ValueError("stub must be 'backward' or 'forward'")

    quasi_set = set(quasi)
    bounds = [issue] + coupons
    periods = []
    j = 0  # pointer into quasi: both lists are sorted, so the scan is linear
    nq = len(quasi)
    for s, e in zip(bounds[:-1], bounds[1:]):
        while j + 1 < nq and quasi[j + 1] <= s:
            j += 1
        notionals = []
        i = j
        while i + 1 < nq and quasi[i] < e:
            notionals.append((quasi[i], quasi[i + 1]))
            i += 1
        notionals = tuple(notionals)
        regular = s in quasi_set and e in quasi_set and len(notionals) == 1 \
            and notionals[0] == (s, e)
        periods.append(Period(s, e, cal.adjust(e, bdc), notionals, regular))
    return tuple(periods)

"""Term sheet model and settlement-date cash-flow projection."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
import os
from bisect import bisect_right
from functools import cached_property, lru_cache

import numpy as np

from .calendar import BusinessDayConvention, HolidayCalendar
from .daycount import DayCount, year_fraction
from .schedule import Period, build_schedule


@dataclass(frozen=True)
class Bond:
    """A fixed-rate (or zero-coupon) bullet bond. Amounts are per 100 face."""

    issue_date: date
    maturity_date: date
    coupon_rate: float                  # decimal, 0.0718 == 7.18 %
    frequency: int = 2                  # 0 = zero coupon, 1, 2, 4, 12
    day_count: DayCount = DayCount.ACT_ACT_ICMA
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: str = "WEEKENDS"
    redemption: float = 100.0
    end_of_month: bool = True
    first_coupon_date: date | None = None
    stub: str = "backward"
    ex_coupon_days: int = 0             # business days before payment
    settlement_days: int = 1
    extra_holidays: tuple[date, ...] = field(default_factory=tuple)
    identifier: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "day_count", DayCount.parse(self.day_count))
        object.__setattr__(self, "business_day_convention",
                           BusinessDayConvention(self.business_day_convention))
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be after issue_date")
        if not (0.0 <= self.coupon_rate < 1.0):
            raise ValueError("coupon_rate must be a decimal in [0, 1)")
        if self.frequency not in (0, 1, 2, 4, 12):
            raise ValueError("frequency must be 0 (zero coupon), 1, 2, 4 or 12")
        if self.frequency == 0 and self.coupon_rate != 0.0:
            raise ValueError("zero-coupon bond must have coupon_rate 0")
        if self.redemption <= 0:
            raise ValueError("redemption must be positive")
        if self.ex_coupon_days < 0 or self.settlement_days < 0:
            raise ValueError("ex_coupon_days and settlement_days must be >= 0")

    # ------------------------------------------------------------------ schedule
    @cached_property
    def holiday_calendar(self) -> HolidayCalendar:
        return HolidayCalendar(self.calendar, self.extra_holidays)

    @cached_property
    def periods(self) -> tuple[Period, ...]:
        return _periods_cached(self)

    def _build_periods(self) -> tuple[Period, ...]:
        if self.frequency == 0:
            cal = self.holiday_calendar
            return (Period(self.issue_date, self.maturity_date,
                           cal.adjust(self.maturity_date, self.business_day_convention),
                           ((self.issue_date, self.maturity_date),), True),)
        return build_schedule(self.issue_date, self.maturity_date, self.frequency,
                              self.holiday_calendar, self.business_day_convention,
                              self.end_of_month, self.first_coupon_date, self.stub)

    @cached_property
    def coupon_amounts(self) -> tuple[Fraction, ...]:
        if self.frequency == 0:
            return (Fraction(0),)
        c = self.coupon_fraction
        regular_amt = c / self.frequency
        fixed = self.day_count.fixed_regular_coupon
        out = []
        for p in self.periods:
            if p.regular and fixed:
                out.append(regular_amt)
            else:
                out.append(c * p.year_fraction(p.start, p.end, self.day_count, self.frequency))
        return tuple(out)

    @cached_property
    def period_ends(self) -> tuple[date, ...]:
        return tuple(p.end for p in self.periods)

    @cached_property
    def coupon_fraction(self) -> Fraction:
        """Annual coupon per 100 face as an exact rational (decimal-string based)."""
        return Fraction(repr(self.coupon_rate)) * 100

    @cached_property
    def redemption_fraction(self) -> Fraction:
        return Fraction(repr(self.redemption))

    def settlement_date(self, trade_date: date) -> date:
        return self.holiday_calendar.add_business_days(trade_date, self.settlement_days)

    # ---------------------------------------------------------------- cashflows
    def cashflows(self, settle: date) -> "CashflowSet":
        return _cashflows_cached(self, settle)


# Term sheets are immutable and hashable, so schedules and per-settlement
# projections are memoised. Repricing the same instrument intraday (the common
# case) then skips all calendar/day-count work and goes straight to the kernel.
# ~15 KB per cached instrument; 16k entries ~ 250 MB. Tune with YIELDFORGE_CACHE.
CACHE_SIZE = int(os.environ.get("YIELDFORGE_CACHE", "16384"))


@lru_cache(maxsize=CACHE_SIZE)
def _periods_cached(bond: Bond) -> tuple[Period, ...]:
    return bond._build_periods()


@lru_cache(maxsize=CACHE_SIZE)
def _cashflows_cached(bond: Bond, settle: date) -> "CashflowSet":
    return _project(bond, settle)


def clear_caches() -> None:
    _periods_cached.cache_clear()
    _cashflows_cached.cache_clear()


@dataclass(frozen=True)
class CashflowSet:
    """Everything the pricing kernel needs, pre-reduced to arrays.

    `times` are discount exponents in compounding periods (exact rationals,
    converted once to float64). The kernel is then a pure function of yield.
    """

    bond: Bond
    settle: date
    comp_freq: int
    accrued: Fraction
    times_exact: tuple[Fraction, ...]
    amounts_exact: tuple[Fraction, ...]
    accrual_start: tuple[date, ...]
    accrual_end: tuple[date, ...]
    payment_dates: tuple[date, ...]
    ex_coupon: bool
    current_period: int

    @cached_property
    def times(self) -> np.ndarray:
        return np.array([float(t) for t in self.times_exact], dtype=np.float64)

    @cached_property
    def amounts(self) -> np.ndarray:
        return np.array([float(a) for a in self.amounts_exact], dtype=np.float64)

    @property
    def accrued_float(self) -> float:
        return float(self.accrued)


def _project(bond: Bond, settle: date) -> CashflowSet:
    if settle < bond.issue_date:
        raise ValueError("settlement date is before issue date")
    if settle >= bond.maturity_date:
        raise ValueError("settlement date must be before maturity")
    dc = bond.day_count
    periods = bond.periods

    if bond.frequency == 0:
        p = periods[0]
        t = year_fraction(settle, bond.maturity_date, dc)
        return CashflowSet(bond, settle, 1, Fraction(0), (t,),
                           (bond.redemption_fraction,),
                           (p.start,), (p.end,), (p.payment,), False, 0)

    # period containing settle: start <= settle < end (settle on coupon date -> next period)
    k = bisect_right(bond.period_ends, settle)
    cur = periods[k]
    coupons = bond.coupon_amounts
    c = bond.coupon_fraction

    if cur.regular and dc.fixed_regular_coupon:
        accrued = coupons[k] * cur.period_count(cur.start, settle, dc)
    else:
        accrued = c * cur.year_fraction(cur.start, settle, dc, bond.frequency)

    ex = False
    if bond.ex_coupon_days > 0:
        ex_date = bond.holiday_calendar.add_business_days(cur.payment, -bond.ex_coupon_days)
        if settle >= ex_date:
            ex = True
            accrued -= coupons[k]  # negative accrued: buyer does not receive this coupon

    redemption = bond.redemption_fraction
    times, amounts = [], []
    t = cur.period_count(settle, cur.end, dc)
    for j in range(k, len(periods)):
        if j > k:
            p = periods[j]
            t += p.period_count(p.start, p.end, dc)
        amt = Fraction(0) if (j == k and ex) else coupons[j]
        if j == len(periods) - 1:
            amt += redemption
        # zero amounts are kept (PV contribution 0) so arrays align 1:1 with periods
        times.append(t)
        amounts.append(amt)
    sl = periods[k:]
    return CashflowSet(bond, settle, bond.frequency, accrued, tuple(times), tuple(amounts),
                       tuple(p.start for p in sl), tuple(p.end for p in sl),
                       tuple(p.payment for p in sl), ex, k)

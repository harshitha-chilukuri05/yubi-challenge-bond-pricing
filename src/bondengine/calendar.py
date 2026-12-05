"""Business-day calendars and date-roll conventions.

Calendars are rule-based (no hardcoded date tables) so they generalise to any year.
Custom holiday lists can be layered on top of any calendar at runtime.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta
from enum import Enum
from functools import lru_cache
from typing import Iterable


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"
    MODIFIED_PRECEDING = "MODIFIED_PRECEDING"


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th (1-based) given weekday of a month; n=-1 means last."""
    if n > 0:
        first = date(year, month, 1)
        offset = (weekday - first.weekday()) % 7
        return first + timedelta(days=offset + 7 * (n - 1))
    last = date(year, month, _cal.monthrange(year, month)[1])
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _observed(d: date) -> date:
    """US federal observance: Saturday -> Friday, Sunday -> Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=256)
def _us_govt_holidays(year: int) -> frozenset[date]:
    h = {
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 1, 0, 3),   # MLK day
        _nth_weekday(year, 2, 0, 3),   # Presidents day
        _nth_weekday(year, 5, 0, -1),  # Memorial day
        _observed(date(year, 6, 19)),  # Juneteenth
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),   # Labor day
        _nth_weekday(year, 10, 0, 2),  # Columbus day
        _observed(date(year, 11, 11)),
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
        _observed(date(year, 12, 25)),
    }
    return frozenset(h)


@lru_cache(maxsize=256)
def _india_fixed_holidays(year: int) -> frozenset[date]:
    # Fixed-date national holidays only. Lunar-calendar holidays (Holi, Diwali, Eid...)
    # change every year and must be supplied via `extra_holidays` from an RBI/NSE feed.
    return frozenset({
        date(year, 1, 26),   # Republic Day
        date(year, 5, 1),    # Maharashtra Day (Mumbai settlement)
        date(year, 8, 15),   # Independence Day
        date(year, 10, 2),   # Gandhi Jayanti
        date(year, 12, 25),  # Christmas
    })


@lru_cache(maxsize=256)
def _target_holidays(year: int) -> frozenset[date]:
    # TARGET2: New Year, Good Friday, Easter Monday, Labour Day, Christmas, Boxing Day.
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = (h + l_ - 7 * m + 114) % 31 + 1
    easter = date(year, month, day)
    return frozenset({
        date(year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1),
        date(year, 5, 1), date(year, 12, 25), date(year, 12, 26),
    })


_RULES = {
    "WEEKENDS": lambda y: frozenset(),
    "US-GOVT": _us_govt_holidays,
    "IN": _india_fixed_holidays,
    "TARGET": _target_holidays,
}


class HolidayCalendar:
    """Weekend + rule-based holidays + optional caller-supplied extra holidays."""

    __slots__ = ("name", "_rule", "_extra", "_weekend")

    def __init__(self, name: str = "WEEKENDS", extra_holidays: Iterable[date] = (),
                 weekend: Iterable[int] = (5, 6)) -> None:
        key = name.upper()
        if key not in _RULES:
            raise ValueError(f"unknown calendar '{name}'; choose one of {sorted(_RULES)}")
        self.name = key
        self._rule = _RULES[key]
        self._extra = frozenset(extra_holidays)
        self._weekend = frozenset(weekend)

    def is_holiday(self, d: date) -> bool:
        return d in self._extra or d in self._rule(d.year)

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self._weekend and not self.is_holiday(d)

    def adjust(self, d: date, convention: BusinessDayConvention | str) -> date:
        conv = BusinessDayConvention(convention)
        if conv is BusinessDayConvention.UNADJUSTED or self.is_business_day(d):
            return d
        if conv in (BusinessDayConvention.FOLLOWING, BusinessDayConvention.MODIFIED_FOLLOWING):
            out = self._roll(d, 1)
            if conv is BusinessDayConvention.MODIFIED_FOLLOWING and out.month != d.month:
                out = self._roll(d, -1)
            return out
        out = self._roll(d, -1)
        if conv is BusinessDayConvention.MODIFIED_PRECEDING and out.month != d.month:
            out = self._roll(d, 1)
        return out

    def _roll(self, d: date, step: int) -> date:
        one = timedelta(days=step)
        while not self.is_business_day(d):
            d += one
        return d

    def add_business_days(self, d: date, n: int) -> date:
        step = 1 if n >= 0 else -1
        one = timedelta(days=step)
        remaining = abs(n)
        while remaining:
            d += one
            if self.is_business_day(d):
                remaining -= 1
        return d


def available_calendars() -> list[str]:
    return sorted(_RULES)

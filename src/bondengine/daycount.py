"""Day-count conventions computed in exact rational arithmetic.

Every year fraction is returned as a `fractions.Fraction`, so no rounding error is
introduced until the final float conversion. This keeps results bit-for-bit
deterministic across machines and lets the Decimal reference pricer share the
same inputs.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date
from enum import Enum
from fractions import Fraction


class DayCount(str, Enum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"
    THIRTY_360 = "30/360"        # ISDA 30/360 "Bond Basis"
    THIRTY_E_360 = "30E/360"     # Eurobond basis

    @classmethod
    def parse(cls, value: "DayCount | str") -> "DayCount":
        if isinstance(value, DayCount):
            return value
        key = value.strip().upper().replace("ACTUAL", "ACT").replace("FIXED", "F")
        aliases = {
            "ACT/365": cls.ACT_365F, "A365F": cls.ACT_365F, "ACT/365F": cls.ACT_365F,
            "ACT/360": cls.ACT_360, "A360": cls.ACT_360,
            "ACT/ACT": cls.ACT_ACT_ICMA, "ACT/ACT ICMA": cls.ACT_ACT_ICMA, "ICMA": cls.ACT_ACT_ICMA,
            "ACT/ACT ISMA": cls.ACT_ACT_ICMA,
            "ACT/ACT ISDA": cls.ACT_ACT_ISDA, "ISDA": cls.ACT_ACT_ISDA,
            "30/360": cls.THIRTY_360, "30/360 US": cls.THIRTY_360, "BOND BASIS": cls.THIRTY_360,
            "30E/360": cls.THIRTY_E_360, "EUROBOND": cls.THIRTY_E_360,
        }
        if key in aliases:
            return aliases[key]
        raise ValueError(f"unsupported day count '{value}'")

    @property
    def fixed_regular_coupon(self) -> bool:
        """Conventions where a regular period always pays exactly coupon/frequency."""
        return self in (DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360, DayCount.THIRTY_E_360)


def _thirty_360(d1: date, d2: date, euro: bool) -> int:
    y1, m1, dd1 = d1.year, d1.month, d1.day
    y2, m2, dd2 = d2.year, d2.month, d2.day
    if euro:
        dd1 = min(dd1, 30)
        dd2 = min(dd2, 30)
    else:
        if dd1 == 31:
            dd1 = 30
        if dd2 == 31 and dd1 >= 30:
            dd2 = 30
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (dd2 - dd1)


def day_count_days(d1: date, d2: date, dc: DayCount) -> int:
    """Numerator days under the convention (actual days for ACT conventions)."""
    if dc is DayCount.THIRTY_360:
        return _thirty_360(d1, d2, euro=False)
    if dc is DayCount.THIRTY_E_360:
        return _thirty_360(d1, d2, euro=True)
    return (d2 - d1).days


def year_fraction(d1: date, d2: date, dc: DayCount | str) -> Fraction:
    """Context-free year fraction (ICMA falls back to ACT/365F-like actual/actual ISDA
    when called without a reference period - use `Period.year_fraction` for ICMA)."""
    dc = DayCount.parse(dc)
    if d2 < d1:
        return -year_fraction(d2, d1, dc)
    if dc is DayCount.ACT_360:
        return Fraction((d2 - d1).days, 360)
    if dc is DayCount.ACT_365F:
        return Fraction((d2 - d1).days, 365)
    if dc in (DayCount.THIRTY_360, DayCount.THIRTY_E_360):
        return Fraction(day_count_days(d1, d2, dc), 360)
    # ACT/ACT ISDA (also the context-free fallback for ICMA)
    if d1.year == d2.year:
        return Fraction((d2 - d1).days, 366 if _cal.isleap(d1.year) else 365)
    total = Fraction((date(d1.year + 1, 1, 1) - d1).days, 366 if _cal.isleap(d1.year) else 365)
    total += d2.year - d1.year - 1
    total += Fraction((d2 - date(d2.year, 1, 1)).days, 366 if _cal.isleap(d2.year) else 365)
    return total

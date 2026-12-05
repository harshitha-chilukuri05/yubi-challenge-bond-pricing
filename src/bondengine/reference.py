"""Arbitrary-precision reference pricer (50 significant digits).

Consumes the *exact* rational cash-flow schedule (Fractions) and evaluates the
pricing formula in `decimal.Decimal`. The float64 production kernel is tested
against this oracle for numerical parity.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction

from .bond import CashflowSet


def _dec(x: Fraction) -> Decimal:
    return Decimal(x.numerator) / Decimal(x.denominator)


def dirty_price_exact(cf: CashflowSet, ytm: Fraction | str, digits: int = 50) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = digits
        y = Decimal(str(ytm)) if isinstance(ytm, str) else _dec(Fraction(ytm))
        base = Decimal(1) + y / Decimal(cf.comp_freq)
        total = Decimal(0)
        for a, t in zip(cf.amounts_exact, cf.times_exact):
            total += _dec(a) * (base ** (-_dec(t)))
        return +total


def accrued_exact(cf: CashflowSet, digits: int = 50) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = digits
        return +_dec(cf.accrued)

"""Price <-> yield kernel and analytic risk measures (street convention).

    Dirty(y) = sum_i  CF_i * (1 + y/f) ** (-t_i)

where t_i is the discount exponent in compounding periods (fractional for the
first period). Prices are per 100 face.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date

import numpy as np

from .bond import Bond, CashflowSet

# Solver convergence is on relative price (|ln P - ln target| < 1e-14) or a step
# below YIELD_TOL. Tests assert the resulting absolute error is < PRICE_TOL per
# 100 face; float64 summation noise over ~500 flows is ~1e-12, so tighter
# absolute tolerances would not be meaningful.
PRICE_TOL = 1e-10
LOG_PRICE_TOL = 1e-14   # relative price tolerance used inside the solver
YIELD_TOL = 1e-15
MAX_ITER = 100


class SolverError(RuntimeError):
    pass


def dirty_price(cf: CashflowSet, y: float) -> float:
    f = cf.comp_freq
    base = 1.0 + y / f
    if base <= 0.0:
        raise ValueError(f"yield {y} is below -{f} (1 + y/f must be positive)")
    return float(np.dot(cf.amounts, base ** (-cf.times)))


def _price_and_derivative(cf: CashflowSet, y: float) -> tuple[float, float]:
    f = cf.comp_freq
    base = 1.0 + y / f
    disc = base ** (-cf.times)
    pv = cf.amounts * disc
    price = float(pv.sum())
    dpdy = float(-(cf.times * pv).sum() / (f * base))
    return price, dpdy


def _log_price(log_a: np.ndarray, t: np.ndarray, u: float) -> tuple[float, float]:
    """ln P(u) and d lnP/du via a stable log-sum-exp, with u = ln(1 + y/f)."""
    w = log_a - t * u
    m = float(w.max())
    e = np.exp(w - m)
    s = float(e.sum())
    return m + math.log(s), -float((t * e).sum()) / s


def solve_yield(cf: CashflowSet, dirty_target: float) -> tuple[float, int]:
    """Solve Dirty(y) = target for y.

    Change of variable u = ln(1 + y/f) turns the price into
        P(u) = sum_i a_i * exp(-t_i * u)
    and h(u) = ln P(u) - ln target is a log-sum-exp of affine functions, hence
    *convex* and strictly decreasing. Newton on a convex decreasing function
    converges monotonically from any start (after at most one overshoot), with
    no domain restriction and no overflow. This is what makes the solver robust
    for deep-discount, far-premium and negative-yield quotes alike.
    """
    if not math.isfinite(dirty_target) or dirty_target <= 0.0:
        raise ValueError("dirty price must be a positive finite number")
    pos = cf.amounts > 0
    if not pos.any():
        raise ValueError("bond has no remaining positive cash flows")
    log_a = np.log(cf.amounts[pos])
    t = cf.times[pos]
    f = cf.comp_freq
    if float(t.max()) <= 0.0:
        raise ValueError("cash flows have zero time to payment; yield undefined")
    target = math.log(dirty_target)
    # start at the approximate (simple) yield, mapped into u-space
    total_t = float(t.max()) / f
    g = (float(cf.amounts.sum()) / dirty_target - 1.0) / total_t
    u = math.log1p(max(g, -0.95 * f) / f)
    for it in range(1, MAX_ITER + 1):
        h, dh = _log_price(log_a, t, u)
        diff = h - target
        step = diff / dh
        u -= step
        if abs(diff) < LOG_PRICE_TOL or abs(step) < YIELD_TOL:
            return f * math.expm1(u), it
    raise SolverError("yield solver did not converge")


@dataclass
class RiskMetrics:
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float           # price change per 100 face for 1bp, positive number
    pvbp_per_million: float
    yield_elasticity: float   # (dP/P)/(dy/y)


def risk(cf: CashflowSet, y: float) -> RiskMetrics:
    f = cf.comp_freq
    base = 1.0 + y / f
    disc = base ** (-cf.times)
    pv = cf.amounts * disc
    p = float(pv.sum())
    t = cf.times
    mac = float((t * pv).sum() / (f * p))
    mod = mac / base
    conv = float((cf.amounts * t * (t + 1.0) * base ** (-(t + 2.0))).sum() / (f * f * p))
    dv01 = mod * p * 1e-4
    return RiskMetrics(mac, mod, conv, dv01, dv01 * 1e4, -mod * y)


@dataclass
class CashflowRow:
    accrual_start: str
    accrual_end: str
    payment_date: str
    period_time: float
    year_time: float
    amount: float
    discount_factor: float
    present_value: float


@dataclass
class PricingResult:
    identifier: str
    settlement_date: str
    clean_price: float
    dirty_price: float
    accrued_interest: float
    yield_to_maturity: float
    risk: RiskMetrics
    ex_coupon: bool
    solver_iterations: int
    cashflows: list[CashflowRow]

    def to_dict(self, include_cashflows: bool = True) -> dict:
        d = asdict(self)
        if not include_cashflows:
            d.pop("cashflows")
        return d


def _cashflow_rows(cf: CashflowSet, y: float) -> list[CashflowRow]:
    f = cf.comp_freq
    base = 1.0 + y / f
    rows = []
    for i in range(len(cf.amounts)):
        t = float(cf.times[i])
        df = base ** (-t)
        a = float(cf.amounts[i])
        rows.append(CashflowRow(cf.accrual_start[i].isoformat(), cf.accrual_end[i].isoformat(),
                                cf.payment_dates[i].isoformat(), t, t / f, a, df, a * df))
    return rows


def _result(cf: CashflowSet, y: float, dirty: float, iters: int) -> PricingResult:
    acc = cf.accrued_float
    return PricingResult(cf.bond.identifier, cf.settle.isoformat(), dirty - acc, dirty, acc, y,
                         risk(cf, y), cf.ex_coupon, iters, _cashflow_rows(cf, y))


def price_from_yield(bond: Bond, settle: date, ytm: float) -> PricingResult:
    cf = bond.cashflows(settle)
    return _result(cf, ytm, dirty_price(cf, ytm), 0)


def yield_from_price(bond: Bond, settle: date, clean_price: float) -> PricingResult:
    if not math.isfinite(clean_price) or clean_price <= 0.0:
        raise ValueError("clean price must be a positive finite number")
    cf = bond.cashflows(settle)
    dirty = clean_price + cf.accrued_float
    y, iters = solve_yield(cf, dirty)
    # report the exact input clean price; dirty recomputed from the solved yield
    res = _result(cf, y, dirty_price(cf, y), iters)
    res.clean_price = clean_price
    res.dirty_price = dirty
    return res


def scenario_ladder(bond: Bond, settle: date, ytm: float, shifts_bp: list[float]) -> list[dict]:
    """Full revaluation vs duration and duration+convexity approximations."""
    cf = bond.cashflows(settle)
    p0 = dirty_price(cf, ytm)
    r = risk(cf, ytm)
    out = []
    for s in shifts_bp:
        dy = s * 1e-4
        y = ytm + dy
        try:
            p = dirty_price(cf, y)
        except ValueError:
            continue
        dur = -r.modified_duration * dy * p0
        conv = dur + 0.5 * r.convexity * dy * dy * p0
        out.append({
            "shift_bp": s, "yield": y, "dirty_price": p, "clean_price": p - cf.accrued_float,
            "change": p - p0, "change_pct": (p - p0) / p0 * 100,
            "duration_approx": dur, "convexity_approx": conv,
            "duration_error": (p - p0) - dur, "convexity_error": (p - p0) - conv,
        })
    return out


def price_yield_curve(bond: Bond, settle: date, y_lo: float, y_hi: float, n: int = 81) -> list[dict]:
    cf = bond.cashflows(settle)
    ys = np.linspace(y_lo, y_hi, n)
    out = []
    for y in ys:
        if 1 + y / cf.comp_freq <= 0:
            continue
        out.append({"yield": float(y), "dirty_price": dirty_price(cf, float(y)),
                    "clean_price": dirty_price(cf, float(y)) - cf.accrued_float})
    return out

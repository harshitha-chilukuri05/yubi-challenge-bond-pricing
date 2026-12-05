"""Zero curve construction (bootstrap from par yields) and Z-spread solving."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np

from .bond import Bond
from .daycount import DayCount, year_fraction


@dataclass(frozen=True)
class ZeroCurve:
    """Continuously-compounded zero rates.

    Interpolation is linear in log discount factor (r*t), i.e. piecewise-flat
    instantaneous forwards - arbitrage-free for positive forwards and free of the
    saw-tooth forwards produced by linear-in-zero interpolation. Flat zero-rate
    extrapolation outside the pillar range.
    """

    tenors: tuple[float, ...]
    rates: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.tenors) != len(self.rates) or len(self.tenors) < 1:
            raise ValueError("tenors and rates must be non-empty and equal length")
        if any(b <= a for a, b in zip(self.tenors[:-1], self.tenors[1:])):
            raise ValueError("tenors must be strictly increasing")
        if self.tenors[0] <= 0:
            raise ValueError("tenors must be positive")

    def zero_rate(self, t: float | np.ndarray) -> np.ndarray:
        t_arr = np.asarray(t, dtype=float)
        ten = np.asarray(self.tenors)
        rt = ten * np.asarray(self.rates)
        inside = np.interp(t_arr, ten, rt) / np.where(t_arr > 0, t_arr, 1.0)
        out = np.where(t_arr <= ten[0], self.rates[0],
                       np.where(t_arr >= ten[-1], self.rates[-1], inside))
        return out if out.ndim else float(out)

    def discount(self, t: float | np.ndarray) -> np.ndarray:
        t = np.asarray(t, dtype=float)
        return np.exp(-self.zero_rate(t) * t)

    @classmethod
    def from_par_yields(cls, tenors: list[float], par_yields: list[float], freq: int = 2) -> "ZeroCurve":
        """Bootstrap discount factors from par yields on a regular coupon grid.

        For a par bond with coupon c paying at grid times k/f:
            1 = c/f * sum_{k<n} DF_k + (1 + c/f) * DF_n
        Par yields are linearly interpolated onto the grid.
        """
        if freq not in (1, 2, 4, 12):
            raise ValueError("freq must be 1, 2, 4 or 12")
        n_max = int(round(max(tenors) * freq))
        grid = np.arange(1, n_max + 1) / freq
        par = np.interp(grid, tenors, par_yields)
        dfs = np.empty(n_max)
        annuity = 0.0
        for i in range(n_max):
            c = par[i] / freq
            dfs[i] = (1.0 - c * annuity) / (1.0 + c)
            if dfs[i] <= 0:
                raise ValueError("bootstrap produced a non-positive discount factor")
            annuity += dfs[i]
        zeros = -np.log(dfs) / grid
        return cls(tuple(float(x) for x in grid), tuple(float(z) for z in zeros))


def _curve_inputs(bond: Bond, settle: date) -> tuple[np.ndarray, np.ndarray, float]:
    cf = bond.cashflows(settle)
    # curve time uses actual payment (adjusted) dates on ACT/365F
    t = np.array([float(year_fraction(settle, d, DayCount.ACT_365F)) for d in cf.payment_dates])
    t = np.maximum(t, 0.0)
    return t, cf.amounts, cf.accrued_float


def price_on_curve(bond: Bond, settle: date, curve: ZeroCurve, spread: float = 0.0) -> float:
    t, a, _ = _curve_inputs(bond, settle)
    return float(np.dot(a, np.exp(-(curve.zero_rate(t) + spread) * t)))


def z_spread(bond: Bond, settle: date, curve: ZeroCurve, clean_price: float) -> dict:
    """Constant spread s over the zero curve so that PV(curve + s) = market dirty price."""
    t, a, acc = _curve_inputs(bond, settle)
    target = clean_price + acc
    if target <= 0:
        raise ValueError("price must be positive")
    z = curve.zero_rate(t)
    s = 0.0
    for it in range(1, 101):
        disc = a * np.exp(-(z + s) * t)
        p = float(disc.sum())
        diff = p - target
        if abs(diff) < 1e-11:
            break
        dp = float(-(t * disc).sum())
        if dp == 0:
            raise ValueError("zero sensitivity; cannot solve spread")
        step = diff / dp
        step = max(min(step, 0.5), -0.5)  # damp very large steps
        s -= step
    else:
        raise RuntimeError("z-spread did not converge")
    model = float(np.dot(a, np.exp(-z * t)))
    return {
        "z_spread": s, "z_spread_bp": s * 1e4, "iterations": it,
        "model_dirty_price": model, "model_clean_price": model - acc,
        "market_dirty_price": target, "accrued_interest": acc,
        "cashflow_times": t.tolist(), "zero_rates": z.tolist(),
    }


def curve_points(curve: ZeroCurve, n: int = 60) -> list[dict]:
    ts = np.linspace(curve.tenors[0], curve.tenors[-1], n)
    return [{"tenor": float(t), "zero_rate": float(curve.zero_rate(t)),
             "discount_factor": float(curve.discount(t)),
             "forward_rate": float(_inst_forward(curve, t))} for t in ts]


def _inst_forward(curve: ZeroCurve, t: float, h: float = 1e-4) -> float:
    lo = max(t - h, 1e-6)
    hi = t + h
    return (math.log(curve.discount(lo)) - math.log(curve.discount(hi))) / (hi - lo)

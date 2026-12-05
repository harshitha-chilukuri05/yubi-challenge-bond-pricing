"""Vectorised high-throughput kernel.

Ragged cash-flow schedules are packed into dense (N x M) matrices padded with
zero amounts, so a whole portfolio is priced with a handful of numpy ufunc
calls and yields are solved with a *simultaneous* safeguarded Newton iteration.
Padding cells have amount 0, so they contribute exactly 0 to every sum.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from .bond import Bond, CashflowSet


@dataclass
class PackedBook:
    amounts: np.ndarray     # (N, M)
    times: np.ndarray       # (N, M)
    freq: np.ndarray        # (N,)
    accrued: np.ndarray     # (N,)

    @classmethod
    def from_cashflows(cls, cfs: list[CashflowSet]) -> "PackedBook":
        n = len(cfs)
        m = max(len(c.amounts) for c in cfs)
        A = np.zeros((n, m))
        T = np.zeros((n, m))
        for i, c in enumerate(cfs):
            k = len(c.amounts)
            A[i, :k] = c.amounts
            T[i, :k] = c.times
        return cls(A, T, np.array([c.comp_freq for c in cfs], dtype=float),
                   np.array([c.accrued_float for c in cfs]))

    @classmethod
    def build(cls, bonds: list[Bond], settles: list[date]) -> "PackedBook":
        return cls.from_cashflows([b.cashflows(s) for b, s in zip(bonds, settles)])

    def __len__(self) -> int:
        return self.amounts.shape[0]


def dirty_prices(book: PackedBook, ytm: np.ndarray) -> np.ndarray:
    base = 1.0 + ytm / book.freq
    return np.einsum("ij,ij->i", book.amounts, base[:, None] ** (-book.times))


def solve_yields(book: PackedBook, dirty: np.ndarray, tol: float = 1e-14,
                 max_iter: int = 100) -> tuple[np.ndarray, int]:
    """Simultaneous Newton in u = ln(1 + y/f) on h(u) = ln P(u) - ln target.

    h is convex and decreasing for every bond (log-sum-exp of affine terms), so
    each lane converges monotonically; lanes are frozen individually once done.
    Padding cells (amount 0) get log-weight -inf and contribute exactly 0.
    """
    f = book.freq
    with np.errstate(divide="ignore"):
        log_a = np.where(book.amounts > 0, np.log(np.where(book.amounts > 0, book.amounts, 1.0)), -np.inf)
    T = book.times
    target = np.log(dirty)
    last_t = np.where(book.amounts > 0, T, 0.0).max(axis=1) / f
    g = (book.amounts.sum(axis=1) / dirty - 1.0) / np.maximum(last_t, 1e-9)
    u = np.log1p(np.maximum(g, -0.95 * f) / f)
    active = np.ones(len(dirty), dtype=bool)
    it = 0
    for it in range(1, max_iter + 1):
        w = log_a - T * u[:, None]
        m = w.max(axis=1)
        e = np.exp(w - m[:, None])
        s = e.sum(axis=1)
        h = m + np.log(s) - target
        dh = -(T * e).sum(axis=1) / s
        step = h / dh
        u = np.where(active, u - step, u)
        active &= ~((np.abs(h) < tol) | (np.abs(step) < 1e-15))
        if not active.any():
            break
    return f * np.expm1(u), it


def risk_vector(book: PackedBook, ytm: np.ndarray) -> dict[str, np.ndarray]:
    f = book.freq
    base = 1.0 + ytm / f
    disc = base[:, None] ** (-book.times)
    pv = book.amounts * disc
    p = pv.sum(axis=1)
    mac = (book.times * pv).sum(axis=1) / (f * p)
    mod = mac / base
    conv = (book.amounts * book.times * (book.times + 1) * base[:, None] ** (-(book.times + 2))
            ).sum(axis=1) / (f * f * p)
    return {"dirty": p, "macaulay": mac, "modified": mod, "convexity": conv, "dv01": mod * p * 1e-4}


def price_quotes(cfs: list[CashflowSet], is_yield: np.ndarray, values: np.ndarray,
                 bucket: bool = True) -> tuple[np.ndarray, dict[str, np.ndarray], int]:
    """Price a mixed book of yield and clean-price quotes.

    Bonds are bucketed by cash-flow count (next power of two) before packing so
    a 40y monthly bond does not force 480 padded columns onto a 2y bullet.
    Returns (yields, risk dict, max Newton iterations).
    """
    n = len(cfs)
    lengths = np.array([len(c.amounts) for c in cfs])
    keys = (2 ** np.ceil(np.log2(np.maximum(lengths, 1)))).astype(int) if bucket else np.zeros(n, int)
    y_out = np.empty(n)
    risk_out = {k: np.empty(n) for k in ("dirty", "macaulay", "modified", "convexity", "dv01")}
    max_it = 0
    for key in np.unique(keys):
        idx = np.nonzero(keys == key)[0]
        book = PackedBook.from_cashflows([cfs[i] for i in idx])
        yv = np.where(is_yield[idx], values[idx], 0.0)
        need = ~is_yield[idx]
        if need.any():
            sub = PackedBook(book.amounts[need], book.times[need], book.freq[need], book.accrued[need])
            ys, it = solve_yields(sub, values[idx][need] + sub.accrued)
            yv[need] = ys
            max_it = max(max_it, it)
        y_out[idx] = yv
        rv = risk_vector(book, yv)
        for k in risk_out:
            risk_out[k][idx] = rv[k]
    return y_out, risk_out, max_it

"""Price elasticity of demand for a bond issue / block trade.

Investors bid in *yield* (as in primary G-Sec / corporate book-building). Each
bid is converted to a clean price through the pricing engine, which gives a
downward-sloping aggregate demand curve Q(P) = total quantity bid at or above P.

From that curve we derive:
* the uniform-price clearing (cut-off) price/yield for an offer size S,
  with pro-rata allotment at the margin, and the discriminatory-auction average;
* arc elasticity at the cut-off (midpoint formula);
* a constant-elasticity fit  ln Q = a + e ln P  (OLS) with R^2;
* demand-implied price impact of placing an extra block dQ:
      P1 = P0 * ((Q0 + dQ) / Q0) ** (1 / e)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np

from .bond import Bond
from .pricing import dirty_price


@dataclass(frozen=True)
class Bid:
    bidder: str
    yield_: float      # decimal
    quantity: float    # face amount (e.g. crore / million)


def _clean_from_yield(bond: Bond, settle: date, y: float) -> float:
    cf = bond.cashflows(settle)
    return dirty_price(cf, y) - cf.accrued_float


def analyze_demand(bond: Bond, settle: date, bids: list[Bid], offer_size: float,
                   impact_block: float | None = None) -> dict:
    if offer_size <= 0:
        raise ValueError("offer size must be positive")
    if not bids:
        raise ValueError("at least one bid is required")
    for b in bids:
        if b.quantity <= 0:
            raise ValueError(f"bid {b.bidder!r} has non-positive quantity")
    cf = bond.cashflows(settle)
    acc = cf.accrued_float

    priced = [(b, dirty_price(cf, b.yield_) - acc) for b in bids]
    # best price first; ties broken deterministically by bidder name
    priced.sort(key=lambda bp: (-bp[1], bp[0].bidder))

    # aggregate into price levels
    levels: list[dict] = []
    for b, p in priced:
        if levels and abs(levels[-1]["price"] - p) < 1e-12:
            levels[-1]["quantity"] += b.quantity
        else:
            levels.append({"price": p, "yield": b.yield_, "quantity": b.quantity})
    cum = 0.0
    for lv in levels:
        cum += lv["quantity"]
        lv["cumulative"] = cum
    total = cum

    # ---- clearing
    cut_idx = next((i for i, lv in enumerate(levels) if lv["cumulative"] >= offer_size - 1e-12),
                   len(levels) - 1)
    cut = levels[cut_idx]
    filled = min(total, offer_size)
    above = levels[cut_idx - 1]["cumulative"] if cut_idx > 0 else 0.0
    marginal_fill = (filled - above) / cut["quantity"]

    allotments = []
    disc_value = 0.0
    for b, p in priced:
        if p > cut["price"] + 1e-12:
            q = b.quantity
        elif abs(p - cut["price"]) <= 1e-12:
            q = b.quantity * marginal_fill
        else:
            q = 0.0
        disc_value += q * p
        allotments.append({"bidder": b.bidder, "yield": b.yield_, "price": p,
                           "bid_quantity": b.quantity, "allotted": q})

    # ---- arc elasticity around the cut-off (midpoint formula)
    arc = None
    if len(levels) >= 2:
        j = cut_idx if cut_idx + 1 < len(levels) else cut_idx - 1
        p1, q1 = levels[j]["price"], levels[j]["cumulative"]
        p2, q2 = levels[j + 1]["price"], levels[j + 1]["cumulative"]
        if p1 != p2:
            arc = ((q2 - q1) / ((q1 + q2) / 2)) / ((p2 - p1) / ((p1 + p2) / 2))

    # ---- constant-elasticity OLS fit on the cumulative curve
    fit = None
    if len(levels) >= 3:
        lp = np.log([lv["price"] for lv in levels])
        lq = np.log([lv["cumulative"] for lv in levels])
        A = np.vstack([np.ones_like(lp), lp]).T
        (a, e), *_ = np.linalg.lstsq(A, lq, rcond=None)
        pred = A @ np.array([a, e])
        ss_res = float(((lq - pred) ** 2).sum())
        ss_tot = float(((lq - lq.mean()) ** 2).sum())
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 1.0
        fit = {"elasticity": float(e), "intercept": float(a), "r_squared": r2,
               "curve": [{"price": float(p), "quantity": float(math.exp(a + e * math.log(p)))}
                         for p in np.linspace(levels[-1]["price"], levels[0]["price"], 40)]}

    impact = None
    eps = fit["elasticity"] if fit else arc
    if impact_block is not None and eps not in (None, 0) and filled > 0:
        p1 = cut["price"] * ((filled + impact_block) / filled) ** (1.0 / eps)
        impact = {"block": impact_block, "elasticity_used": eps, "price_before": cut["price"],
                  "price_after": p1, "price_change": p1 - cut["price"],
                  "price_change_pct": (p1 / cut["price"] - 1) * 100}

    return {
        "settlement_date": settle.isoformat(),
        "offer_size": offer_size,
        "total_demand": total,
        "bid_to_cover": total / offer_size,
        "undersubscribed": total < offer_size,
        "filled": filled,
        "cutoff_price": cut["price"],
        "cutoff_yield": cut["yield"],
        "marginal_fill_ratio": marginal_fill,
        "uniform_price_proceeds": filled * cut["price"] / 100,
        "discriminatory_avg_price": disc_value / filled if filled else None,
        "arc_elasticity": arc,
        "fit": fit,
        "impact": impact,
        "levels": levels,
        "allotments": allotments,
    }

"""HTTP API + static dashboard (FastAPI)."""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import __version__
from .batch import price_quotes
from .bond import Bond
from .calendar import BusinessDayConvention, available_calendars
from .curve import ZeroCurve, curve_points, price_on_curve, z_spread
from .daycount import DayCount
from .demand import Bid, analyze_demand
from .marketdata import parse_quotes_csv, synthetic_quotes
from .pricing import price_from_yield, price_yield_curve, scenario_ladder, yield_from_price

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="YieldForge Bond Pricing Engine", version=__version__)


# ----------------------------------------------------------------------- models
class TermSheet(BaseModel):
    identifier: str = "BOND"
    issue_date: date
    maturity_date: date
    coupon_rate: float = Field(ge=0, lt=1)
    frequency: Literal[0, 1, 2, 4, 12] = 2
    day_count: str = "ACT/ACT ICMA"
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: str = "WEEKENDS"
    redemption: float = Field(100.0, gt=0)
    end_of_month: bool = True
    first_coupon_date: date | None = None
    stub: Literal["backward", "forward"] = "backward"
    ex_coupon_days: int = Field(0, ge=0, le=30)
    settlement_days: int = Field(1, ge=0, le=10)
    extra_holidays: list[date] = []

    @field_validator("day_count")
    @classmethod
    def _dc(cls, v: str) -> str:
        return DayCount.parse(v).value

    def to_bond(self) -> Bond:
        return Bond(self.issue_date, self.maturity_date, self.coupon_rate, self.frequency,
                    DayCount.parse(self.day_count), self.business_day_convention, self.calendar,
                    self.redemption, self.end_of_month, self.first_coupon_date, self.stub,
                    self.ex_coupon_days, self.settlement_days, tuple(self.extra_holidays),
                    self.identifier)


class PriceRequest(BaseModel):
    bond: TermSheet
    settlement_date: date | None = None
    trade_date: date | None = None
    mode: Literal["yield_to_price", "price_to_yield"] = "yield_to_price"
    value: float  # yield (decimal) or clean price per 100
    shifts_bp: list[float] = [-300, -200, -100, -50, -25, 0, 25, 50, 100, 200, 300]


class BidIn(BaseModel):
    bidder: str
    yield_: float = Field(alias="yield")
    quantity: float = Field(gt=0)


class DemandRequest(BaseModel):
    bond: TermSheet
    settlement_date: date
    offer_size: float = Field(gt=0)
    bids: list[BidIn] = Field(min_length=1, max_length=5000)
    impact_block: float | None = Field(None, gt=0)


class CurveRequest(BaseModel):
    bond: TermSheet
    settlement_date: date
    clean_price: float = Field(gt=0)
    tenors: list[float] = Field(min_length=2)
    rates: list[float] = Field(min_length=2)
    rate_type: Literal["par", "zero"] = "par"
    par_frequency: Literal[1, 2, 4, 12] = 2


class BatchRequest(BaseModel):
    synthetic_count: int = Field(2000, ge=1, le=200_000)
    seed: int = 7
    csv_text: str | None = None


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


# ------------------------------------------------------------------- endpoints
@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.get("/api/meta")
def meta() -> dict:
    return {
        "day_counts": [d.value for d in DayCount],
        "business_day_conventions": [b.value for b in BusinessDayConvention],
        "calendars": available_calendars(),
        "frequencies": [0, 1, 2, 4, 12],
        "version": __version__,
    }


@app.post("/api/price")
def price(req: PriceRequest) -> dict:
    try:
        bond = req.bond.to_bond()
        settle = req.settlement_date or bond.settlement_date(req.trade_date or date.today())
        t0 = time.perf_counter_ns()
        if req.mode == "yield_to_price":
            res = price_from_yield(bond, settle, req.value)
        else:
            res = yield_from_price(bond, settle, req.value)
        latency_us = (time.perf_counter_ns() - t0) / 1e3
        y = res.yield_to_maturity
        span = max(0.04, abs(y) * 0.8)
        curve = price_yield_curve(bond, settle, max(y - span, -0.02), y + span, 81)
        ladder = scenario_ladder(bond, settle, y, req.shifts_bp)
    except (ValueError, ArithmeticError) as exc:
        raise _bad(exc) from exc
    periods = bond.periods
    return {
        "result": res.to_dict(),
        "latency_us": latency_us,
        "price_yield_curve": curve,
        "scenarios": ladder,
        "schedule": [{"start": p.start.isoformat(), "end": p.end.isoformat(),
                      "payment": p.payment.isoformat(), "regular": p.regular,
                      "coupon": float(c)} for p, c in zip(periods, bond.coupon_amounts)],
    }


@app.post("/api/demand")
def demand(req: DemandRequest) -> dict:
    try:
        bond = req.bond.to_bond()
        bids = [Bid(b.bidder, b.yield_, b.quantity) for b in req.bids]
        t0 = time.perf_counter_ns()
        out = analyze_demand(bond, req.settlement_date, bids, req.offer_size, req.impact_block)
        out["latency_us"] = (time.perf_counter_ns() - t0) / 1e3
        return out
    except (ValueError, ArithmeticError) as exc:
        raise _bad(exc) from exc


@app.post("/api/curve")
def curve(req: CurveRequest) -> dict:
    try:
        if len(req.tenors) != len(req.rates):
            raise ValueError("tenors and rates must have the same length")
        zc = (ZeroCurve.from_par_yields(req.tenors, req.rates, req.par_frequency)
              if req.rate_type == "par" else ZeroCurve(tuple(req.tenors), tuple(req.rates)))
        bond = req.bond.to_bond()
        zs = z_spread(bond, req.settlement_date, zc, req.clean_price)
        return {"z_spread": zs, "curve": curve_points(zc),
                "model_price_on_curve": price_on_curve(bond, req.settlement_date, zc)}
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise _bad(exc) from exc


@app.post("/api/batch")
def batch(req: BatchRequest) -> dict:
    try:
        errors: list[dict] = []
        if req.csv_text:
            quotes, errors = parse_quotes_csv(req.csv_text)
        else:
            quotes = synthetic_quotes(req.synthetic_count, req.seed)
        t0 = time.perf_counter()
        cfs, ok = [], []
        for q in quotes:
            try:
                cfs.append(q.bond.cashflows(q.settle))
                ok.append(q)
            except ValueError as exc:
                errors.append({"id": q.bond.identifier, "error": str(exc)})
        if not cfs:
            raise ValueError("no valid quotes to price")
        t1 = time.perf_counter()
        is_y = np.array([q.quote_type == "yield" for q in ok])
        val = np.array([q.value for q in ok])
        y, rv, iters = price_quotes(cfs, is_y, val)
        accrued = np.array([c.accrued_float for c in cfs])
        t2 = time.perf_counter()
    except (ValueError, ArithmeticError) as exc:
        raise _bad(exc) from exc
    clean = rv["dirty"] - accrued
    n = len(ok)
    rows = [{"id": q.bond.identifier, "quote_type": q.quote_type, "quote": q.value,
             "day_count": q.bond.day_count.value, "frequency": q.bond.frequency,
             "maturity": q.bond.maturity_date.isoformat(), "ytm": float(y[i]),
             "clean": float(clean[i]), "accrued": float(accrued[i]),
             "mod_duration": float(rv["modified"][i]), "convexity": float(rv["convexity"][i])}
            for i, q in enumerate(ok[:300])]
    hist, edges = np.histogram(np.clip(y * 100, -2, 25), bins=27)
    return {
        "count": n, "errors": errors[:50], "error_count": len(errors),
        "schedule_build_ms": (t1 - t0) * 1e3, "kernel_ms": (t2 - t1) * 1e3,
        "kernel_throughput_per_s": n / max(t2 - t1, 1e-9),
        "end_to_end_throughput_per_s": n / max(t2 - t0, 1e-9),
        "newton_iterations": iters, "max_cashflows": int(max(len(c.amounts) for c in cfs)),
        "yield_histogram": {"counts": hist.tolist(), "edges": edges.tolist()},
        "summary": {"avg_ytm": float(np.mean(y)), "avg_mod_duration": float(np.mean(rv["modified"])),
                    "total_dv01": float(np.sum(rv["dv01"]))},
        "rows": rows,
    }


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")

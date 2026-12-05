"""Market-data ingestion (CSV / dict) and seeded synthetic workload generation."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .bond import Bond
from .daycount import DayCount

REQUIRED = ("id", "issue_date", "maturity_date", "coupon_rate", "frequency", "day_count",
            "settlement_date", "quote_type", "quote")


@dataclass(frozen=True)
class Quote:
    bond: Bond
    settle: date
    quote_type: str     # "yield" (decimal) or "price" (clean, per 100)
    value: float


def _d(s: str) -> date:
    return date.fromisoformat(s.strip())


def bond_from_record(r: dict) -> Bond:
    fc = (r.get("first_coupon_date") or "").strip()
    hol = tuple(_d(h) for h in (r.get("extra_holidays") or "").split(";") if h.strip())
    return Bond(
        issue_date=_d(r["issue_date"]),
        maturity_date=_d(r["maturity_date"]),
        coupon_rate=float(r["coupon_rate"]),
        frequency=int(r["frequency"]),
        day_count=DayCount.parse(r["day_count"]),
        business_day_convention=(r.get("business_day_convention") or "FOLLOWING").strip().upper(),
        calendar=(r.get("calendar") or "WEEKENDS").strip(),
        redemption=float(r.get("redemption") or 100),
        end_of_month=str(r.get("end_of_month", "true")).strip().lower() in ("1", "true", "yes", ""),
        first_coupon_date=_d(fc) if fc else None,
        stub=(r.get("stub") or "backward").strip().lower(),
        ex_coupon_days=int(r.get("ex_coupon_days") or 0),
        settlement_days=int(r.get("settlement_days") or 1),
        extra_holidays=hol,
        identifier=str(r.get("id", "")).strip(),
    )


def parse_quotes_csv(text: str) -> tuple[list[Quote], list[dict]]:
    """Returns (valid quotes, per-row errors). Bad rows never abort the batch."""
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"CSV missing required columns: {missing}")
    quotes, errors = [], []
    for line, r in enumerate(reader, start=2):
        try:
            qt = r["quote_type"].strip().lower()
            if qt not in ("yield", "price"):
                raise ValueError("quote_type must be 'yield' or 'price'")
            quotes.append(Quote(bond_from_record(r), _d(r["settlement_date"]), qt, float(r["quote"])))
        except Exception as exc:  # noqa: BLE001 - collect, report, continue
            errors.append({"line": line, "id": r.get("id"), "error": str(exc)})
    return quotes, errors


def load_quotes(path: str | Path) -> tuple[list[Quote], list[dict]]:
    return parse_quotes_csv(Path(path).read_text())


_DCS = [DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360, DayCount.ACT_365F, DayCount.ACT_360,
        DayCount.THIRTY_E_360, DayCount.ACT_ACT_ISDA]


def synthetic_quotes(n: int, seed: int = 7, as_of: date = date(2026, 12, 7)) -> list[Quote]:
    """Out-of-sample stress universe: random tenors, conventions, stubs, odd dates."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        freq = int(rng.choice([0, 1, 2, 4, 12], p=[.12, .12, .5, .18, .08]))
        tenor_days = int(rng.integers(40, 365 * 40))
        age_days = int(rng.integers(0, 365 * 10))
        issue = as_of - timedelta(days=age_days)
        maturity = as_of + timedelta(days=tenor_days)
        coupon = 0.0 if freq == 0 else round(float(rng.uniform(0.0, 0.14)), 5)
        dc = _DCS[int(rng.integers(len(_DCS)))]
        bond = Bond(issue, maturity, coupon, freq, dc,
                    calendar=str(rng.choice(["WEEKENDS", "US-GOVT", "IN", "TARGET"])),
                    stub=str(rng.choice(["backward", "forward"])) if freq else "backward",
                    ex_coupon_days=int(rng.choice([0, 0, 0, 7])) if freq else 0,
                    identifier=f"SYN{i:06d}")
        y = float(rng.uniform(-0.005, 0.16))
        if rng.random() < 0.5:
            out.append(Quote(bond, as_of, "yield", round(y, 6)))
        elif rng.random() < 0.9:
            # market-consistent price quote: price at a hidden yield, round to 4dp
            cf = bond.cashflows(as_of)
            clean = float(np.dot(cf.amounts, (1 + y / cf.comp_freq) ** -cf.times)) - cf.accrued_float
            out.append(Quote(bond, as_of, "price", round(clean, 4)))
        else:
            # stress tail: distressed / far-premium prices
            out.append(Quote(bond, as_of, "price", round(float(rng.choice([rng.uniform(5, 35),
                                                                          rng.uniform(140, 260)])), 4)))
    return out

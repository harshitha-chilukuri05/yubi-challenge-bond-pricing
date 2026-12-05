from datetime import date

import numpy as np
import pytest

from bondengine import Bid, Bond, DayCount, ZeroCurve, analyze_demand, yield_from_price, z_spread
from bondengine.batch import PackedBook, dirty_prices, price_quotes, solve_yields
from bondengine.curve import price_on_curve
from bondengine.marketdata import synthetic_quotes
from bondengine.pricing import dirty_price, solve_yield

GSEC = Bond(date(2023, 8, 14), date(2033, 8, 14), 0.0718, 2, DayCount.THIRTY_360, calendar="IN")
SETTLE = date(2026, 12, 7)


# ------------------------------------------------------------------- batch
@pytest.fixture(scope="module")
def universe():
    qs = synthetic_quotes(3000, seed=11)
    cfs = [q.bond.cashflows(q.settle) for q in qs]
    is_y = np.array([q.quote_type == "yield" for q in qs])
    vals = np.array([q.value for q in qs])
    return qs, cfs, is_y, vals


def test_batch_scalar_parity(universe):
    qs, cfs, is_y, vals = universe
    y, risk, iters = price_quotes(cfs, is_y, vals)
    assert iters <= 40
    for i in range(0, len(qs), 7):
        if is_y[i]:
            assert risk["dirty"][i] == pytest.approx(dirty_price(cfs[i], vals[i]), rel=1e-13)
        else:
            ys, _ = solve_yield(cfs[i], vals[i] + cfs[i].accrued_float)
            assert y[i] == pytest.approx(ys, rel=1e-11, abs=1e-12)
            assert risk["dirty"][i] - cfs[i].accrued_float == pytest.approx(vals[i], rel=1e-12)


def test_bucketing_does_not_change_results(universe):
    _, cfs, is_y, vals = universe
    a, ra, _ = price_quotes(cfs, is_y, vals, bucket=True)
    b, rb, _ = price_quotes(cfs, is_y, vals, bucket=False)
    np.testing.assert_allclose(a, b, rtol=1e-12, atol=1e-13)
    np.testing.assert_allclose(ra["modified"], rb["modified"], rtol=1e-11)


def test_padding_is_exactly_neutral():
    cf = GSEC.cashflows(SETTLE)
    book = PackedBook.from_cashflows([cf])
    padded = PackedBook(np.pad(book.amounts, ((0, 0), (0, 50))), np.pad(book.times, ((0, 0), (0, 50)),
                        constant_values=7.0), book.freq, book.accrued)
    y = np.array([0.0655])
    assert dirty_prices(book, y)[0] == dirty_prices(padded, y)[0]
    ys, _ = solve_yields(padded, np.array([103.0]))
    assert dirty_prices(book, ys)[0] == pytest.approx(103.0, rel=1e-13)


def test_out_of_sample_seeds_all_converge():
    for seed in (1, 99, 2026):
        qs = synthetic_quotes(1500, seed=seed)
        cfs = [q.bond.cashflows(q.settle) for q in qs]
        is_y = np.array([q.quote_type == "yield" for q in qs])
        vals = np.array([q.value for q in qs])
        y, risk, _ = price_quotes(cfs, is_y, vals)
        assert np.isfinite(y).all() and np.isfinite(risk["convexity"]).all()
        clean = risk["dirty"] - np.array([c.accrued_float for c in cfs])
        np.testing.assert_allclose(clean[~is_y], vals[~is_y], rtol=1e-11)


# ------------------------------------------------------------------- curve
def test_bootstrap_reprices_par_instruments():
    tenors, pars = [0.5, 1, 2, 5, 10, 30], [0.057, 0.0585, 0.0605, 0.0635, 0.066, 0.0695]
    zc = ZeroCurve.from_par_yields(tenors, pars, freq=2)
    for T, c in zip(tenors, pars):
        n = int(T * 2)
        grid = np.arange(1, n + 1) / 2
        pv = (c / 2) * zc.discount(grid).sum() + zc.discount(T)
        assert pv == pytest.approx(1.0, abs=1e-12)
    dfs = zc.discount(np.linspace(0.5, 30, 200))
    assert (np.diff(dfs) < 0).all()  # positive rates -> strictly decreasing DFs


def test_z_spread_recovers_injected_spread():
    zc = ZeroCurve.from_par_yields([1, 3, 5, 10], [0.06, 0.063, 0.065, 0.068])
    for s in (-0.004, 0.0, 0.0125, 0.05):
        dirty = price_on_curve(GSEC, SETTLE, zc, s)
        clean = dirty - GSEC.cashflows(SETTLE).accrued_float
        out = z_spread(GSEC, SETTLE, zc, clean)
        assert out["z_spread"] == pytest.approx(s, abs=1e-12)


def test_curve_validation():
    with pytest.raises(ValueError):
        ZeroCurve((1.0, 0.5), (0.05, 0.05))
    with pytest.raises(ValueError):
        ZeroCurve((0.0, 1.0), (0.05, 0.05))


# ------------------------------------------------------------------ demand
def _bids(offsets_bp, qty):
    y0 = 0.0665
    return [Bid(f"B{i:02d}", y0 + o * 1e-4, q) for i, (o, q) in enumerate(zip(offsets_bp, qty))]


def test_allotment_conservation_and_priority():
    bids = _bids([-10, -5, 0, 5, 10, 15], [500, 700, 900, 400, 1200, 300])
    d = analyze_demand(GSEC, SETTLE, bids, 1800)
    allotted = sum(a["allotted"] for a in d["allotments"])
    assert allotted == pytest.approx(1800)
    for a in d["allotments"]:
        if a["price"] > d["cutoff_price"] + 1e-12:
            assert a["allotted"] == a["bid_quantity"]
        elif a["price"] < d["cutoff_price"] - 1e-12:
            assert a["allotted"] == 0
        assert 0 <= a["allotted"] <= a["bid_quantity"]
    assert d["cutoff_yield"] == pytest.approx(0.0665)
    assert d["bid_to_cover"] == pytest.approx(4000 / 1800)
    assert d["discriminatory_avg_price"] >= d["cutoff_price"]


def test_undersubscription():
    d = analyze_demand(GSEC, SETTLE, _bids([0, 5], [100, 200]), 1000)
    assert d["undersubscribed"] and d["filled"] == 300
    assert sum(a["allotted"] for a in d["allotments"]) == pytest.approx(300)


def test_constant_elasticity_is_recovered():
    eps_true, k = -40.0, 5e3
    prices = np.linspace(104, 100, 9)
    cum = k * (prices / 100) ** eps_true
    qty = np.diff(np.concatenate([[0], cum]))
    bids = [Bid(f"B{i}", yield_from_price(GSEC, SETTLE, float(p)).yield_to_maturity, float(q))
            for i, (p, q) in enumerate(zip(prices, qty))]
    d = analyze_demand(GSEC, SETTLE, bids, float(cum[4]), impact_block=500)
    assert d["fit"]["elasticity"] == pytest.approx(eps_true, rel=1e-6)
    assert d["fit"]["r_squared"] == pytest.approx(1.0, abs=1e-9)
    assert d["arc_elasticity"] < 0
    assert d["impact"]["price_after"] < d["impact"]["price_before"]   # more supply -> lower price


def test_demand_input_validation():
    with pytest.raises(ValueError):
        analyze_demand(GSEC, SETTLE, [], 100)
    with pytest.raises(ValueError):
        analyze_demand(GSEC, SETTLE, _bids([0], [100]), 0)
    with pytest.raises(ValueError):
        analyze_demand(GSEC, SETTLE, [Bid("x", 0.06, -5)], 100)


def test_demand_is_order_independent():
    bids = _bids([3, -2, 7, 0, 0, 11], [400, 300, 800, 250, 250, 900])
    a = analyze_demand(GSEC, SETTLE, bids, 1200)
    b = analyze_demand(GSEC, SETTLE, list(reversed(bids)), 1200)
    assert a["cutoff_price"] == b["cutoff_price"]
    assert sorted((x["bidder"], x["allotted"]) for x in a["allotments"]) == \
        sorted((x["bidder"], x["allotted"]) for x in b["allotments"])

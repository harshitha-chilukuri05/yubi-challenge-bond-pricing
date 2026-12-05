from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bondengine.api import app
from bondengine.marketdata import load_quotes, parse_quotes_csv

client = TestClient(app)
DATA = Path(__file__).resolve().parents[1] / "data" / "sample_quotes.csv"
GSEC = {"identifier": "GS", "issue_date": "2023-08-14", "maturity_date": "2033-08-14",
        "coupon_rate": 0.0718, "frequency": 2, "day_count": "30/360", "calendar": "IN"}


def test_sample_data_loads_cleanly():
    quotes, errors = load_quotes(DATA)
    assert len(quotes) == 15 and errors == []


def test_bad_rows_are_reported_not_fatal():
    text = DATA.read_text().splitlines()
    text.append("BAD,2026-01-01,2025-01-01,0.05,2,30/360,FOLLOWING,IN,,backward,0,2026-12-07,yield,0.05")
    text.append("BAD2,2026-01-01,2030-01-01,0.05,2,ACT/999,FOLLOWING,IN,,backward,0,2026-12-07,yield,0.05")
    quotes, errors = parse_quotes_csv("\n".join(text))
    assert len(quotes) == 15 and {e["id"] for e in errors} == {"BAD", "BAD2"}


def test_missing_columns():
    with pytest.raises(ValueError, match="missing"):
        parse_quotes_csv("id,quote\nA,1\n")


def test_health_and_meta():
    assert client.get("/api/health").json()["status"] == "ok"
    meta = client.get("/api/meta").json()
    assert "ACT/ACT ICMA" in meta["day_counts"] and "US-GOVT" in meta["calendars"]
    assert client.get("/").status_code == 200


def test_price_round_trip_via_api():
    r = client.post("/api/price", json={"bond": GSEC, "settlement_date": "2026-12-07",
                                        "mode": "yield_to_price", "value": 0.0655}).json()
    clean = r["result"]["clean_price"]
    back = client.post("/api/price", json={"bond": GSEC, "settlement_date": "2026-12-07",
                                           "mode": "price_to_yield", "value": clean}).json()
    assert back["result"]["yield_to_maturity"] == pytest.approx(0.0655, abs=1e-12)
    assert len(r["scenarios"]) == 11 and len(r["price_yield_curve"]) > 50


@pytest.mark.parametrize("patch", [
    {"maturity_date": "2020-01-01"}, {"coupon_rate": 2}, {"frequency": 3},
    {"day_count": "ACT/999"}, {"calendar": "MARS"},
])
def test_invalid_term_sheets_return_422(patch):
    r = client.post("/api/price", json={"bond": {**GSEC, **patch}, "settlement_date": "2026-12-07",
                                        "mode": "yield_to_price", "value": 0.06})
    assert r.status_code == 422


def test_settlement_after_maturity_422():
    r = client.post("/api/price", json={"bond": GSEC, "settlement_date": "2040-01-01", "value": 0.06})
    assert r.status_code == 422 and "maturity" in r.json()["detail"]


def test_batch_csv_and_synthetic():
    r = client.post("/api/batch", json={"csv_text": DATA.read_text()}).json()
    assert r["count"] == 15 and r["error_count"] == 0
    s = client.post("/api/batch", json={"synthetic_count": 500, "seed": 3}).json()
    assert s["count"] == 500 and s["newton_iterations"] <= 40


def test_demand_and_curve_endpoints():
    bids = [{"bidder": f"b{i}", "yield": 0.064 + i * 0.0004, "quantity": 500 + 50 * i} for i in range(8)]
    d = client.post("/api/demand", json={"bond": GSEC, "settlement_date": "2026-12-07",
                                         "offer_size": 2000, "bids": bids, "impact_block": 300}).json()
    assert d["fit"]["elasticity"] < 0 and d["filled"] == 2000
    c = client.post("/api/curve", json={"bond": GSEC, "settlement_date": "2026-12-07", "clean_price": 102,
                                        "tenors": [1, 2, 5, 10], "rates": [0.06, 0.062, 0.064, 0.066]}).json()
    assert "z_spread_bp" in c["z_spread"] and len(c["curve"]) == 60

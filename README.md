# YieldForge — High-Precision Bond Pricing Engine

**Yubi Engineering Campus Challenge · Problem 1 – High-Precision Bond Pricing Engine**

A deterministic, high-throughput fixed-income pricing engine with a live web dashboard. It covers term-sheet conventions, exact day-count fractions, stub-aware cash-flow schedules, business-day calendars, a globally convergent yield solver, analytic risk, curve/Z-spread analytics and **price elasticity of demand** from an investor bid book.

## One-command run

```bash
make run          # docker build + run: prices sample data, verifies invariants, benchmarks, serves UI
# then open http://localhost:8000
```

Equivalent without `make`:

```bash
docker build -t yieldforge . && docker run --rm -p 8000:8000 yieldforge
```

Without Docker (Python ≥ 3.11):

```bash
pip install -r requirements-dev.txt
make demo     # sample data → out/results.csv, out/results.json, out/benchmark.json  (~15 s)
make test     # 90+ unit, edge-case, property-based and invariant tests
make serve    # dashboard on :8000
make bench    # 100k-bond benchmark
```

Other entry points: `docker run --rm yieldforge python -m pytest -q` (tests in the container) and `python -m bondengine.cli price --issue 2023-08-14 --maturity 2033-08-14 --coupon 0.0718 --dc 30/360 --settle 2026-12-07 --ytm 0.0655`.

## Execution flow

```
CSV / JSON / UI term sheet
        │
        ▼
 Bond (frozen, validated)  ──►  Schedule builder  ──►  CashflowSet (exact Fractions → float64 arrays)
   day count · BDC ·            anchor ± k·months,        amounts aᵢ, exponents tᵢ (periods),
   calendar · stubs ·           notional periods,         accrued, ex-coupon flag
   ex-coupon                    adjusted pay dates               │      (LRU-memoised per term sheet)
                                                                 ▼
                     ┌────────────── Pricing kernel  P(y) = Σ aᵢ (1+y/f)^−tᵢ ──────────────┐
                     │ scalar: price, log-space Newton yield, duration/convexity/DV01       │
                     │ batch : length-bucketed (N×M) matrices, simultaneous Newton          │
                     │ oracle: 50-digit Decimal reference for parity tests                  │
                     └──────────────────────────────────────────────────────────────────────┘
                                  │                 │                    │
                          Scenario ladder    Zero curve / Z-spread   Demand & elasticity
                                  └──────── FastAPI (/api/*) ──► Dashboard (vanilla JS + SVG)
```

## Features

| Area | What is implemented |
|---|---|
| Day counts | ACT/360, ACT/365F, ACT/ACT ISDA, ACT/ACT ICMA (with notional periods), 30/360 Bond Basis, 30E/360, all computed as exact `Fraction`s |
| Calendars | Rule-based WEEKENDS, US-GOVT, IN (fixed national holidays), TARGET (computed Easter) plus caller-supplied holidays; Following / Modified Following / Preceding / Modified Preceding / Unadjusted |
| Schedules | Backward (front stub) and forward (back stub) generation, explicit long/short first coupon, end-of-month rule, anchor-based dates (no day drift) |
| Instruments | Fixed coupon at 1/2/4/12 payments a year, zero coupon, custom redemption, ex-coupon periods (negative accrued) |
| Pricing | Clean, dirty and accrued; yield → price; price → yield (log-space Newton that always converges) |
| Risk | Macaulay and modified duration, convexity, DV01, PVBP, yield elasticity of price, ±bp scenario ladder with Taylor-error analysis |
| Curves | Par-yield bootstrap, log-linear discount interpolation, Z-spread solver, rich/cheap |
| Demand | Yield bids priced through the engine into Q(P); uniform-price clearing with pro-rata at the margin; discriminatory average; arc elasticity; constant-elasticity OLS fit (ε, R²); block price impact |
| Throughput | Vectorised batch kernel, length bucketing, schedule memoisation, mixed price/yield quote books from CSV |
| UI | Live repricing, yield-shock slider, price–yield curve with duration/convexity overlays, cash-flow waterfall, scenario heat table, demand curve, curve builder, batch throughput lab with CSV drag-and-drop |

## Repository layout

```
src/bondengine/   daycount · calendar · schedule · bond · pricing · batch · curve · demand
                  reference (Decimal oracle) · marketdata · api · cli · static/ (UI)
tests/            invariant, property-based (Hypothesis), edge-case, API tests
data/             sample_quotes.csv (15 instruments across all conventions)
```

## Input format (`data/sample_quotes.csv`)

`id, issue_date, maturity_date, coupon_rate (decimal), frequency (0/1/2/4/12), day_count, business_day_convention, calendar, first_coupon_date, stub, ex_coupon_days, settlement_date, quote_type (yield|price), quote`

Malformed rows are reported with their line numbers and never abort the batch.

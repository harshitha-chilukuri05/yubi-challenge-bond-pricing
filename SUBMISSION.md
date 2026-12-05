**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** [Chilukuri Madhu Sai Lakshmi Harshitha]
**Institution & Roll Identifier:** [VIT CHENNAI| 23BRS1197]
**GitHub Repository Link:** [https://github.com/YOUR-USERNAME/yubi-challenge-bond-pricing]
**Target Commit Hash:** [2928c5656e19242f9f654fadf11add676bdb0472]

## 1. Problem Definition
Deterministically map term sheets and market quotes (yield or price) to clean/dirty prices, accrued interest and risk under real conventions (day counts, calendars, stubs, ex-coupon), at high volume, and quantify how investor demand responds to price.

## 2. Solution Approach
1. Edit a term sheet (or preset); the dashboard reprices live. Toggle Yield↔Price; drag a yield shock.
2. Inspect cash flows, schedule (stubs, holiday rolls) and scenario ladder.
3. *Demand*: yield bids → prices → clearing, elasticity, block impact.
4. *Curve*: bootstrap par yields, solve Z-spread. *Batch Lab*: price thousands of quotes or a CSV.

**Trade-offs:** exact rational schedules + float64 kernel; Python/NumPy over C++ for reviewability (hot loop vectorised); street-convention discounting for market comparability.

## 3. User Interface
Vanilla JS + hand-built SVG charts; six views (Pricer, Cash Flows, Scenarios, Demand, Curve, Batch Lab).

## 4. System Architecture & Technical Approach
- **Formulation:** `Dirty(y) = Σ aᵢ(1+y/f)^(−tᵢ)`, where `tᵢ` is the number of regular periods from settlement. Stubs are measured against *notional* quasi-coupon periods, so ICMA short and long stubs are exact.
- **Exactness:** year fractions and coupons are `Fraction`s (coupons parsed from their decimal string), so rounding happens only once, at float conversion. A 50-digit `Decimal` oracle verifies the kernel.
- **Solver:** with `u = ln(1+y/f)`, `ln P(u)` is a log-sum-exp of affine functions, so it is **convex and decreasing**. Newton then converges monotonically from any start, with no domain constraint and no overflow.
- **Throughput:** schedules are memoised per immutable term sheet (LRU). Batches are packed into zero-padded (N×M) matrices, **bucketed by cash-flow count** (power of two), and solved with a simultaneous per-lane Newton.
- **Demand:** cumulative Q(P); uniform-price cut-off with pro-rata at the margin; midpoint arc elasticity; OLS on `ln Q = a + ε ln P`; impact `P₁ = P₀((Q₀+ΔQ)/Q₀)^(1/ε)`.

## 5. Invariants, Concurrency & Edge Conditions
90+ tests, mostly Hypothesis properties over random term sheets:
- clean + accrued = dirty; ΣPV = dirty; round-trip error < 1e-10 per 100;
- par when yield = coupon on a coupon date; price strictly decreasing and convex;
- analytic duration/convexity = finite differences; kernel within 1e-12 of Decimal oracle;
- bit-identical cold/warm results; batch = scalar; padding/bucketing neutral;
- contiguous schedules; adjusted dates are business days; ex-coupon gap = PV(coupon);
- allotment conserves quantity, respects priority, is bid-order independent.

Edge cases: settle on coupon date / day before maturity, negative yields, prices 0.01–2000, 40y monthly bonds, leap-February month-ends, off-cycle first coupons, invalid inputs (HTTP 422), malformed CSV rows (reported, not fatal). The engine is pure; its only state is an immutable-keyed cache, so it is concurrency-safe.

## 6. Empirical Benchmarks
2 vCPU x86_64 container, Python 3.13.18, NumPy 2.5.3. Out-of-sample synthetic universe (seed 2026): all day counts/calendars, stubs, ex-coupon, zeros, 10% distressed/premium quotes.

 Benchmarks (batch N=20,000, scalar calls=5,000)
  scalar yield→price  µs  p50 40.9  p99 175.3  p99.9 327.1
  scalar price→yield  µs  p50 71.6  p99 256.8  p99.9 465.7
  batch kernel               14,809 bonds/s  (bucketed; unbucketed 13,744/s)
  end-to-end cold             1,898 bonds/s  (schedule build 9.19s)
  end-to-end warm            11,244 bonds/s  (cached schedules, working set 16,384)
  newton iterations               8  max |reprice err| 1.39e-11
Reproduce with `make bench`.

## 7. Trade-Off Analysis & Scalability Limits
- **10× bottleneck:** cold schedule build (Python `Fraction`s). Schedules are static per instrument → build once at onboarding into a reference-data store (Redis/Arrow), or port the builder to Rust.
- **Memory:** ~15 KB per cached instrument; bounded via `YIELDFORGE_CACHE`.
- **Kernel:** memory-bound `pow` over N×M → Numba/SIMD, process sharding (stateless).
- **API:** scale horizontally; route by instrument ID to keep caches warm.

## 8. AI Assistance Audit Log
Tools used: Claude (Anthropic) for code generation, tests and UI.
- **Flawed solver:** the first solver ran Newton in y with a 1e-12 absolute tolerance. It never converged on 480-flow bonds (float64 noise exceeds it) and crawled near y = −f on deep discounts (40y bond at 7.84 hit 100 iterations; trace showed prices of 1e114). *Fix:* convex log-space Newton, ≤ 9 iterations.
- **Overflow:** demand fit computed `exp(a)·P^ε`. *Fix:* `exp(a + ε ln P)`; caught by an order-independence test.
- **Wrong assumption:** a generated test assumed clean price is continuous across ex-date; it differs by C·(1−DF).

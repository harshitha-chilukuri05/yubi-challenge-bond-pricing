"""Command line: `demo` (end-to-end on sample data + benchmarks), `bench`, `price`, `serve`."""
from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np

from . import __version__
from .batch import price_quotes
from .bond import clear_caches
from .marketdata import load_quotes, synthetic_quotes
from .pricing import PRICE_TOL, dirty_price, price_from_yield, yield_from_price
from .reference import dirty_price_exact

ROOT = Path(__file__).resolve().parents[2]
AMBER, MINT, CORAL, DIM, BOLD, RST = "\033[38;5;214m", "\033[38;5;49m", "\033[38;5;203m", "\033[2m", "\033[1m", "\033[0m"


def _hdr(title: str) -> None:
    print(f"\n{AMBER}{BOLD}▌ {title}{RST}")


def price_sample(path: Path, out_dir: Path) -> list[dict]:
    quotes, errors = load_quotes(path)
    _hdr(f"Pricing {len(quotes)} instruments from {path.name}")
    rows = []
    print(f"{DIM}{'id':<18}{'dc':<14}{'f':>3}{'quote':>12}{'clean':>12}{'accrued':>10}{'ytm %':>10}"
          f"{'mod dur':>9}{'convex':>9}{'it':>4}{RST}")
    for q in quotes:
        if q.quote_type == "yield":
            r = price_from_yield(q.bond, q.settle, q.value)
            qs = f"{q.value * 100:.4f}%"
        else:
            r = yield_from_price(q.bond, q.settle, q.value)
            qs = f"{q.value:.4f}"
        ex = f" {CORAL}ex{RST}" if r.ex_coupon else ""
        print(f"{q.bond.identifier:<18}{q.bond.day_count.value:<14}{q.bond.frequency:>3}{qs:>12}"
              f"{AMBER}{r.clean_price:>12.6f}{RST}{r.accrued_interest:>10.5f}{r.yield_to_maturity * 100:>10.5f}"
              f"{r.risk.modified_duration:>9.4f}{r.risk.convexity:>9.2f}{r.solver_iterations:>4}{ex}")
        rows.append({"id": q.bond.identifier, "settlement_date": q.settle.isoformat(),
                     "quote_type": q.quote_type, "quote": q.value, **r.to_dict(include_cashflows=False)})
    for e in errors:
        print(f"{CORAL}rejected line {e['line']} ({e['id']}): {e['error']}{RST}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(rows, indent=2, default=str))
    with open(out_dir / "results.csv", "w", newline="") as fh:
        flat = [{k: v for k, v in r.items() if k != "risk"} | r["risk"] for r in rows]
        w = csv.DictWriter(fh, fieldnames=list(flat[0].keys()))
        w.writeheader()
        w.writerows(flat)
    return rows


def self_check(path: Path) -> dict:
    """Runtime invariant verification on the evaluation data."""
    _hdr("Invariant self-check")
    quotes, _ = load_quotes(path)
    worst = {"round_trip_price_err": 0.0, "clean_accrued_dirty_err": 0.0, "decimal_parity_rel_err": 0.0}
    for q in quotes:
        cf = q.bond.cashflows(q.settle)
        y = q.value if q.quote_type == "yield" else yield_from_price(q.bond, q.settle, q.value).yield_to_maturity
        p = price_from_yield(q.bond, q.settle, y)
        back = yield_from_price(q.bond, q.settle, p.clean_price)
        worst["round_trip_price_err"] = max(worst["round_trip_price_err"],
                                            abs(dirty_price(cf, back.yield_to_maturity) - p.dirty_price))
        worst["clean_accrued_dirty_err"] = max(worst["clean_accrued_dirty_err"],
                                               abs(p.clean_price + p.accrued_interest - p.dirty_price))
        exact = dirty_price_exact(cf, repr(y))
        worst["decimal_parity_rel_err"] = max(worst["decimal_parity_rel_err"],
                                              float(abs(Decimal(repr(p.dirty_price)) - exact) / exact))
    ok = (worst["round_trip_price_err"] < PRICE_TOL and worst["clean_accrued_dirty_err"] < 1e-12
          and worst["decimal_parity_rel_err"] < 1e-13)
    for k, v in worst.items():
        print(f"  {k:<28}{v:.3e}")
    print(f"  {MINT if ok else CORAL}{'ALL INVARIANTS HOLD' if ok else 'INVARIANT VIOLATION'}{RST}")
    worst["passed"] = ok
    return worst


def _pct(a: np.ndarray) -> dict:
    return {f"p{p}": float(np.percentile(a, p)) for p in (50, 90, 99, 99.9)} | {"max": float(a.max())}


def benchmark(n_batch: int, n_scalar: int, out_dir: Path) -> dict:
    _hdr(f"Benchmarks (batch N={n_batch:,}, scalar calls={n_scalar:,})")
    quotes, _ = load_quotes(ROOT / "data" / "sample_quotes.csv")
    # scalar latency: warm cache (repeat pricing of known instruments, the intraday case)
    lat_p, lat_y = [], []
    for i in range(n_scalar):
        q = quotes[i % len(quotes)]
        t0 = time.perf_counter_ns()
        r = price_from_yield(q.bond, q.settle, 0.05 + (i % 50) * 1e-4)
        t1 = time.perf_counter_ns()
        yield_from_price(q.bond, q.settle, r.clean_price)
        t2 = time.perf_counter_ns()
        lat_p.append((t1 - t0) / 1e3)
        lat_y.append((t2 - t1) / 1e3)
    lp, ly = _pct(np.array(lat_p)), _pct(np.array(lat_y))
    print(f"  scalar yield→price  µs  p50 {lp['p50']:.1f}  p99 {lp['p99']:.1f}  p99.9 {lp['p99.9']:.1f}")
    print(f"  scalar price→yield  µs  p50 {ly['p50']:.1f}  p99 {ly['p99']:.1f}  p99.9 {ly['p99.9']:.1f}")

    clear_caches()
    qs = synthetic_quotes(n_batch, seed=2026)  # note: generator itself warms the schedule cache
    clear_caches()
    t0 = time.perf_counter()
    cfs = [q.bond.cashflows(q.settle) for q in qs]
    t1 = time.perf_counter()
    is_y = np.array([q.quote_type == "yield" for q in qs])
    vals = np.array([q.value for q in qs])
    y, risk, iters = price_quotes(cfs, is_y, vals, bucket=True)
    t2 = time.perf_counter()
    # unbucketed baseline on a capped subset: a dense N x 480 matrix for 100k bonds
    # needs >1 GB of temporaries - exactly the problem bucketing solves
    m = min(n_batch, 20_000)
    t2b = time.perf_counter()
    price_quotes(cfs[:m], is_y[:m], vals[:m], bucket=False)
    t3 = time.perf_counter()
    unbucketed_rate = m / (t3 - t2b)
    # warm path: working set that fits the schedule cache (YIELDFORGE_CACHE entries)
    from .bond import CACHE_SIZE
    w = min(n_batch, CACHE_SIZE)
    [q.bond.cashflows(q.settle) for q in qs[:w]]           # ensure cached
    t3w = time.perf_counter()
    cfs_w = [q.bond.cashflows(q.settle) for q in qs[:w]]
    price_quotes(cfs_w, is_y[:w], vals[:w], bucket=True)
    t4 = time.perf_counter()
    warm_rate = w / (t4 - t3w)
    clean = risk["dirty"] - np.array([c.accrued_float for c in cfs])
    max_err = float(np.max(np.abs(clean[~is_y] - vals[~is_y]))) if (~is_y).any() else 0.0
    res = {
        "environment": {"python": platform.python_version(), "numpy": np.__version__,
                        "machine": platform.machine(), "processor": platform.processor() or "n/a",
                        "engine_version": __version__},
        "scalar_latency_us": {"yield_to_price": lp, "price_to_yield": ly},
        "batch": {
            "n": n_batch, "max_cashflows": int(max(len(c.amounts) for c in cfs)),
            "schedule_build_cold_s": t1 - t0, "warm_working_set": w,
            "kernel_bucketed_s": t2 - t1, "kernel_unbucketed_per_s": unbucketed_rate,
            "unbucketed_sample": m,
            "kernel_throughput_per_s": n_batch / (t2 - t1),
            "end_to_end_cold_per_s": n_batch / (t2 - t0),
            "end_to_end_warm_per_s": warm_rate,
            "newton_max_iterations": iters, "max_abs_reprice_error": max_err,
        },
    }
    b = res["batch"]
    print(f"  batch kernel         {b['kernel_throughput_per_s']:>12,.0f} bonds/s  (bucketed; "
          f"unbucketed {unbucketed_rate:,.0f}/s)")
    print(f"  end-to-end cold      {b['end_to_end_cold_per_s']:>12,.0f} bonds/s  (schedule build "
          f"{b['schedule_build_cold_s']:.2f}s)")
    print(f"  end-to-end warm      {b['end_to_end_warm_per_s']:>12,.0f} bonds/s  (cached schedules, working set {w:,})")
    print(f"  newton iterations    {iters:>12}  max |reprice err| {max_err:.2e}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "benchmark.json").write_text(json.dumps(res, indent=2))
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bondengine", description="YieldForge bond pricing engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="price sample data, verify invariants, run benchmarks")
    d.add_argument("--data", default=str(ROOT / "data" / "sample_quotes.csv"))
    d.add_argument("--out", default=str(ROOT / "out"))
    d.add_argument("--n", type=int, default=20_000)
    b = sub.add_parser("bench", help="benchmarks only")
    b.add_argument("--n", type=int, default=100_000)
    b.add_argument("--scalar", type=int, default=20_000)
    b.add_argument("--out", default=str(ROOT / "out"))
    p = sub.add_parser("price", help="price one bond from the command line")
    p.add_argument("--issue", required=True)
    p.add_argument("--maturity", required=True)
    p.add_argument("--coupon", type=float, required=True, help="decimal, e.g. 0.0718")
    p.add_argument("--freq", type=int, default=2)
    p.add_argument("--dc", default="ACT/ACT ICMA")
    p.add_argument("--settle", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--ytm", type=float)
    g.add_argument("--clean", type=float)
    s = sub.add_parser("serve", help="start the API + dashboard")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        t0 = time.perf_counter()
        print(f"{BOLD}YieldForge v{__version__}{RST} {DIM}· deterministic bond pricing engine{RST}")
        price_sample(Path(a.data), Path(a.out))
        check = self_check(Path(a.data))
        benchmark(a.n, 5_000, Path(a.out))
        print(f"\n{MINT}done in {time.perf_counter() - t0:.1f}s{RST} → {a.out}/results.csv, results.json, benchmark.json")
        return 0 if check["passed"] else 1
    if a.cmd == "bench":
        benchmark(a.n, a.scalar, Path(a.out))
        return 0
    if a.cmd == "price":
        from .bond import Bond
        bond = Bond(date.fromisoformat(a.issue), date.fromisoformat(a.maturity), a.coupon, a.freq, a.dc)
        settle = date.fromisoformat(a.settle)
        r = price_from_yield(bond, settle, a.ytm) if a.ytm is not None else yield_from_price(bond, settle, a.clean)
        print(json.dumps(r.to_dict(), indent=2, default=str))
        return 0
    if a.cmd == "serve":
        import uvicorn
        print(f"{AMBER}dashboard → http://localhost:{a.port}{RST}")
        uvicorn.run("bondengine.api:app", host=a.host, port=a.port, log_level="warning")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

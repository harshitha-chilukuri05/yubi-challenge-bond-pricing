/* YieldForge dashboard */
(() => {
  const $ = id => document.getElementById(id);
  const fmt = (v, d = 4) => (v === null || v === undefined || !isFinite(v)) ? "–" : (Number(v) + 0).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = (v, d = 4) => fmt(v * 100, d) + "%";
  const SETTLE = "2026-12-07";

  const PRESETS = [
    { key: "gsec", name: "7.18% GS 2033", note: "India G-Sec · 30/360 semi", f: { identifier: "7.18% GS 2033", issue_date: "2023-08-14", maturity_date: "2033-08-14", coupon: 7.18, frequency: 2, day_count: "30/360", business_day_convention: "FOLLOWING", calendar: "IN", settlement_date: SETTLE }, mode: "yield_to_price", value: 6.55 },
    { key: "ust", name: "4.25% UST 2034", note: "ACT/ACT ICMA semi", f: { identifier: "4.25% UST 2034", issue_date: "2024-11-15", maturity_date: "2034-11-15", coupon: 4.25, frequency: 2, day_count: "ACT/ACT ICMA", business_day_convention: "FOLLOWING", calendar: "US-GOVT", settlement_date: SETTLE }, mode: "price_to_yield", value: 98.40625 },
    { key: "corp", name: "8.40% Corp 2031 · long stub", note: "first coupon 15-Mar-27", f: { identifier: "8.40% NCD 2031", issue_date: "2026-02-20", maturity_date: "2031-09-15", coupon: 8.4, frequency: 2, day_count: "30/360", business_day_convention: "MODIFIED_FOLLOWING", calendar: "IN", first_coupon_date: "2027-03-15", settlement_date: SETTLE }, mode: "price_to_yield", value: 101.25 },
    { key: "eur", name: "3.10% EUR 2035", note: "30E/360 annual · TARGET", f: { identifier: "3.10% EUR 2035", issue_date: "2025-03-31", maturity_date: "2035-03-31", coupon: 3.1, frequency: 1, day_count: "30E/360", business_day_convention: "FOLLOWING", calendar: "TARGET", settlement_date: SETTLE }, mode: "yield_to_price", value: 2.85 },
    { key: "gilt", name: "4.50% Gilt 2031 · ex-div", note: "7 bus. day ex-coupon", f: { identifier: "4.50% Gilt-style 2031", issue_date: "2021-12-15", maturity_date: "2031-12-15", coupon: 4.5, frequency: 2, day_count: "ACT/ACT ICMA", business_day_convention: "FOLLOWING", calendar: "WEEKENDS", ex_coupon_days: 7, settlement_date: SETTLE }, mode: "yield_to_price", value: 4.1 },
    { key: "zero", name: "Zero 2028", note: "ACT/365F discount bond", f: { identifier: "ZCB 30-Jun-2028", issue_date: "2025-06-30", maturity_date: "2028-06-30", coupon: 0, frequency: 0, day_count: "ACT/365F", business_day_convention: "FOLLOWING", calendar: "WEEKENDS", settlement_date: SETTLE }, mode: "yield_to_price", value: 5.9 },
    { key: "ncd", name: "9.25% Monthly 2029", note: "ACT/365F monthly pay", f: { identifier: "9.25% Monthly NCD 2029", issue_date: "2026-01-10", maturity_date: "2029-01-10", coupon: 9.25, frequency: 12, day_count: "ACT/365F", business_day_convention: "MODIFIED_FOLLOWING", calendar: "IN", settlement_date: SETTLE }, mode: "yield_to_price", value: 9.6 },
  ];

  const state = { mode: "yield_to_price", last: null, preset: "gsec", bids: [], par: null, view: "pricer" };
  const DEFAULT_PAR = [[0.5, 5.70], [1, 5.85], [2, 6.05], [3, 6.18], [5, 6.35], [7, 6.48], [10, 6.60], [15, 6.78], [20, 6.88], [30, 6.95]];
  state.par = DEFAULT_PAR.map(r => r.slice());

  // ------------------------------------------------------------------ helpers
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) {
      const d = j.detail;
      throw new Error(Array.isArray(d) ? d.map(e => `${(e.loc || []).slice(-1)[0]}: ${e.msg}`).join(" · ") : d);
    }
    return j;
  }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
  function setErr(msg) {
    const e = $("err");
    e.textContent = msg ? "⚠ " + msg : "";
    e.classList.toggle("show", !!msg);
    $("pulse").classList.toggle("err", !!msg);
    $("engine-state").textContent = msg ? "input rejected" : "engine ready";
  }
  function table(elm, headers, rows, rowClass) {
    elm.innerHTML = `<thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr class="${rowClass ? rowClass(i) : ""}">${r.map(c => typeof c === "object" && c !== null ? `<td class="${c.cls || ""}">${c.v}</td>` : `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody>`;
  }
  function kpi(label, value, hint, accent, extra = "") {
    return `<div class="kpi flash" style="--accent:${accent}"><div class="k"><span>${label}</span>${extra}</div><div class="v">${value}</div><div class="h">${hint}</div></div>`;
  }

  // -------------------------------------------------------------------- form
  const FIELDS = ["identifier", "issue_date", "maturity_date", "frequency", "day_count", "business_day_convention", "calendar", "redemption", "stub", "first_coupon_date", "ex_coupon_days", "settlement_days", "settlement_date"];
  function readForm() {
    const v = id => $("f-" + id).value;
    const bond = {
      identifier: v("identifier") || "BOND",
      issue_date: v("issue_date"), maturity_date: v("maturity_date"),
      coupon_rate: (parseFloat(v("coupon")) || 0) / 100,
      frequency: parseInt(v("frequency")), day_count: v("day_count"),
      business_day_convention: v("business_day_convention"), calendar: v("calendar"),
      redemption: parseFloat(v("redemption")) || 100,
      end_of_month: $("f-end_of_month").checked,
      first_coupon_date: v("first_coupon_date") || null,
      stub: v("stub"),
      ex_coupon_days: parseInt(v("ex_coupon_days")) || 0,
      settlement_days: parseInt(v("settlement_days")) || 0,
      extra_holidays: v("extra_holidays").split(",").map(s => s.trim()).filter(Boolean),
    };
    if (bond.frequency === 0) bond.coupon_rate = 0;
    return { bond, settlement_date: v("settlement_date") };
  }
  function applyPreset(p) {
    state.preset = p.key;
    const defaults = { redemption: 100, stub: "backward", first_coupon_date: "", ex_coupon_days: 0, settlement_days: 1 };
    const f = Object.assign({}, defaults, p.f);
    for (const k of FIELDS) if (k in f) $("f-" + k).value = f[k];
    $("f-coupon").value = f.coupon;
    $("f-end_of_month").checked = true;
    $("f-extra_holidays").value = "";
    setMode(p.mode, p.value);
    document.querySelectorAll(".chip").forEach(c => c.classList.toggle("active", c.dataset.key === p.key));
    state.bids = [];
    $("shock").value = 0; $("shock-v").textContent = "0 bp";
    reprice();
  }
  function setMode(mode, value) {
    state.mode = mode;
    document.querySelectorAll("#mode-seg button").forEach(b => b.classList.toggle("on", b.dataset.mode === mode));
    $("value-label").textContent = mode === "yield_to_price" ? "Yield to maturity (%)" : "Clean price (per 100)";
    if (value !== undefined) $("f-value").value = value;
  }

  // ------------------------------------------------------------------- price
  async function reprice() {
    const { bond, settlement_date } = readForm();
    const raw = parseFloat($("f-value").value);
    if (!isFinite(raw)) return setErr("enter a numeric yield / price");
    const value = state.mode === "yield_to_price" ? raw / 100 : raw;
    try {
      const t0 = performance.now();
      const res = await post("/api/price", { bond, settlement_date, mode: state.mode, value });
      const rtt = performance.now() - t0;
      setErr(null);
      state.last = res; state.bond = bond; state.settle = settlement_date;
      $("latency").textContent = `engine ${fmt(res.latency_us, 0)} µs · rtt ${fmt(rtt, 1)} ms`;
      renderPricer(res, bond);
      renderCashflows(res);
      renderScenarios(res);
      if (state.view === "demand") runDemand();
      if (state.view === "curve") runCurve(true);
    } catch (e) { setErr(e.message); }
  }
  const repriceSoon = debounce(reprice, 160);

  async function applyShock() {
    const s = parseInt($("shock").value);
    $("shock-v").textContent = (s > 0 ? "+" : "") + s + " bp";
    if (!state.last) return;
    const base = state.last;
    if (s === 0) { renderHero(base.result, state.bond, null); return; }
    try {
      const r = await post("/api/price", { bond: state.bond, settlement_date: state.settle, mode: "yield_to_price", value: base.result.yield_to_maturity + s / 1e4, shifts_bp: [0] });
      renderHero(r.result, state.bond, base.result);
    } catch (e) { setErr(e.message); }
  }

  function renderHero(r, bond, base) {
    $("h-name").textContent = bond.identifier;
    $("h-dc").textContent = `${bond.day_count} · ${["Zero", "Annual", "Semi"][bond.frequency] || (bond.frequency === 4 ? "Quarterly" : "Monthly")}`;
    $("h-ex").style.display = r.ex_coupon ? "" : "none";
    $("h-ex").className = "badge warn";
    let clean = fmt(r.clean_price, 4);
    $("h-clean").textContent = clean;
    $("h-dirty").textContent = fmt(r.dirty_price, 4);
    $("h-accrued").textContent = fmt(r.accrued_interest, 4);
    $("h-settle").textContent = r.settlement_date;
    if (base) {
      const d = r.clean_price - base.clean_price;
      $("h-ytm").innerHTML = `${pct(r.yield_to_maturity)} <span class="${d >= 0 ? "up" : "down"}">(${d >= 0 ? "+" : ""}${fmt(d, 4)})</span>`;
    } else $("h-ytm").textContent = pct(r.yield_to_maturity);
  }

  function renderPricer(res, bond) {
    const r = res.result, k = r.risk;
    renderHero(r, bond, null);
    $("kpis").innerHTML = [
      kpi("Modified duration", fmt(k.modified_duration, 4), "years · −(1/P)·dP/dy", "var(--amber)"),
      kpi("Macaulay duration", fmt(k.macaulay_duration, 4), "PV-weighted time (yrs)", "var(--blue)"),
      kpi("Convexity", fmt(k.convexity, 3), "(1/P)·d²P/dy²", "var(--mint)"),
      kpi("DV01", fmt(k.dv01, 5), "per 100 face, 1 bp", "var(--violet)"),
      kpi("PVBP / 1mm", fmt(k.pvbp_per_million, 2), "currency per 1mm face", "var(--coral)"),
      kpi("Yield elasticity", fmt(k.yield_elasticity, 4), "(dP/P)/(dy/y)", "var(--amber)"),
      kpi("Solver", r.solver_iterations ? `${r.solver_iterations} it` : "direct", state.mode === "price_to_yield" ? "convex log-space Newton" : "closed-form evaluation", "var(--blue)"),
      kpi("Engine latency", `${fmt(res.latency_us, 0)} µs`, "server-side, incl. schedule", "var(--mint)"),
    ].join("");
    // anatomy
    const cfs = r.cashflows;
    const pvRed = cfs.length ? Math.min(cfs[cfs.length - 1].present_value, (bond.redemption) * cfs[cfs.length - 1].discount_factor) : 0;
    const pvCpn = r.dirty_price - pvRed;
    const acc = Math.max(r.accrued_interest, 0);
    const tot = Math.max(r.dirty_price, 1e-9);
    const parts = [["PV redemption", pvRed, "var(--blue)"], ["PV coupons", Math.max(pvCpn - acc, 0), "var(--amber)"], ["of which accrued", acc, "var(--mint)"]];
    $("anatomy").innerHTML = parts.map(p => `<div style="width:${p[1] / tot * 100}%;background:${p[2]}"></div>`).join("");
    $("anatomy-legend").innerHTML = parts.map(p => `<span><i style="background:${p[2]}"></i>${p[0]} ${fmt(p[1], 3)}</span>`).join("");
    const w = cfs.length ? cfs[0].period_time : 0;
    $("trace").innerHTML =
      `Dirty = Σ CFᵢ·(1 + y/${res.result.cashflows.length && bond.frequency ? bond.frequency : 1})^−tᵢ<br>` +
      `n = ${cfs.length} flows · t₀ = ${fmt(w, 6)} periods · y = ${pct(r.yield_to_maturity, 6)}<br>` +
      `Dirty ${fmt(r.dirty_price, 8)} − Accrued ${fmt(r.accrued_interest, 8)} = <span style="color:var(--amber)">Clean ${fmt(r.clean_price, 8)}</span>`;
    // price-yield chart
    const y0 = r.yield_to_maturity, p0 = r.dirty_price;
    const curve = res.price_yield_curve.map(p => ({ x: p.yield * 100, y: p.dirty_price }));
    const dur = curve.map(p => { const dy = p.x / 100 - y0; return { x: p.x, y: p0 * (1 - k.modified_duration * dy) }; });
    const cvx = curve.map(p => { const dy = p.x / 100 - y0; return { x: p.x, y: p0 * (1 - k.modified_duration * dy + 0.5 * k.convexity * dy * dy) }; });
    const ys = curve.map(p => p.y);
    Charts.line($("chart-py"), {
      series: [{ data: curve, color: "#ffb547", width: 2.6, area: true }, { data: dur, color: "#6aa8ff", width: 1.5, dash: "6 5", animate: false }, { data: cvx, color: "#3ef0b4", width: 1.5, dash: "2 4", animate: false }],
      x: { label: "Yield to maturity (%)", fmt: v => v.toFixed(1) },
      y: { label: "Dirty price", fmt: v => v.toFixed(0), min: Math.min(...ys) * 0.97, max: Math.max(...ys) * 1.02 },
      markers: [{ x: y0 * 100, y: p0, color: "#ffb547", label: `${fmt(p0, 3)} @ ${fmt(y0 * 100, 3)}%` }],
      tooltip: p => { const dy = p.x / 100 - y0; const d1 = p0 * (1 - k.modified_duration * dy); return `<span class="t">y</span> ${p.x.toFixed(3)}%<br><span class="t">price</span> ${fmt(p.y, 4)}<br><span class="t">dur est.</span> ${fmt(d1, 4)}<br><span class="t">gap</span> ${fmt(p.y - d1, 4)}`; },
    });
  }

  function renderCashflows(res) {
    const cfs = res.result.cashflows;
    $("cf-count").textContent = `${cfs.length} flows · ΣPV = ${fmt(cfs.reduce((s, c) => s + c.present_value, 0), 6)}`;
    Charts.bars($("chart-cf"), {
      items: cfs.map(c => ({ label: c.payment_date.slice(2, 7), a: c.present_value, b: c.amount, color: c.amount > 50 ? "#6aa8ff" : "#ffb547", c })),
      outline: "#7d89a3",
      y: { label: "per 100 face", fmt: v => v.toFixed(0) },
      maxLabels: 12,
      tooltip: it => `<span class="t">pay</span> ${it.c.payment_date}<br><span class="t">amount</span> ${fmt(it.c.amount, 6)}<br><span class="t">DF</span> ${fmt(it.c.discount_factor, 8)}<br><span class="t">PV</span> ${fmt(it.c.present_value, 6)}<br><span class="t">t</span> ${fmt(it.c.period_time, 6)} periods`,
    });
    table($("tbl-cf"), ["Payment", "Accrual end", "t (periods)", "Amount", "DF", "PV"],
      cfs.map(c => [c.payment_date, c.accrual_end, fmt(c.period_time, 6), fmt(c.amount, 6), fmt(c.discount_factor, 8), fmt(c.present_value, 6)]),
      i => cfs[i].amount === 0 ? "zero-row" : "");
    table($("tbl-sched"), ["Start", "End", "Payment", "Type", "Coupon"],
      res.schedule.map(p => [p.start, p.end, p.payment === p.end ? p.payment : `<span style="color:var(--amber)">${p.payment}</span>`, p.regular ? "regular" : `<span style="color:var(--violet)">stub</span>`, fmt(p.coupon, 6)]));
  }

  function renderScenarios(res) {
    const s = res.scenarios;
    table($("tbl-scn"), ["Shift", "Yield", "Clean", "ΔP", "ΔP %", "Duration est.", "Dur+Conv est.", "Dur error", "D+C error"],
      s.map(r => [`${r.shift_bp > 0 ? "+" : ""}${r.shift_bp} bp`, pct(r.yield, 3), fmt(r.clean_price, 4),
        { v: fmt(r.change, 4), cls: r.change > 0 ? "pos" : r.change < 0 ? "neg" : "" },
        { v: fmt(r.change_pct, 3) + "%", cls: r.change > 0 ? "pos" : r.change < 0 ? "neg" : "" },
        fmt(r.duration_approx, 4), fmt(r.convexity_approx, 4), fmt(r.duration_error, 5), fmt(r.convexity_error, 6)]),
      i => s[i].shift_bp === 0 ? "cut" : "");
    Charts.line($("chart-err"), {
      series: [{ data: s.map(r => ({ x: r.shift_bp, y: r.duration_error })), color: "#6aa8ff", width: 2.4, area: true },
               { data: s.map(r => ({ x: r.shift_bp, y: r.convexity_error })), color: "#3ef0b4", width: 2.4 }],
      x: { label: "Parallel shift (bp)", fmt: v => v },
      y: { label: "Error (price pts)", fmt: v => v.toFixed(2) },
      tooltip: p => { const r = s.find(q => q.shift_bp === p.x); return `<span class="t">shift</span> ${p.x} bp<br><span class="t">dur err</span> ${fmt(r.duration_error, 5)}<br><span class="t">d+c err</span> ${fmt(r.convexity_error, 6)}`; },
    });
  }

  // ------------------------------------------------------------------ demand
  const NAMES = ["PSU Bank A", "Life Insurer", "Mutual Fund 1", "Mutual Fund 2", "Pvt Bank B", "Pvt Bank C", "Provident Fund", "General Insurer", "FPI Desk", "Co-op Bank", "Pension Fund", "Primary Dealer"];
  function seedBids(random) {
    const y = state.last ? state.last.result.yield_to_maturity : 0.065;
    state.bids = NAMES.map((n, i) => {
      const off = random ? (Math.random() - 0.35) * 0.006 : (i - 3) * 0.00045;
      const q = random ? Math.round((300 + Math.random() * 1700) / 50) * 50 : 400 + ((i * 337) % 1200);
      return { bidder: n, yield: +(y + off).toFixed(5), quantity: q };
    });
  }
  function renderBidTable() {
    $("tbl-bids").innerHTML = `<thead><tr><th>Bidder</th><th>Yield %</th><th>Quantity</th><th></th></tr></thead><tbody>${state.bids.map((b, i) =>
      `<tr><td><input data-i="${i}" data-k="bidder" value="${b.bidder}"></td><td><input data-i="${i}" data-k="yield" type="number" step="0.0001" value="${(b.yield * 100).toFixed(4)}"></td><td><input data-i="${i}" data-k="quantity" type="number" step="50" value="${b.quantity}"></td><td><button class="btn sm ghost" data-del="${i}">✕</button></td></tr>`).join("")}</tbody>`;
  }
  async function runDemand() {
    if (!state.bond) return;
    if (!state.bids.length) { seedBids(false); renderBidTable(); }
    const offer = parseFloat($("offer").value);
    $("offer-v").textContent = offer.toLocaleString();
    const impact = parseFloat($("impact").value);
    try {
      const d = await post("/api/demand", { bond: state.bond, settlement_date: state.settle, offer_size: offer, bids: state.bids, impact_block: impact > 0 ? impact : null });
      setErr(null);
      const eps = d.fit ? d.fit.elasticity : d.arc_elasticity;
      $("d-kpis").innerHTML = [
        kpi("Cut-off yield", pct(d.cutoff_yield, 4), `clean ${fmt(d.cutoff_price, 4)}`, "var(--amber)"),
        kpi("Bid-to-cover", fmt(d.bid_to_cover, 2) + "×", d.undersubscribed ? "UNDERSUBSCRIBED" : `demand ${d.total_demand.toLocaleString()}`, d.undersubscribed ? "var(--coral)" : "var(--mint)"),
        kpi("Elasticity ε (fit)", fmt(eps, 2), d.fit ? `R² ${fmt(d.fit.r_squared, 3)} · ln Q = a + ε ln P` : "arc estimate", "var(--violet)"),
        kpi("Arc ε @ cut-off", fmt(d.arc_elasticity, 2), `marginal fill ${fmt(d.marginal_fill_ratio * 100, 1)}%`, "var(--blue)"),
      ].join("");
      const pts = d.levels.slice().reverse().map(l => ({ x: l.cumulative, y: l.price, l }));
      const step = [{ x: 0, y: d.levels[0].price, l: d.levels[0] }];
      d.levels.forEach(l => step.push({ x: l.cumulative - l.quantity, y: l.price, l }, { x: l.cumulative, y: l.price, l }));
      const fit = d.fit ? d.fit.curve.map(c => ({ x: c.quantity, y: c.price })).sort((a, b) => a.x - b.x) : [];
      Charts.line($("chart-demand"), {
        series: [{ data: step, color: "#ffb547", width: 2.4, area: true }, { data: fit, color: "#b18cff", width: 1.8, dash: "5 5", animate: false }],
        x: { label: "Cumulative quantity", fmt: v => v >= 1000 ? (v / 1000) + "k" : v, min: 0 },
        y: { label: "Clean price", fmt: v => v.toFixed(2) },
        vlines: [{ x: offer, color: "#ff6b7a", label: `offer ${offer.toLocaleString()}` }],
        markers: [{ x: Math.min(offer, d.total_demand), y: d.cutoff_price, color: "#3ef0b4", label: `cut-off ${fmt(d.cutoff_price, 3)}` }],
        tooltip: p => `<span class="t">Q</span> ${p.x.toLocaleString()}<br><span class="t">price</span> ${fmt(p.y, 4)}<br><span class="t">yield</span> ${pct(p.l.yield, 4)}`,
      });
      table($("tbl-allot"), ["Bidder", "Yield", "Price", "Bid", "Allotted"],
        d.allotments.map(a => [a.bidder, pct(a.yield, 3), fmt(a.price, 4), a.bid_quantity.toLocaleString(), { v: fmt(a.allotted, 1), cls: a.allotted > 0 ? "pos" : "" }]),
        i => Math.abs(d.allotments[i].price - d.cutoff_price) < 1e-9 ? "cut" : "");
      $("impact-out").innerHTML = d.impact
        ? `ΔQ = ${d.impact.block.toLocaleString()} · ε = ${fmt(d.impact.elasticity_used, 3)}<br>P₀ ${fmt(d.impact.price_before, 4)} → P₁ <span style="color:var(--coral)">${fmt(d.impact.price_after, 4)}</span><br>impact ${fmt(d.impact.price_change, 4)} (${fmt(d.impact.price_change_pct, 3)}%)<br>discriminatory avg ${fmt(d.discriminatory_avg_price, 4)}`
        : "Need ≥ 2 price levels for an elasticity estimate.";
    } catch (e) { setErr(e.message); }
  }

  // ------------------------------------------------------------------- curve
  function renderParTable() {
    $("tbl-par").innerHTML = `<thead><tr><th>Tenor (y)</th><th>Par yield %</th></tr></thead><tbody>${state.par.map((r, i) =>
      `<tr><td><input data-pi="${i}" data-pk="0" type="number" step="0.25" value="${r[0]}"></td><td><input data-pi="${i}" data-pk="1" type="number" step="0.01" value="${r[1].toFixed(2)}"></td></tr>`).join("")}</tbody>`;
  }
  async function runCurve(syncPrice) {
    if (!state.bond) return;
    if (syncPrice && state.last) $("c-price").value = state.last.result.clean_price.toFixed(4);
    try {
      const c = await post("/api/curve", { bond: state.bond, settlement_date: state.settle, clean_price: parseFloat($("c-price").value), tenors: state.par.map(r => r[0]), rates: state.par.map(r => r[1] / 100), rate_type: "par" });
      setErr(null);
      const z = c.z_spread;
      $("c-kpis").innerHTML = [
        kpi("Z-spread", `${fmt(z.z_spread_bp, 2)} bp`, `${z.iterations} Newton iterations`, z.z_spread_bp >= 0 ? "var(--amber)" : "var(--coral)"),
        kpi("Model clean (curve)", fmt(z.model_clean_price, 4), "discounted at zero curve", "var(--blue)"),
        kpi("Market clean", fmt(z.market_dirty_price - z.accrued_interest, 4), "input", "var(--mint)"),
        kpi("Rich / cheap", fmt(z.model_clean_price - (z.market_dirty_price - z.accrued_interest), 4), "model − market (pts)", "var(--violet)"),
      ].join("");
      Charts.line($("chart-curve"), {
        series: [{ data: c.curve.map(p => ({ x: p.tenor, y: p.zero_rate * 100, p })), color: "#ffb547", width: 2.6, area: true },
                 { data: c.curve.map(p => ({ x: p.tenor, y: p.forward_rate * 100 })), color: "#6aa8ff", width: 1.6, dash: "6 5", animate: false },
                 { data: state.par.map(r => ({ x: r[0], y: r[1] })), color: "#3ef0b4", width: 0, animate: false }],
        x: { label: "Tenor (years)", fmt: v => v },
        y: { label: "Rate (%)", fmt: v => v.toFixed(2) },
        markers: state.par.map(r => ({ x: r[0], y: r[1], color: "#3ef0b4" })),
        tooltip: q => `<span class="t">tenor</span> ${fmt(q.x, 2)}y<br><span class="t">zero</span> ${fmt(q.y, 4)}%<br><span class="t">DF</span> ${fmt(q.p.discount_factor, 6)}<br><span class="t">fwd</span> ${fmt(q.p.forward_rate * 100, 4)}%`,
      });
    } catch (e) { setErr(e.message); }
  }

  // ------------------------------------------------------------------- batch
  async function runBatch(csvText) {
    const btn = $("run-batch");
    btn.innerHTML = `<span class="spinner"></span> pricing…`; btn.disabled = true;
    try {
      const body = csvText ? { csv_text: csvText } : { synthetic_count: parseInt($("n-bonds").value), seed: parseInt($("seed").value) };
      const b = await post("/api/batch", body);
      setErr(null);
      $("gauges").innerHTML = [
        kpi("Kernel throughput", `${Math.round(b.kernel_throughput_per_s).toLocaleString()}/s`, `${fmt(b.kernel_ms, 1)} ms for ${b.count.toLocaleString()} bonds`, "var(--amber)"),
        kpi("End-to-end", `${Math.round(b.end_to_end_throughput_per_s).toLocaleString()}/s`, `incl. schedule build ${fmt(b.schedule_build_ms, 0)} ms`, "var(--blue)"),
        kpi("Newton iterations", b.newton_iterations, `max ${b.max_cashflows} flows per bond`, "var(--mint)"),
        kpi("Rejected rows", b.error_count, b.error_count ? (b.errors[0].error || "").slice(0, 38) : "all quotes valid", b.error_count ? "var(--coral)" : "var(--mint)"),
      ].join("");
      const h = b.yield_histogram;
      Charts.bars($("chart-hist"), {
        items: h.counts.map((c, i) => ({ label: h.edges[i].toFixed(0) + "%", a: c, color: "#b18cff", lo: h.edges[i], hi: h.edges[i + 1] })),
        y: { label: "bonds", fmt: v => v.toFixed(0) }, x: { label: "YTM distribution" }, maxLabels: 9,
        tooltip: it => `${it.lo.toFixed(1)}% – ${it.hi.toFixed(1)}%<br><span class="t">count</span> ${it.a}`,
      });
      $("batch-notes").innerHTML = `avg YTM ${pct(b.summary.avg_ytm, 3)}<br>avg mod. duration ${fmt(b.summary.avg_mod_duration, 3)}<br>book DV01 (per 100 × N) ${fmt(b.summary.total_dv01, 3)}<br><br>Universe mixes 6 day counts, 4 calendars, front &amp; back stubs, ex-coupon, zero coupons, negative yields and deep-discount prices.`;
      $("batch-count").textContent = `showing ${b.rows.length} of ${b.count.toLocaleString()}`;
      table($("tbl-batch"), ["ID", "Quote", "Day count", "Freq", "Maturity", "YTM", "Clean", "Accrued", "Mod dur", "Convexity"],
        b.rows.map(r => [r.id, r.quote_type === "yield" ? pct(r.quote, 3) : fmt(r.quote, 3), r.day_count, r.frequency, r.maturity, pct(r.ytm, 4), fmt(r.clean, 4), fmt(r.accrued, 4), fmt(r.mod_duration, 3), fmt(r.convexity, 2)]));
    } catch (e) { setErr(e.message); }
    btn.innerHTML = "▶ Run batch"; btn.disabled = false;
  }

  // ------------------------------------------------------------------ ticker
  async function buildTicker() {
    const items = await Promise.all(PRESETS.map(async p => {
      try {
        const f = Object.assign({ redemption: 100, stub: "backward", ex_coupon_days: 0, settlement_days: 1, end_of_month: true }, p.f);
        const bond = { ...f, coupon_rate: f.coupon / 100, first_coupon_date: f.first_coupon_date || null };
        delete bond.coupon; delete bond.settlement_date;
        const r = await post("/api/price", { bond, settlement_date: f.settlement_date, mode: p.mode, value: p.mode === "yield_to_price" ? p.value / 100 : p.value, shifts_bp: [0] });
        const res = r.result, prem = res.clean_price - 100;
        return `<span data-key="${p.key}">${p.name} <b>${fmt(res.clean_price, 3)}</b> <span class="${prem >= 0 ? "up" : "down"}">${prem >= 0 ? "▲" : "▼"} ${fmt(res.yield_to_maturity * 100, 3)}%</span> · D ${fmt(res.risk.modified_duration, 2)}</span>`;
      } catch { return ""; }
    }));
    const html = items.join("");
    $("ticker").innerHTML = html + html;
    $("ticker").querySelectorAll("[data-key]").forEach(s => s.addEventListener("click", () => applyPreset(PRESETS.find(p => p.key === s.dataset.key))));
  }

  // -------------------------------------------------------------------- init
  async function init() {
    const meta = await (await fetch("/api/meta")).json();
    const fill = (id, arr) => { $(id).innerHTML = arr.map(v => `<option value="${v}">${v}</option>`).join(""); };
    fill("f-day_count", meta.day_counts);
    fill("f-business_day_convention", meta.business_day_conventions);
    fill("f-calendar", meta.calendars);
    $("presets").innerHTML = PRESETS.map(p => `<button class="chip" data-key="${p.key}" title="${p.note}">${p.name}</button>`).join("");
    $("presets").addEventListener("click", e => { const k = e.target.dataset.key; if (k) applyPreset(PRESETS.find(p => p.key === k)); });

    document.querySelectorAll("aside input, aside select").forEach(n => n.addEventListener("input", repriceSoon));
    $("mode-seg").addEventListener("click", e => {
      const m = e.target.dataset.mode; if (!m || m === state.mode || !state.last) return;
      const r = state.last.result;
      setMode(m, m === "yield_to_price" ? (r.yield_to_maturity * 100).toFixed(6) : r.clean_price.toFixed(6));
      reprice();
    });
    $("shock").addEventListener("input", debounce(applyShock, 40));

    $("tabs").addEventListener("click", e => {
      const b = e.target.closest(".tab"); if (!b) return;
      state.view = b.dataset.view;
      document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t === b));
      document.querySelectorAll(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + state.view));
      if (state.view === "demand") runDemand();
      if (state.view === "curve") { renderParTable(); runCurve(true); }
      if (state.view === "batch" && !$("tbl-batch").innerHTML) runBatch();
      if (state.last && ["pricer", "cashflows", "scenarios"].includes(state.view)) { renderPricer(state.last, state.bond); renderCashflows(state.last); renderScenarios(state.last); }
    });

    // demand
    $("offer").addEventListener("input", debounce(runDemand, 60));
    $("impact").addEventListener("input", debounce(runDemand, 200));
    $("tbl-bids").addEventListener("input", debounce(e => {
      const t = e.target, i = +t.dataset.i, k = t.dataset.k; if (!k) return;
      state.bids[i][k] = k === "bidder" ? t.value : k === "yield" ? parseFloat(t.value) / 100 : parseFloat(t.value);
      runDemand();
    }, 250));
    $("tbl-bids").addEventListener("click", e => { const d = e.target.dataset.del; if (d !== undefined) { state.bids.splice(+d, 1); renderBidTable(); runDemand(); } });
    $("add-bid").addEventListener("click", () => { const y = state.last ? state.last.result.yield_to_maturity : .065; state.bids.push({ bidder: "New bidder " + (state.bids.length + 1), yield: +(y + .001).toFixed(5), quantity: 500 }); renderBidTable(); runDemand(); });
    $("rand-bids").addEventListener("click", () => { seedBids(true); renderBidTable(); runDemand(); });

    // curve
    $("c-price").addEventListener("input", debounce(() => runCurve(false), 200));
    $("tbl-par").addEventListener("input", debounce(e => { const t = e.target; if (t.dataset.pi === undefined) return; state.par[+t.dataset.pi][+t.dataset.pk] = parseFloat(t.value); runCurve(false); }, 250));
    const reshape = fn => { state.par = state.par.map(([t, r]) => [t, +fn(t, r).toFixed(4)]); renderParTable(); runCurve(false); };
    $("par-steep").addEventListener("click", () => reshape((t, r) => r + (t - 5) * 0.03));
    $("par-flat").addEventListener("click", () => reshape((t, r) => r - (t - 5) * 0.03));
    $("par-invert").addEventListener("click", () => reshape((t, r) => 7.4 - (r - 5.7) * 0.9));
    $("par-reset").addEventListener("click", () => { state.par = DEFAULT_PAR.map(r => r.slice()); renderParTable(); runCurve(false); });

    // batch
    $("n-bonds").addEventListener("input", () => $("n-v").textContent = parseInt($("n-bonds").value).toLocaleString());
    $("run-batch").addEventListener("click", () => runBatch());
    const drop = $("drop");
    drop.addEventListener("click", () => $("file").click());
    $("file").addEventListener("change", async e => { const f = e.target.files[0]; if (f) runBatch(await f.text()); });
    drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", async e => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer.files[0]; if (f) runBatch(await f.text()); });

    setInterval(() => { $("clock").textContent = new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata" }) + " IST"; }, 1000);
    window.addEventListener("resize", debounce(() => { if (state.last) { renderPricer(state.last, state.bond); renderCashflows(state.last); renderScenarios(state.last); } }, 200));

    applyPreset(PRESETS[0]);
    buildTicker();
  }
  init();
})();

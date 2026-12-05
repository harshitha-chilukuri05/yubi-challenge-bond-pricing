/* Tiny dependency-free SVG charting (line / step / area / bars) with hover tooltips. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const M = { l: 58, r: 18, t: 14, b: 38 };

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }

  function niceTicks(min, max, count = 6) {
    if (!isFinite(min) || !isFinite(max)) return [];
    if (min === max) { min -= 1; max += 1; }
    const span = max - min;
    const step0 = span / count;
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const norm = step0 / mag;
    const step = (norm >= 5 ? 10 : norm >= 2 ? 5 : norm >= 1 ? 2 : 1) * mag;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }

  function frame(container, opts) {
    container.innerHTML = "";
    container.style.position = "relative";
    const W = container.clientWidth || 600, H = container.clientHeight || 300;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" }, container);
    const tip = document.createElement("div");
    tip.className = "tooltip";
    container.appendChild(tip);
    const iw = W - M.l - M.r, ih = H - M.t - M.b;
    return { svg, tip, W, H, iw, ih };
  }

  function axes(f, sx, sy, xt, yt, opts) {
    const g = el("g", { class: "grid" }, f.svg);
    const ax = el("g", { class: "axis" }, f.svg);
    yt.forEach(v => {
      const y = sy(v);
      el("line", { x1: M.l, x2: f.W - M.r, y1: y, y2: y, "stroke-dasharray": "2 4" }, g);
      const t = el("text", { x: M.l - 8, y: y + 3.5, "text-anchor": "end" }, ax);
      t.textContent = (opts.y.fmt || String)(v);
    });
    xt.forEach(v => {
      const x = sx(v);
      el("line", { x1: x, x2: x, y1: f.H - M.b, y2: f.H - M.b + 4 }, ax);
      const t = el("text", { x, y: f.H - M.b + 16, "text-anchor": "middle" }, ax);
      t.textContent = (opts.x.fmt || String)(v);
    });
    el("line", { x1: M.l, x2: f.W - M.r, y1: f.H - M.b, y2: f.H - M.b }, ax);
    if (opts.x.label) { const t = el("text", { x: M.l + f.iw / 2, y: f.H - 4, "text-anchor": "middle", class: "axis-title" }, f.svg); t.textContent = opts.x.label; }
    if (opts.y.label) { const t = el("text", { x: 12, y: M.t + f.ih / 2, "text-anchor": "middle", class: "axis-title", transform: `rotate(-90 12 ${M.t + f.ih / 2})` }, f.svg); t.textContent = opts.y.label; }
  }

  function line(container, opts) {
    const f = frame(container, opts);
    const all = opts.series.flatMap(s => s.data);
    if (!all.length) return;
    let xmin = opts.x.min ?? Math.min(...all.map(p => p.x)), xmax = opts.x.max ?? Math.max(...all.map(p => p.x));
    let ymin = opts.y.min ?? Math.min(...all.map(p => p.y)), ymax = opts.y.max ?? Math.max(...all.map(p => p.y));
    (opts.vlines || []).forEach(v => { xmin = Math.min(xmin, v.x); xmax = Math.max(xmax, v.x); });
    const pad = (ymax - ymin) * 0.08 || 1;
    if (opts.y.min === undefined) ymin -= pad;
    if (opts.y.max === undefined) ymax += pad;
    const sx = v => M.l + (v - xmin) / (xmax - xmin || 1) * f.iw;
    const sy = v => M.t + (1 - (v - ymin) / (ymax - ymin || 1)) * f.ih;
    axes(f, sx, sy, niceTicks(xmin, xmax, opts.x.ticks || 7), niceTicks(ymin, ymax, 5), opts);

    const defs = el("defs", {}, f.svg);
    const clip = el("clipPath", { id: "clip-" + container.id }, defs);
    el("rect", { x: M.l, y: M.t, width: f.iw, height: f.ih }, clip);
    const plot = el("g", { "clip-path": `url(#clip-${container.id})` }, f.svg);

    opts.series.forEach((s, i) => {
      if (!s.data.length) return;
      let d = "";
      s.data.forEach((p, j) => {
        const X = sx(p.x), Y = sy(p.y);
        if (j === 0) d += `M${X},${Y}`;
        else if (s.step) d += `H${X}V${Y}`;
        else d += `L${X},${Y}`;
      });
      if (s.area) {
        const gid = `g-${container.id}-${i}`;
        const lg = el("linearGradient", { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
        el("stop", { offset: 0, "stop-color": s.color, "stop-opacity": .28 }, lg);
        el("stop", { offset: 1, "stop-color": s.color, "stop-opacity": 0 }, lg);
        const last = s.data[s.data.length - 1], first = s.data[0];
        el("path", { d: `${d}L${sx(last.x)},${sy(ymin)}L${sx(first.x)},${sy(ymin)}Z`, fill: `url(#${gid})` }, plot);
      }
      const path = el("path", { d, fill: "none", stroke: s.color, "stroke-width": s.width || 2, "stroke-dasharray": s.dash || "", "stroke-linejoin": "round", "stroke-linecap": "round" }, plot);
      if (s.animate !== false) {
        const len = path.getTotalLength ? path.getTotalLength() : 0;
        if (len) { path.style.strokeDasharray = s.dash || `${len}`; if (!s.dash) { path.style.strokeDashoffset = len; path.getBoundingClientRect(); path.style.transition = "stroke-dashoffset .9s cubic-bezier(.2,.8,.2,1)"; path.style.strokeDashoffset = 0; } }
      }
    });
    (opts.vlines || []).forEach(v => {
      el("line", { x1: sx(v.x), x2: sx(v.x), y1: M.t, y2: f.H - M.b, stroke: v.color, "stroke-width": 1.5, "stroke-dasharray": "5 4" }, f.svg);
      if (v.label) { const t = el("text", { x: sx(v.x) + 6, y: M.t + 12, fill: v.color, "font-size": 11, "font-family": "JetBrains Mono, monospace" }, f.svg); t.textContent = v.label; }
    });
    (opts.markers || []).forEach(m => {
      el("circle", { cx: sx(m.x), cy: sy(m.y), r: 9, fill: m.color, opacity: .18 }, f.svg);
      el("circle", { cx: sx(m.x), cy: sy(m.y), r: 4.5, fill: m.color, stroke: "#070a12", "stroke-width": 2 }, f.svg);
      if (m.label) { const t = el("text", { x: sx(m.x) + 10, y: sy(m.y) - 10, fill: m.color, "font-size": 11, "font-family": "JetBrains Mono, monospace" }, f.svg); t.textContent = m.label; }
    });

    // hover
    const hs = opts.series[opts.hover ?? 0];
    if (!hs || !hs.data.length) return;
    const cross = el("line", { y1: M.t, y2: f.H - M.b, stroke: "#4b5672", "stroke-width": 1, opacity: 0 }, f.svg);
    const dot = el("circle", { r: 5, fill: hs.color, stroke: "#070a12", "stroke-width": 2, opacity: 0 }, f.svg);
    const hit = el("rect", { x: M.l, y: M.t, width: f.iw, height: f.ih, fill: "transparent" }, f.svg);
    hit.addEventListener("mousemove", e => {
      const r = f.svg.getBoundingClientRect();
      const px = (e.clientX - r.left) * (f.W / r.width);
      const xv = xmin + (px - M.l) / f.iw * (xmax - xmin);
      let best = hs.data[0];
      for (const p of hs.data) if (Math.abs(p.x - xv) < Math.abs(best.x - xv)) best = p;
      const X = sx(best.x), Y = sy(best.y);
      cross.setAttribute("x1", X); cross.setAttribute("x2", X); cross.setAttribute("opacity", 1);
      dot.setAttribute("cx", X); dot.setAttribute("cy", Y); dot.setAttribute("opacity", 1);
      f.tip.innerHTML = opts.tooltip ? opts.tooltip(best) : `${best.x}, ${best.y}`;
      f.tip.style.left = (X / f.W * r.width) + "px";
      f.tip.style.top = (Y / f.H * r.height) + "px";
      f.tip.style.opacity = 1;
    });
    hit.addEventListener("mouseleave", () => { cross.setAttribute("opacity", 0); dot.setAttribute("opacity", 0); f.tip.style.opacity = 0; });
  }

  function bars(container, opts) {
    const f = frame(container, opts);
    const items = opts.items;
    if (!items.length) return;
    const ymax = Math.max(...items.map(i => Math.max(i.a, i.b || 0))) * 1.08 || 1;
    const ymin = Math.min(0, ...items.map(i => Math.min(i.a, i.b ?? 0)));
    const sy = v => M.t + (1 - (v - ymin) / (ymax - ymin)) * f.ih;
    const bw = f.iw / items.length;
    const sx = i => M.l + i * bw + bw / 2;
    const yt = niceTicks(ymin, ymax, 5);
    const every = Math.ceil(items.length / (opts.maxLabels || 10));
    const xt = items.map((_, i) => i).filter(i => i % every === 0);
    axes(f, i => sx(i), sy, xt, yt, { x: { fmt: i => items[i].label, label: opts.x?.label }, y: opts.y || {} });
    items.forEach((it, i) => {
      const w = Math.max(2, bw * 0.62);
      const x = sx(i) - w / 2;
      if (it.b !== undefined) el("rect", { x, y: sy(Math.max(it.b, 0)), width: w, height: Math.abs(sy(it.b) - sy(0)), fill: "none", stroke: opts.outline || "#4b5672", "stroke-width": 1, rx: 2 }, f.svg);
      const r = el("rect", { x, y: sy(0), width: w, height: 0, fill: it.color || opts.color, rx: 2, opacity: .9 }, f.svg);
      requestAnimationFrame(() => { r.style.transition = `all .6s cubic-bezier(.2,.8,.2,1) ${Math.min(i * 8, 400)}ms`; r.setAttribute("y", sy(Math.max(it.a, 0))); r.setAttribute("height", Math.abs(sy(it.a) - sy(0))); });
      const hit = el("rect", { x: sx(i) - bw / 2, y: M.t, width: bw, height: f.ih, fill: "transparent" }, f.svg);
      hit.addEventListener("mousemove", e => {
        const rr = f.svg.getBoundingClientRect();
        f.tip.innerHTML = opts.tooltip(it);
        f.tip.style.left = (sx(i) / f.W * rr.width) + "px";
        f.tip.style.top = (sy(Math.max(it.a, it.b || 0)) / f.H * rr.height) + "px";
        f.tip.style.opacity = 1;
        hit.setAttribute("fill", "rgba(255,255,255,.03)");
      });
      hit.addEventListener("mouseleave", () => { f.tip.style.opacity = 0; hit.setAttribute("fill", "transparent"); });
    });
  }

  window.Charts = { line, bars };
})();

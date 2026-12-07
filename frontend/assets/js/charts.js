/*
 * Small SVG charts for the analytics pages (Module 3), without a chart library.
 *
 * Rules (shared data-viz method): thin marks (2px lines, columns at most 24px wide with a
 * 4px rounded end on a square baseline), hairline grid, one y-axis, a legend for two or
 * more series, a crosshair or per-column tooltip on hover and keyboard focus, and a table
 * view on the page for every chart. Text uses the text inks, never the series colours.
 * Labels come from API data, so they are always set with textContent, never innerHTML.
 *
 * Forecasts (workforce planning): `split` is the index of the first forecast month; a vertical
 * hairline marks today, forecast columns are lighter and a series with `dashFrom` continues as a
 * dashed line (the usual reading of a projection). `band` draws a range (low–high) behind the lines.
 *
 * Usage (Alpine):  <div class="chart" x-effect="charts.line($el, { labels, series: [...] })"></div>
 * A chart re-renders by itself when its container changes size (e.g. a tab becomes visible).
 */

const CHART_COLORS = {
  series: ['#3a6df0', '#ff7a45'], // validated pair (CVD ΔE 29.9); orange needs labels or a table view
  grid: '#eceef2',
  axis: '#d9dbe2',
  ink: '#8b8f9a',
  ink2: '#4a4d57',
  spark: '#b4b8c2',
  reference: '#8b8f9a', // neutral reference series (e.g. "without new hires"); never a categorical slot
  surface: '#ffffff',
};
const SVG_NS = 'http://www.w3.org/2000/svg';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/* Number formatting shared by the analytics pages. */
const num = {
  compact(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    const a = Math.abs(v);
    if (a >= 1e9) return `${Number((v / 1e9).toFixed(a >= 1e10 ? 0 : 1))}B`;
    if (a >= 1e6) return `${Number((v / 1e6).toFixed(a >= 1e7 ? 1 : 2))}M`;
    if (a >= 1e4) return `${Math.round(v / 1e3)}K`;
    return Number(v).toLocaleString('en-GB', { maximumFractionDigits: 1 });
  },
  /** A value with its unit: "16.3 %", "31 days", "₺18.6M", "12.8 h". */
  format(v, unit, digits) {
    if (v === null || v === undefined) return '—';
    const d = digits ?? (Math.abs(v) < 10 ? 1 : 0);
    const plain = Number(v).toLocaleString('en-GB', { minimumFractionDigits: 0, maximumFractionDigits: d });
    if (unit === '%') return `${Number(v).toLocaleString('en-GB', { maximumFractionDigits: 1 })} %`;
    if (unit === 'TRY') return `₺${num.compact(v)}`;
    if (unit === 'days') return `${plain} days`;
    if (unit === 'h') return `${plain} h`;
    return unit ? `${plain} ${unit}` : plain;
  },
  /** "2026-03" → "Mar 26". */
  month(label, withYear = true) {
    const [y, m] = label.split('-').map(Number);
    return withYear ? `${MONTHS[m - 1]} ${String(y).slice(2)}` : MONTHS[m - 1];
  },
  monthLong(label) {
    if (!label) return '';
    const [y, m] = label.split('-').map(Number);
    return new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
  },
};

const charts = (() => {
  const observer = typeof ResizeObserver === 'function'
    ? new ResizeObserver((entries) => entries.forEach((e) => {
      const box = e.target;
      if (box._chart && Math.round(e.contentRect.width) !== box._chart.width) box._chart.render();
    }))
    : null;

  function node(tag, attrs = {}, parent = null) {
    const n = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
    if (parent) parent.appendChild(n);
    return n;
  }

  function text(parent, x, y, value, attrs = {}) {
    const t = node('text', { x, y, fill: CHART_COLORS.ink, 'font-size': 11.5, ...attrs }, parent);
    t.textContent = value;
    return t;
  }

  /** Round axis ticks that cover [lo, hi]. */
  function scale(lo, hi, count = 4) {
    if (hi === lo) { hi = lo + 1; lo = Math.max(0, lo - 1); }
    const raw = (hi - lo) / count;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    const min = Math.floor(lo / step) * step;
    const max = Math.ceil(hi / step) * step;
    const ticks = [];
    for (let v = min; v <= max + step / 2; v += step) ticks.push(Number(v.toFixed(10)));
    return { min, max, ticks };
  }

  /** Clear the container, attach the tooltip and remember how to draw again on resize. */
  function mount(box, render) {
    box.classList.add('chart-box');
    box._chart = { render, width: 0 };
    if (observer && !box._observed) { observer.observe(box); box._observed = true; }
    const width = Math.round(box.clientWidth);
    box._chart.width = width;
    box.replaceChildren();
    if (width < 40) return null; // hidden (e.g. an inactive tab): drawn when it becomes visible
    const tip = document.createElement('div');
    tip.className = 'chart-tip';
    tip.hidden = true;
    box.appendChild(tip);
    return { width, tip };
  }

  function showTip(box, tip, title, rows, x, y) {
    tip.replaceChildren();
    const head = document.createElement('div');
    head.className = 'chart-tip-title';
    head.textContent = title;
    tip.appendChild(head);
    rows.forEach((r) => {
      const row = document.createElement('div');
      row.className = 'chart-tip-row';
      const key = document.createElement('i');
      key.style.background = r.color;
      const value = document.createElement('b');
      value.textContent = r.value;
      const name = document.createElement('span');
      name.textContent = r.name;
      row.append(key, value, name);
      tip.appendChild(row);
    });
    tip.hidden = false;
    const w = tip.offsetWidth;
    const left = Math.min(Math.max(x + 12, 0), box.clientWidth - w);
    tip.style.left = `${x + 12 + w > box.clientWidth ? Math.max(x - w - 12, 0) : left}px`;
    tip.style.top = `${Math.max(y - 10, 0)}px`;
  }

  function legend(box, series, kind) {
    if (series.length < 2) return;
    const l = document.createElement('div');
    l.className = 'chart-legend';
    series.forEach((s) => {
      const item = document.createElement('span');
      const key = document.createElement('i');
      key.className = s.band ? 'band' : kind === 'line' ? (s.dashed ? 'line dashed' : 'line') : 'rect';
      if (s.dashed) key.style.color = s.color;
      else key.style.background = s.color;
      const name = document.createElement('span');
      name.textContent = s.name;
      item.append(key, name);
      l.appendChild(item);
    });
    box.appendChild(l);
  }

  /** Month labels ("Jan 26") by default; ``categories`` shows the labels as they are. */
  function xLabels(svg, labels, xOf, y, plotWidth, categories) {
    const every = Math.max(1, Math.ceil(labels.length / Math.max(1, Math.floor(plotWidth / 46))));
    labels.forEach((label, i) => {
      if ((labels.length - 1 - i) % every) return; // keep the latest month labelled
      const first = i === 0 || label.endsWith('-01');
      text(svg, xOf(i), y, categories ? label : num.month(label, first), { 'text-anchor': 'middle' });
    });
  }

  function tipTitle(opts, i) {
    return opts.categories ? `${opts.categoryName || ''}${opts.labels[i]}` : num.monthLong(opts.labels[i]);
  }

  function yAxis(svg, ticks, yOf, left, right) {
    ticks.forEach((v) => {
      node('line', { x1: left, x2: right, y1: yOf(v), y2: yOf(v), stroke: CHART_COLORS.grid, 'stroke-width': 1 }, svg);
      text(svg, left - 8, yOf(v) + 4, num.compact(v), { 'text-anchor': 'end' });
    });
  }

  function leftMargin(ticks) {
    return 14 + Math.max(...ticks.map((v) => num.compact(v).length)) * 6.6;
  }

  /** One or two series over time. Options: labels, series [{name, values, color}], unit, target, zero, height. */
  function line(box, opts) {
    const render = () => {
      const m = mount(box, render);
      if (!m) return;
      const series = opts.series.map((s, i) => ({ color: CHART_COLORS.series[i], ...s }));
      const band = opts.band || null;
      const values = series.flatMap((s) => s.values).concat(band ? [...band.low, ...band.high] : [])
        .filter((v) => v !== null && v !== undefined);
      const height = opts.height || 210;
      if (!values.length) { empty(box, opts.empty); return; }
      let lo = Math.min(...values, opts.target ?? Infinity);
      let hi = Math.max(...values, opts.target ?? -Infinity);
      if (opts.zero !== false) lo = Math.min(0, lo);
      else { const pad = (hi - lo) * 0.15 || 1; lo = Math.max(0, lo - pad); hi += pad; }
      const s = scale(lo, hi);
      const top = 14; const bottom = height - 26;
      const left = leftMargin(s.ticks); const right = m.width - 54;
      const n = opts.labels.length;
      const xOf = (i) => (n === 1 ? (left + right) / 2 : left + (i * (right - left)) / (n - 1));
      const yOf = (v) => bottom - ((v - s.min) / (s.max - s.min)) * (bottom - top);
      const svg = node('svg', { width: m.width, height, role: 'img', 'aria-label': opts.title || series.map((x) => x.name).join(', ') });
      box.prepend(svg);
      yAxis(svg, s.ticks, yOf, left, right);
      node('line', { x1: left, x2: right, y1: bottom, y2: bottom, stroke: CHART_COLORS.axis, 'stroke-width': 1 }, svg);
      xLabels(svg, opts.labels, xOf, height - 6, right - left, opts.categories);

      if (opts.target !== null && opts.target !== undefined) {
        const ty = yOf(opts.target);
        node('line', { x1: left, x2: right, y1: ty, y2: ty, stroke: CHART_COLORS.ink2, 'stroke-width': 1, opacity: 0.55 }, svg);
        text(svg, right + 6, ty + 4, `Target ${num.format(opts.target, opts.unit === 'TRY' ? '' : opts.unit)}`,
          { fill: CHART_COLORS.ink2, 'font-size': 10.5 });
      }

      if (band) { // the range behind the lines, e.g. 80 % of outcomes
        const pts = band.low.map((v, i) => [v, band.high[i], i]).filter(([a, b]) => a != null && b != null);
        if (pts.length > 1) {
          const d = pts.map(([, hiV, i], k) => `${k ? 'L' : 'M'}${xOf(i)},${yOf(hiV)}`).join('')
            + pts.slice().reverse().map(([loV, , i]) => `L${xOf(i)},${yOf(loV)}`).join('') + 'Z';
          node('path', { d, fill: band.color || CHART_COLORS.reference, opacity: 0.16 }, svg);
        }
      }
      if (opts.split != null) splitRule(svg, opts, xOf(opts.split - 0.5), top, bottom);

      series.forEach((ser) => {
        let d = ''; let dashed = ''; let pen = false; let penDash = false;
        ser.values.forEach((v, i) => {
          if (v === null || v === undefined) { pen = false; penDash = false; return; }
          const point = `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`;
          if (ser.dashFrom == null || i < ser.dashFrom) { d += `${pen ? 'L' : 'M'}${point}`; pen = true; }
          if (ser.dashFrom != null && i >= ser.dashFrom - 1) { dashed += `${penDash ? 'L' : 'M'}${point}`; penDash = true; }
        });
        if (dashed) node('path', { d: dashed, fill: 'none', stroke: ser.color, 'stroke-width': 2, 'stroke-dasharray': '5 4', 'stroke-linejoin': 'round' }, svg);
        if (series.length === 1 && opts.area !== false) {
          const pts = ser.values.map((v, i) => [v, i]).filter(([v]) => v !== null && v !== undefined);
          if (pts.length > 1) {
            const area = `M${xOf(pts[0][1])},${bottom}` + pts.map(([v, i]) => `L${xOf(i)},${yOf(v)}`).join('')
              + `L${xOf(pts[pts.length - 1][1])},${bottom}Z`;
            node('path', { d: area, fill: ser.color, opacity: 0.1 }, svg);
          }
        }
        node('path', { d, fill: 'none', stroke: ser.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }, svg);
        const lastIndex = ser.values.map((v) => v !== null && v !== undefined).lastIndexOf(true);
        if (lastIndex >= 0) {
          const v = ser.values[lastIndex];
          node('circle', { cx: xOf(lastIndex), cy: yOf(v), r: 4, fill: ser.color, stroke: CHART_COLORS.surface, 'stroke-width': 2 }, svg);
          if (series.length === 1 && !(opts.target !== null && opts.target !== undefined && Math.abs(yOf(v) - yOf(opts.target)) < 14)) {
            text(svg, xOf(lastIndex) + 8, yOf(v) + 4, num.format(v, opts.unit === 'TRY' ? 'TRY' : opts.unit),
              { fill: CHART_COLORS.ink2, 'font-weight': 600 });
          }
        }
      });

      // Crosshair: snaps to the nearest month; the readout lists every series.
      const cross = node('line', { y1: top, y2: bottom, stroke: CHART_COLORS.ink2, 'stroke-width': 1, opacity: 0, 'pointer-events': 'none' }, svg);
      const dots = series.map((ser) => node('circle', { r: 4, fill: ser.color, stroke: CHART_COLORS.surface, 'stroke-width': 2, opacity: 0, 'pointer-events': 'none' }, svg));
      const hit = node('rect', { x: left - 10, y: 0, width: right - left + 20, height, fill: 'transparent' }, svg);
      const at = (i) => {
        cross.setAttribute('x1', xOf(i)); cross.setAttribute('x2', xOf(i)); cross.setAttribute('opacity', 0.35);
        series.forEach((ser, k) => {
          const v = ser.values[i];
          dots[k].setAttribute('opacity', v === null || v === undefined ? 0 : 1);
          if (v !== null && v !== undefined) { dots[k].setAttribute('cx', xOf(i)); dots[k].setAttribute('cy', yOf(v)); }
        });
        const yTop = Math.min(...series.map((ser) => (ser.values[i] == null ? bottom : yOf(ser.values[i]))));
        const rows = series.filter((ser) => !(opts.split != null && ser.values[i] == null)).map((ser) => ({
          color: ser.color, name: ser.name, value: ser.values[i] == null ? 'No data' : num.format(ser.values[i], opts.unit, opts.digits),
        }));
        if (band && band.low[i] != null) {
          rows.push({ color: band.color || CHART_COLORS.reference, name: band.name,
            value: `${num.format(band.low[i], opts.unit, opts.digits)} – ${num.format(band.high[i], opts.unit, opts.digits)}` });
        }
        showTip(box, m.tip, tipTitle(opts, i) + (opts.split != null && i >= opts.split ? ' · forecast' : ''), rows, xOf(i), yTop);
        box._index = i;
      };
      const hide = () => { cross.setAttribute('opacity', 0); dots.forEach((d) => d.setAttribute('opacity', 0)); m.tip.hidden = true; };
      hit.addEventListener('pointermove', (e) => {
        const r = svg.getBoundingClientRect();
        const i = Math.round(((e.clientX - r.left - left) / Math.max(1, right - left)) * (n - 1));
        at(Math.max(0, Math.min(n - 1, i)));
      });
      hit.addEventListener('pointerleave', hide);
      keyboard(box, n, at, hide);
      legend(box, band ? [...series, { name: band.name, color: band.color || CHART_COLORS.reference, band: true }] : series, 'line');
    };
    render();
  }

  /** A hairline between history and forecast, labelled on both sides. */
  function splitRule(svg, opts, x, top, bottom) {
    node('line', { x1: x, x2: x, y1: top - 4, y2: bottom, stroke: CHART_COLORS.ink2, 'stroke-width': 1, opacity: 0.4 }, svg);
    text(svg, x - 6, top + 2, opts.splitLabels?.[0] ?? 'Actual', { 'text-anchor': 'end', 'font-size': 10.5 });
    text(svg, x + 6, top + 2, opts.splitLabels?.[1] ?? 'Forecast', { 'font-size': 10.5, fill: CHART_COLORS.ink2 });
  }

  /** Columns per month, grouped when there are two series. Options like `line`. */
  function columns(box, opts) {
    const render = () => {
      const m = mount(box, render);
      if (!m) return;
      const series = opts.series.map((s, i) => ({ color: CHART_COLORS.series[i], ...s }));
      const values = series.flatMap((s) => s.values).filter((v) => v !== null && v !== undefined);
      const height = opts.height || 210;
      if (!values.length) { empty(box, opts.empty); return; }
      const s = scale(0, Math.max(...values, opts.target ?? 0));
      const top = 14; const bottom = height - 26;
      const left = leftMargin(s.ticks); const right = m.width - (opts.target != null ? 54 : 12);
      const n = opts.labels.length;
      const band = (right - left) / n;
      const k = series.length;
      const barW = Math.min(24, (band * 0.72 - 2 * (k - 1)) / k);
      const xOf = (i) => left + band * i + band / 2;
      const yOf = (v) => bottom - (v / s.max) * (bottom - top);
      const svg = node('svg', { width: m.width, height, role: 'img', 'aria-label': opts.title || series.map((x) => x.name).join(', ') });
      box.prepend(svg);
      yAxis(svg, s.ticks, yOf, left, right);
      xLabels(svg, opts.labels, xOf, height - 6, right - left, opts.categories);
      const groups = [];
      for (let i = 0; i < n; i++) {
        const g = node('g', {}, svg);
        groups.push(g);
        series.forEach((ser, j) => {
          const v = ser.values[i];
          if (v === null || v === undefined || v <= 0) return;
          const x = xOf(i) - (k * barW + 2 * (k - 1)) / 2 + j * (barW + 2);
          const y = yOf(v); const r = Math.min(4, barW / 2, bottom - y);
          const future = opts.split != null && i >= opts.split;
          node('path', { d: `M${x},${bottom}V${y + r}Q${x},${y} ${x + r},${y}H${x + barW - r}Q${x + barW},${y} ${x + barW},${y + r}V${bottom}Z`, fill: ser.color, 'fill-opacity': future ? 0.5 : 1 }, g);
        });
      }
      node('line', { x1: left, x2: right, y1: bottom, y2: bottom, stroke: CHART_COLORS.axis, 'stroke-width': 1 }, svg);
      if (opts.split != null) splitRule(svg, opts, left + band * opts.split, top, bottom);
      if (opts.target !== null && opts.target !== undefined) {
        const ty = yOf(opts.target);
        node('line', { x1: left, x2: right, y1: ty, y2: ty, stroke: CHART_COLORS.ink2, 'stroke-width': 1, opacity: 0.55 }, svg);
        text(svg, right + 6, ty + 4, `Target ${num.format(opts.target, opts.unit)}`, { fill: CHART_COLORS.ink2, 'font-size': 10.5 });
      }
      if (k === 1) { // value on the cap of the latest column
        const vals = series[0].values;
        const i = vals.map((v) => v !== null && v !== undefined && v > 0).lastIndexOf(true);
        if (i >= 0) text(svg, xOf(i), yOf(vals[i]) - 6, num.format(vals[i], opts.unit, opts.digits), { 'text-anchor': 'middle', fill: CHART_COLORS.ink2, 'font-weight': 600 });
      }
      const at = (i) => {
        groups.forEach((g, j) => g.setAttribute('opacity', j === i ? 1 : 0.45));
        showTip(box, m.tip, tipTitle(opts, i) + (opts.split != null && i >= opts.split ? ' · forecast' : ''), series.map((ser) => ({
          color: ser.color, name: ser.name, value: ser.values[i] == null ? 'No data' : num.format(ser.values[i], opts.unit, opts.digits),
        })), xOf(i), top + 10);
      };
      const hide = () => { groups.forEach((g) => g.setAttribute('opacity', 1)); m.tip.hidden = true; };
      for (let i = 0; i < n; i++) {
        const hit = node('rect', { x: left + band * i, y: 0, width: band, height, fill: 'transparent' }, svg);
        hit.addEventListener('pointerenter', () => at(i));
        hit.addEventListener('pointerleave', hide);
      }
      keyboard(box, n, at, hide);
      legend(box, series, 'rect');
    };
    render();
  }

  /** Arrow keys move through the months when the chart has focus. */
  function keyboard(box, n, at, hide) {
    box.tabIndex = 0;
    box.onkeydown = (e) => {
      if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
      e.preventDefault();
      const i = box._index ?? n;
      box._index = Math.max(0, Math.min(n - 1, i + (e.key === 'ArrowRight' ? 1 : -1)));
      at(box._index);
    };
    box.onfocus = () => { box._index = n - 1; at(n - 1); };
    box.onblur = hide;
  }

  function empty(box, message) {
    box.querySelectorAll('svg, .chart-legend').forEach((x) => x.remove());
    const e = document.createElement('div');
    e.className = 'chart-empty';
    e.textContent = message || 'No data for this period';
    box.appendChild(e);
  }

  /** A sparkline: the trend in a quiet grey, the latest value as an accent dot. */
  function spark(box, values) {
    const render = () => {
      box._chart = { render, width: Math.round(box.clientWidth) };
      if (observer && !box._observed) { observer.observe(box); box._observed = true; }
      box.replaceChildren();
      const w = box._chart.width; const h = 34;
      const pts = (values || []).map((v, i) => [v, i]).filter(([v]) => v !== null && v !== undefined);
      if (w < 20 || pts.length < 2) return;
      const lo = Math.min(...pts.map(([v]) => v)); const hi = Math.max(...pts.map(([v]) => v));
      const xOf = (i) => 4 + (i * (w - 8)) / (values.length - 1);
      const yOf = (v) => (hi === lo ? h / 2 : h - 5 - ((v - lo) / (hi - lo)) * (h - 10));
      const svg = node('svg', { width: w, height: h, 'aria-hidden': 'true' }, box);
      node('path', { d: pts.map(([v, i], k) => `${k ? 'L' : 'M'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(''), fill: 'none', stroke: CHART_COLORS.spark, 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, svg);
      const [lv, li] = pts[pts.length - 1];
      node('circle', { cx: xOf(li), cy: yOf(lv), r: 4, fill: CHART_COLORS.series[0], stroke: CHART_COLORS.surface, 'stroke-width': 2 }, svg);
    };
    render();
  }

  return { line, columns, spark, colors: CHART_COLORS };
})();

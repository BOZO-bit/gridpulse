// GridPulse dashboard: plain JavaScript, no outside libraries. All data comes from the local /api.
const $ = (s) => document.querySelector(s);
// Inter's tabular figures widen the plain hyphen: dates get a non-breaking hyphen, negative numbers a true minus sign
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c])).replace(/(\d)-(?=\d)/g, '$1\u2011').replace(/(^|[^\w\u2011])-(?=\d)/g, '$1\u2212');
const DAY = 864e5;
const fmt = (v, d = 1) => (v == null || Number.isNaN(v) ? '—' : (+v).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d}).replace(/^-/, '−'));
const int = (v) => (+v).toLocaleString('en-US');
const stamp = (t) => { const d = new Date(t); return isoLocal(d) + ' ' + d.toTimeString().slice(0, 8); };
const isoLocal = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const daysAgo = (n) => isoLocal(new Date(Date.now() - n * DAY));
const sentence = (s) => s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, ' ');

async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...opts});
  if (r.status === 401) { location.href = '/login'; throw new Error('signed out'); }
  const body = await r.json();
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
}

const tip = $('#tip');
function showTip(html, x, y) { tip.innerHTML = html; tip.hidden = false; tip.style.left = Math.min(x + 14, innerWidth - tip.offsetWidth - 8) + 'px'; tip.style.top = y - 34 + 'px'; }
function hideTip() { tip.hidden = true; }

/* ---------- navigation ---------- */
const views = ['run', 'weather', 'quality', 'lineage'];
const loaded = {};
const loaders = {run: loadRun, weather: loadWeather, quality: loadQuality, lineage: loadLineage};
function show() {
  const v = views.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'run';
  views.forEach((n) => { $('#view-' + n).hidden = n !== v; });
  document.querySelectorAll('.rail__item[data-view]').forEach((a) => {
    if (a.dataset.view === v) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  document.title = $('#view-' + v + ' h1').textContent + ' · GridPulse';
  if (!loaded[v]) { loaded[v] = true; loaders[v]().catch((e) => fail(v, e)); }
}
function fail(view, e) {
  const sub = $('#view-' + view + ' .sub');
  if (sub) sub.innerHTML = `<span class="pill pill--bad">Couldn’t load</span> ${esc(e.message)}. <button class="btn" type="button" onclick="loaded['${view}']=false;show()">Retry</button>`;
}
addEventListener('hashchange', show);
$('#logout').addEventListener('click', async () => { await api('/api/logout', {method: 'POST'}); location.href = '/login'; });

/* ---------- status strip ---------- */
async function loadStatus() {
  const o = await api('/api/overview');
  const last = o.last_run;
  const cells = [
    ['Sites', int(o.stations)],
    ['Days checked', int(o.days_checked)],
    ['Days passed', int(o.days_passed), o.days_passed < o.days_checked],
    ['Days quarantined', int(o.days_quarantined), o.days_quarantined > 0],
    ['Clean hourly rows', int(o.clean_rows)],
    ['Governance check', 'Checking…', false, 'gov'],
    [last ? 'Last run, ' + last.details.status : 'Last run', last ? last.target.replace('weather/date=', '') : 'None yet', last && last.details.status !== 'succeeded'],
  ];
  $('#status').innerHTML = cells.map(([l, v, bad, id]) =>
    `<div class="stat"><div class="stat__label">${l}</div><div class="stat__value${bad ? ' is-bad' : ''}${id ? ' is-text' : ''}"${id ? ` id="${id}"` : ''}>${esc(v)}</div></div>`).join('');
  const p = (await api('/api/conformance')).problems;
  const gov = $('#gov');
  gov.textContent = p.length ? `${p.length} problem${p.length > 1 ? 's' : ''}` : 'Clean';
  gov.classList.toggle('is-bad', p.length > 0);
  gov.title = p.slice(0, 5).join('\n');
}

/* ---------- shared data ---------- */
let qualityData = null;
async function getQuality(fresh) { if (!qualityData || fresh) qualityData = await api('/api/quality'); return qualityData; }

/* ---------- 1 · run analysis ---------- */
const MAX_DAYS = 1096;
const form = $('#runform');
function setRange(start, end) { form.start.value = start; form.end.value = end; describeSpan(); }
function describeSpan() {
  const a = Date.parse(form.start.value), b = Date.parse(form.end.value);
  const n = Math.round((b - a) / DAY) + 1;
  $('#span').textContent = !a || !b ? '' : n < 1 ? 'The To date is before the From date.'
    : n > MAX_DAYS ? `${int(n)} days is too long: up to ${MAX_DAYS} days (3 years) per run.`
    : `${int(n)} day${n === 1 ? '' : 's'} × 4 sites = ${int(n * 96)} hourly readings`;
  document.querySelectorAll('[data-span]').forEach((t) => t.setAttribute('aria-pressed', String(form.end.value === daysAgo(1) && form.start.value === daysAgo(+t.dataset.span))));
}
form.start.max = form.end.max = daysAgo(1);
setRange(daysAgo(7), daysAgo(1));
form.start.addEventListener('change', describeSpan);
form.end.addEventListener('change', describeSpan);
document.querySelectorAll('[data-span]').forEach((b) => b.addEventListener('click', () => setRange(daysAgo(+b.dataset.span), daysAgo(1))));

async function loadRun() {
  const [s, q] = await Promise.all([api('/api/stations'), getQuality()]);
  $('#stations').innerHTML = '<thead><tr><th>Site</th><th>Name</th><th class="num">Latitude</th><th class="num">Longitude</th></tr></thead><tbody>' +
    s.current.map((r) => `<tr><td class="id">${esc(r.station_id)}</td><td>${esc(r.name)}</td><td class="num">${esc((+r.lat).toFixed(2))}</td><td class="num">${esc((+r.lon).toFixed(2))}</td></tr>`).join('') + '</tbody>';
  const days = q.reports.map((r) => r.day).sort();
  const first = days[0], last = days[days.length - 1];
  const span = first ? Math.round((Date.parse(last) - Date.parse(first)) / DAY) + 1 : 0;
  const kv = [
    ['Site list', `version ${s.versions.length}`],
    ['First stored day', first || '—'],
    ['Last stored day', last || '—'],
    ['Days stored', int(days.length)],
    ['Missing days in between', first ? int(span - days.length) : '—'],
    ['Quarantined days', int(q.quarantined.length)],
  ];
  $('#coverage').innerHTML = kv.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('');
}

form.addEventListener('submit', async (e) => {
  e.preventDefault();
  $('#runout').innerHTML = '';
  try {
    await api('/api/run', {method: 'POST', body: JSON.stringify({start: form.start.value, end: form.end.value})});
    poll();
  } catch (err) {
    $('#runout').innerHTML = `<li><span class="pill pill--bad">Not started</span> ${esc(err.message)}</li>`;
  }
});

async function poll() {
  const btn = $('#runbtn'), bar = $('#bar'), out = $('#runout');
  btn.disabled = true; btn.textContent = 'Running…'; bar.hidden = false;
  let s;
  for (;;) {
    s = await api('/api/run');
    bar.firstElementChild.style.width = (s.total ? 100 * s.done / s.total : 0) + '%';
    out.innerHTML = `<li><span class="num">${esc(s.start)} → ${esc(s.end)}</span><span class="note num">day ${int(s.done)} of ${int(s.total)}</span></li>`;
    if (!s.running) break;
    await new Promise((r) => setTimeout(r, 1000));
  }
  btn.disabled = false; btn.textContent = 'Run analysis';
  const c = s.counts;
  out.innerHTML = `<li><span class="num">${esc(s.start)} → ${esc(s.end)}</span><span class="note">finished, by ${esc(s.user)}</span></li>` +
    `<li><span class="pill pill--ok num">${int(c.succeeded)} passed</span><span class="pill ${c.quarantined ? 'pill--bad' : 'pill--neutral'} num">${int(c.quarantined)} quarantined</span><span class="pill ${c.failed ? 'pill--bad' : 'pill--neutral'} num">${int(c.failed)} failed</span></li>` +
    s.problems.map((x) => `<li><span class="pill pill--bad">${esc(x.status)}</span><span class="num">${esc(x.day)}</span><span class="note">${x.failed.length ? 'failed ' + esc(x.failed.map(sentence).join(', ')) : esc(x.error || '')}</span></li>`).join('');
  Object.keys(loaded).forEach((k) => { loaded[k] = false; });
  qualityData = null;
  loadStatus();
  if (c.succeeded) {  // analysis done: open the dashboard on exactly these dates
    showRange = [s.start, s.end];
    if (location.hash === '#weather') show(); else location.hash = '#weather';
  } else { loaded.run = true; loadRun(); }
}

/* ---------- 2 · weather ---------- */
const METRICS = [
  {key: 'temp_max_c', label: 'Max temperature', unit: '°C', pick: 'max', word: 'Hottest day'},
  {key: 'temp_min_c', label: 'Min temperature', unit: '°C', pick: 'min', word: 'Coldest night'},
  {key: 'wind_mean_ms', label: 'Mean wind', unit: 'm/s', pick: 'max', word: 'Windiest day', zero: true},
  {key: 'wind_min_ms', label: 'Min wind', unit: 'm/s', pick: 'min', word: 'Stillest air (lowest hourly wind)', zero: true},
  {key: 'ghi_max_wm2', label: 'Peak sunlight', unit: 'W/m²', pick: 'max', word: 'Strongest sun', zero: true, dec: 0},
];
let summary = [], names = {}, showRange = null;
const state = {metric: METRICS[0], site: null};

async function loadWeather() {
  const [rows, st] = await Promise.all([api('/api/summary'), api('/api/stations')]);
  summary = rows;
  st.current.forEach((s) => { names[s.station_id] = s.name.replace(/\s*\(.*\)\s*$/, ''); });
  const sites = [...new Set(summary.map((r) => r.station_id))].sort();
  if (!sites.includes(state.site)) state.site = sites.includes('MA-WOR') ? 'MA-WOR' : sites[0];
  const first = summary.length ? summary[0].day : '', last = summary.length ? summary[summary.length - 1].day : '';
  ['#from', '#to'].forEach((s) => { $(s).min = first; $(s).max = last; });
  $('#from').value = showRange ? showRange[0] : first;
  $('#to').value = showRange ? showRange[1] : last;
  showRange = null;
  $('#from').onchange = $('#to').onchange = drawWeather;
  $('#metrics').innerHTML = METRICS.map((m, i) => `<button class="tab" role="tab" type="button" data-i="${i}" aria-selected="${m === state.metric}">${m.label}</button>`).join('');
  $('#metrics').onclick = (e) => { const b = e.target.closest('[data-i]'); if (b) { state.metric = METRICS[+b.dataset.i]; drawWeather(); } };
  $('#sites').onclick = (e) => { const b = e.target.closest('[data-site]'); if (b) { state.site = b.dataset.site; drawWeather(); } };
  drawWeather();
}

function drawWeather() {
  const m = state.metric, dec = m.dec ?? 1;
  const from = $('#from').value, to = $('#to').value;
  const rows = summary.filter((r) => r.day >= from && r.day <= to);
  const sites = [...new Set(summary.map((r) => r.station_id))].sort();
  document.querySelectorAll('#metrics .tab').forEach((b) => b.setAttribute('aria-selected', String(METRICS[+b.dataset.i] === m)));

  // site tabs: each site's average of the measure over the range
  $('#sites').innerHTML = sites.map((s) => {
    const v = rows.filter((r) => r.station_id === s).map((r) => r[m.key]);
    const avg = v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
    return `<button class="site" role="tab" type="button" data-site="${esc(s)}" aria-selected="${s === state.site}"><b>${esc(names[s] || s)}</b>` +
      `<span class="figure">${fmt(avg, dec)} <small>${m.unit} avg</small></span></button>`;
  }).join('');

  if (!rows.length) {
    $('#finding').textContent = 'No analysed days in this range yet. Run an analysis to fetch some.';
    $('#chart').innerHTML = '<p class="empty">No days stored between these dates.</p>';
    $('#summary').innerHTML = '';
    return;
  }
  const best = rows.reduce((a, r) => (m.pick === 'max' ? r[m.key] > a[m.key] : r[m.key] < a[m.key]) ? r : a);
  $('#finding').innerHTML = `${m.word}, all 4 sites, ${esc(from)} to ${esc(to)}: <b class="num">${fmt(best[m.key], dec)} ${m.unit}</b> at ${esc(names[best.station_id])} on <span class="num">${esc(best.day)}</span>.`;
  $('#chart').innerHTML = lineChart(rows, sites, m, dec);
  bindChart(rows, m, dec);

  const mine = rows.filter((r) => r.station_id === state.site);
  $('#table-title').textContent = `Daily summary, ${names[state.site]} (${int(mine.length)} days)`;
  const cols = [['day', 'Day', 0], ['hours', 'Hours', 0], ['temp_min_c', 'Min °C', 1], ['temp_max_c', 'Max °C', 1], ['wind_mean_ms', 'Mean wind m/s', 2], ['wind_min_ms', 'Min wind m/s', 2], ['ghi_max_wm2', 'Peak sun W/m²', 0]];
  $('#summary').innerHTML = `<thead><tr>${cols.map(([k, h], i) => `<th class="${i ? 'num' : ''}">${h}</th>`).join('')}</tr></thead><tbody>` +
    mine.map((r) => `<tr>${cols.map(([k, , d], i) => i ? `<td class="num${k === m.key ? ' id' : ''}">${k === 'hours' ? r[k] : fmt(r[k], d)}</td>` : `<td class="num id">${esc(r[k])}</td>`).join('')}</tr>`).join('') + '</tbody>';
}

function niceTicks(lo, hi, n) {
  const raw = (hi - lo) / n || 1, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag;
  const a = Math.floor(lo / step) * step;
  let b = Math.ceil(hi / step) * step;
  if (b <= hi) b += step;  // top tick above the maximum, so the line never touches the plot's edge
  const t = [];
  for (let v = a; v <= b + step / 2; v += step) t.push(+v.toFixed(6));
  return t;
}

let geom = null;
function lineChart(rows, sites, m, dec) {
  const W = 1000, H = 300, L = 46, R = 12, T = 30, B = 28;
  const days = [...new Set(rows.map((r) => r.day))].sort();
  const vals = rows.map((r) => r[m.key]);
  const ticks = niceTicks(m.zero ? Math.min(0, ...vals) : Math.min(...vals), Math.max(...vals), 4);
  const lo = ticks[0], hi = ticks[ticks.length - 1];
  // time scale: one unit per day, but a stretch with no stored days is capped, so it can't swallow the chart
  const cap = Math.max(2, Math.round(days.length * 0.06)), pos = new Map(), gaps = [];
  let u = 0;
  days.forEach((d, i) => {
    if (i) { const miss = Math.round((Date.parse(d) - Date.parse(days[i - 1])) / DAY) - 1;
      if (miss > 0) { const w = Math.min(miss, cap); gaps.push({a: u, b: u + w + 1, miss, from: days[i - 1], to: d}); u += w; }
      u += 1; }
    pos.set(d, u);
  });
  const x = (d) => L + (u ? pos.get(d) / u * (W - L - R) : (W - L - R) / 2);
  const ux = (v) => L + v / u * (W - L - R);
  const y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  geom = {x, y, days, L, R, W, H, T, B};
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(m.label)} per day, ${esc(names[state.site])} highlighted against the other sites">`;
  s += gaps.filter((g) => g.miss >= 3).map((g) => { const x1 = ux(g.a) + 6, x2 = ux(g.b) - 6, mid = (x1 + x2) / 2;
    return `<rect class="gap" x="${x1}" y="${T}" width="${Math.max(0, x2 - x1)}" height="${H - T - B}"/>` +
      (x2 - x1 > 54 ? `<text class="gap-label" x="${mid}" y="${T + (H - T - B) / 2 - 2}" text-anchor="middle">no data</text><text class="gap-label" x="${mid}" y="${T + (H - T - B) / 2 + 12}" text-anchor="middle">${int(g.miss)} days</text>` : '') +
      `<title>No stored data, ${esc(g.miss)} days between ${esc(g.from)} and ${esc(g.to)}</title>`; }).join('');
  s += ticks.map((t, i) => `<line class="${i ? 'gridline' : 'baseline'}" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${fmt(t, Number.isInteger(t) ? 0 : 1)}</text>`).join('');
  s += xLabels(days, x, H - B + 18, L, W - R);
  const path = (site) => {
    const pts = rows.filter((r) => r.station_id === site);
    return pts.map((p, i) => (i && Date.parse(p.day) - Date.parse(pts[i - 1].day) <= DAY ? 'L' : 'M') + x(p.day).toFixed(1) + ' ' + y(p[m.key]).toFixed(1)).join(' ');
  };
  // a day with no stored neighbour on either side has no line through it: draw it as a dot
  const lone = (site, cls) => { const pts = rows.filter((r) => r.station_id === site);
    return pts.filter((p, i) => !(i && Date.parse(p.day) - Date.parse(pts[i - 1].day) <= DAY) && !(i < pts.length - 1 && Date.parse(pts[i + 1].day) - Date.parse(p.day) <= DAY))
      .map((p) => `<circle class="${cls}" cx="${x(p.day).toFixed(1)}" cy="${y(p[m.key]).toFixed(1)}" r="${cls === 'main-dot' ? 3.5 : 2.5}"/>`).join(''); };
  s += sites.filter((st) => st !== state.site).map((st) => `<path class="ctx" d="${path(st)}"/>` + lone(st, 'ctx-dot')).join('');
  s += `<path class="main" d="${path(state.site)}"/>` + lone(state.site, 'main-dot');
  // annotate the selected site's extreme for the range
  const mine = rows.filter((r) => r.station_id === state.site);
  if (mine.length > 1) {
    const e = mine.reduce((a, r) => (m.pick === 'max' ? r[m.key] > a[m.key] : r[m.key] < a[m.key]) ? r : a);
    const ex = x(e.day), label = `${m.pick === 'max' ? 'Highest' : 'Lowest'} ${fmt(e[m.key], dec)} ${m.unit} · ${e.day}`;
    const anchor = ex > W - 220 ? 'end' : ex < L + 220 ? 'start' : 'middle';
    s += `<line class="marker" x1="${ex}" x2="${ex}" y1="${T - 8}" y2="${y(e[m.key])}"/><text class="label" x="${ex}" y="${T - 14}" text-anchor="${anchor}">${esc(label)}</text>`;
  }
  s += `<line class="hover-line" id="hl" y1="${T}" y2="${H - B}" visibility="hidden"/><circle class="hover-dot" id="hd" r="4" visibility="hidden"/>`;
  s += `<rect class="hit" id="hit" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}"/>`;
  return s + '</svg>';
}

function xLabels(days, x, ty, left, right) {
  const spanDays = (Date.parse(days[days.length - 1]) - Date.parse(days[0])) / DAY;
  let marks = [];
  if (spanDays > 75) {  // first stored day of each month, every n-th month
    const firsts = days.filter((d, i) => !i || d.slice(0, 7) !== days[i - 1].slice(0, 7));
    const step = Math.max(1, Math.ceil(firsts.length / 8));
    marks = firsts.filter((_, i) => !(i % step)).map((d, i) => { const dt = new Date(d + 'T00:00');
      return [d, dt.toLocaleString('en-US', {month: 'short'}) + (dt.getMonth() === 0 || !i ? ' ' + dt.getFullYear() : '')]; });
  } else {  // the first day after each break, plus evenly spaced days
    const step = Math.max(1, Math.ceil(days.length / 8));
    const starts = new Set(days.filter((d, i) => !i || Date.parse(d) - Date.parse(days[i - 1]) > DAY));
    marks = days.filter((d, i) => starts.has(d) || !(i % step)).map((d) => [d, d.slice(5)]);
  }
  let lastPx = -Infinity;  // drop a label that would touch the previous one
  return marks.map(([d, l]) => { const px = x(d); if (px - lastPx < 56) return ''; lastPx = px;
    return `<text x="${px}" y="${ty}" text-anchor="${px < left + 30 ? 'start' : px > right - 30 ? 'end' : 'middle'}">${esc(l)}</text>`; }).join('');
}

function bindChart(rows, m, dec) {
  const svg = $('#chart svg'), hit = $('#hit'), hl = $('#hl'), hd = $('#hd');
  if (!svg) return;
  const mine = new Map(rows.filter((r) => r.station_id === state.site).map((r) => [r.day, r]));
  hit.addEventListener('mousemove', (e) => {
    const box = svg.getBoundingClientRect(), sx = (e.clientX - box.left) / box.width * geom.W;
    let best = null, bd = Infinity;
    for (const d of geom.days) { const dx = Math.abs(geom.x(d) - sx); if (dx < bd) { bd = dx; best = d; } }
    const r = mine.get(best);
    if (!r) { hideTip(); return; }
    const px = geom.x(best), py = geom.y(r[m.key]);
    hl.setAttribute('x1', px); hl.setAttribute('x2', px); hl.setAttribute('visibility', 'visible');
    hd.setAttribute('cx', px); hd.setAttribute('cy', py); hd.setAttribute('visibility', 'visible');
    showTip(`${esc(names[state.site])} · <span class="num">${best} · ${fmt(r[m.key], dec)}</span> ${m.unit}`, e.clientX, e.clientY);
  });
  hit.addEventListener('mouseleave', () => { hideTip(); hl.setAttribute('visibility', 'hidden'); hd.setAttribute('visibility', 'hidden'); });
}

/* ---------- 3 · data quality ---------- */
async function loadQuality() {
  const q = await getQuality(true);
  const reports = [...q.reports].sort((a, b) => a.day.localeCompare(b.day));
  const n = reports.length, passed = reports.filter((r) => r.passed).length;
  const kind = (r) => !r.passed ? 'bad' : r.results.some((c) => !c.passed) ? 'warn' : 'ok';
  const warnDays = reports.filter((r) => kind(r) === 'warn').length;
  $('#q-sub').innerHTML = !n ? 'No day has been checked yet.' :
    `<b class="num">${int(passed)}</b> of <span class="num">${int(n)}</span> days passed all error checks, <span class="num">${esc(reports[0].day)}</span> to <span class="num">${esc(reports[n - 1].day)}</span>` +
    (q.quarantined.length ? `. <b class="num">${int(q.quarantined.length)}</b> quarantined.` : '. Nothing was quarantined.');

  // the gate strip: weeks across, Monday to Sunday down
  const legend = [['Passed', 'var(--pass)',n - warnDays - q.quarantined.length]];
  if (warnDays) legend.push(['Passed with a warning', 'var(--warning)', warnDays]);
  if (q.quarantined.length) legend.push(['Quarantined', 'var(--negative)', q.quarantined.length]);
  $('#gate-legend').innerHTML = legend.map(([l, c, k]) => `<span><i style="background:${c}"></i>${l} <span class="num">${int(k)}</span></span>`).join('');
  $('#gate').innerHTML = n ? gateStrip(reports, kind) : '<p class="empty">No days checked yet.</p>';
  const byDay = new Map(reports.map((r) => [r.day, r]));
  $('#gate').onmousemove = (e) => {
    const c = e.target.closest('.day'); if (!c) { hideTip(); return; }
    const r = byDay.get(c.dataset.day), bad = r.results.filter((x) => !x.passed).map((x) => sentence(x.check));
    showTip(`<span class="num">${esc(r.day)}</span> · ${r.passed ? 'passed' : 'quarantined'}${bad.length ? ' · failed ' + esc(bad.join(', ')) : ''}`, e.clientX, e.clientY);
  };
  $('#gate').onmouseleave = hideTip;

  const checks = n ? reports[0].results.map((c) => c.check) : [];
  $('#checks').innerHTML = '<thead><tr><th>Check</th><th>Dimension</th><th>Severity</th><th class="num">Days failing</th><th class="num">Last failed</th></tr></thead><tbody>' +
    checks.map((name) => {
      const fails = reports.filter((r) => r.results.some((c) => c.check === name && !c.passed));
      const c0 = reports[0].results.find((c) => c.check === name);
      return `<tr><td class="id" title="${esc(c0.detail)}">${esc(sentence(name))}</td><td>${esc(c0.dimension)}</td><td>${esc(c0.severity)}</td>` +
        `<td class="num ${fails.length ? 'id' : ''}">${int(fails.length)}</td><td class="num">${fails.length ? esc(fails[fails.length - 1].day) : '—'}</td></tr>`;
    }).join('') + '</tbody>';

  $('#quarantine').innerHTML = q.quarantined.length
    ? '<ul class="lines">' + q.quarantined.map((d) => { const r = byDay.get(d); const bad = r ? r.results.filter((c) => !c.passed).map((c) => sentence(c.check)) : [];
        return `<li><span class="pill pill--bad num">${esc(d)}</span><span class="note">${esc(bad.join(', '))}</span></li>`; }).join('') + '</ul>' +
      '<p class="note">Quarantined days sit in quarantine/ and never reached the serving layer.</p>'
    : '<p class="note">No day has been quarantined. Every checked day reached the serving layer.</p>';
}

function gateStrip(reports, kind) {
  const first = new Date(reports[0].day + 'T00:00'), last = new Date(reports[reports.length - 1].day + 'T00:00');
  const start = new Date(first); start.setDate(start.getDate() - ((start.getDay() + 6) % 7));  // back to Monday
  const weeks = Math.ceil(((last - start) / DAY + 1) / 7);
  const avail = Math.max(320, ($('#gate').clientWidth || 900) - 34);
  const pitch = Math.max(9, Math.min(22, Math.floor(avail / weeks))), cell = pitch - 3;
  const W = 34 + weeks * pitch, H = 18 + 7 * pitch;
  const byDay = new Map(reports.map((r) => [r.day, r]));
  let s = `<svg width="${W}" height="${H}" role="img" aria-label="Quality gate result for each day from ${reports[0].day} to ${reports[reports.length - 1].day}">`;
  ['Mon', 'Wed', 'Fri'].forEach((l, i) => { s += `<text x="0" y="${18 + (i * 2) * pitch + cell - 1}">${l}</text>`; });
  let lastLabelX = -99;
  for (let w = 0; w < weeks; w++) {
    for (let d = 0; d < 7; d++) {
      const day = new Date(start.getTime() + (w * 7 + d) * DAY), iso = isoLocal(day), r = byDay.get(iso);
      if (d === 0 || day.getDate() === 1) {
        if (day.getDate() <= 7 && d === 0 || (w === 0 && d === 0)) {
          const lx = 34 + w * pitch;
          if (lx - lastLabelX > 34) { s += `<text x="${lx}" y="11">${day.toLocaleString('en-US', {month: 'short'})}</text>`; lastLabelX = lx; }
        }
      }
      if (r) s += `<rect class="day ${kind(r)}" data-day="${iso}" x="${34 + w * pitch}" y="${18 + d * pitch}" width="${cell}" height="${cell}" rx="2"/>`;
    }
  }
  return s + '</svg>';
}

/* ---------- 4 · lineage & audit ---------- */
let lineage = [];
const JOB = (j) => j.replace('gridpulse.', '').replace(/_/g, ' ');
async function loadLineage() {
  const ev = await api('/api/events');
  lineage = ev.lineage;
  $('#l-sub').innerHTML = `<span class="num">${int(ev.audit.length)}</span> audit events${ev.audit.length >= 500 ? ' (latest 500)' : ''} and the latest <span class="num">${int(lineage.length)}</span> lineage events, newest first.`;
  const statusPill = (s) => `<span class="pill ${s === 'succeeded' ? 'pill--ok' : 'pill--bad'}">${esc(s)}</span>`;
  $('#audit').innerHTML = ev.audit.map((e) => {
    const d = e.details || {};
    let what = '';
    if (e.event_type === 'pipeline_run') what = statusPill(d.status) + (d.failed_checks?.length ? `<span class="note">failed ${esc(d.failed_checks.map(sentence).join(', '))}</span>` : '');
    else if (e.event_type === 'reference_data_change') what = `<span class="note">added ${esc((d.added || []).join(', ') || 'none')} · removed ${esc((d.removed || []).join(', ') || 'none')} · changed ${esc((d.changed || []).join(', ') || 'none')}</span>`;
    else if (e.event_type === 'data_mutation') what = `<span class="note">sha256 <code>${esc(d.before_sha256?.slice(0, 10))}</code> → <code>${esc(d.after_sha256?.slice(0, 10))}</code></span>`;
    return `<li><div class="what"><b>${esc(sentence(e.event_type))}</b><code>${esc(e.target).replace(/\//g, '/<wbr>')}</code></div><div class="what">${what}</div><div class="meta"><span class="num">${stamp(e.event_time)}</span> · by ${esc(e.actor)}</div></li>`;
  }).join('') || '<li class="note">No audit events yet.</li>';
  const jobs = [...new Set(lineage.map((e) => e.job))].sort();
  $('#jobs').innerHTML = ['', ...jobs].map((j) => `<button class="tab" type="button" data-job="${esc(j)}" aria-pressed="${j === ''}">${j ? esc(JOB(j)) : 'All steps'}</button>`).join('');
  $('#jobs').onclick = (e) => { const b = e.target.closest('[data-job]'); if (!b) return;
    document.querySelectorAll('#jobs .tab').forEach((t) => t.setAttribute('aria-pressed', String(t === b))); drawLineage(b.dataset.job); };
  drawLineage('');
}

function drawLineage(job) {
  const rows = lineage.filter((e) => !job || e.job === job);
  const cls = {COMPLETE: 'pill--ok', FAIL: 'pill--bad', START: 'pill--neutral'};
  const short = (n) => n.replace(/^.*\/(?=[^/]+$)/, (p) => p.length > 30 ? '…/' : p);
  const path = (n) => esc(short(n)).replace(/\//g, '/<wbr>');
  $('#lineage').innerHTML = '<thead><tr><th>Time</th><th>Event</th><th>Step</th><th>Read</th><th>Wrote</th></tr></thead><tbody>' +
    rows.map((e) => `<tr><td class="num">${stamp(e.time)}</td><td><span class="pill ${cls[e.type] || 'pill--warn'}">${esc(e.type.toLowerCase())}</span></td><td class="id">${esc(JOB(e.job))}</td>` +
      `<td>${e.inputs.map((i) => `<code title="${esc(i)}">${path(i)}</code>`).join(' ') || '—'}</td><td>${e.outputs.map((o) => `<code title="${esc(o)}">${path(o)}</code>`).join(' ') || '—'}</td></tr>`).join('') + '</tbody>';
}

/* ---------- start ---------- */
(async () => {
  const me = await api('/api/me');
  $('#who').textContent = me.user.charAt(0).toUpperCase();
  $('#who').title = 'Signed in as ' + me.user;
  show();
  loadStatus().catch(() => { $('#status').innerHTML = '<div class="stat"><div class="stat__label">Status</div><div class="stat__value is-text">Couldn’t load</div></div>'; });
  if ((await api('/api/run')).running) poll();  // a run started earlier is still going: show its progress
})();
addEventListener('resize', () => { if (!$('#view-quality').hidden && qualityData) { loaded.quality = false; show(); } });

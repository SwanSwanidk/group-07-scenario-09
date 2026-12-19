import {get, history} from './http.js';
import {escapeHtml as esc, timeMarkup} from './common.js';
const sensors = [['sm1','smoke'], ['sm2','smoke'], ['gl1','leak'], ['gl2','leak']];
const state = document.querySelector('#state');
/** Draw independent, labelled numeric series using SVG. */
function chart(rows, metric, start, end) {
  const data = rows.filter(r => r.metric === metric && r.numeric_value != null);
  if (!data.length) return '<p class="empty">No readings in this window.</p>';
  const values = data.map(r => Number(r.numeric_value));
  let min = Math.min(...values), max = Math.max(...values);
  if (metric === 'pm25') { min = Math.min(0, min); max = Math.max(100, max); }
  if (min === max) { min -= 1; max += 1; }
  const x = r => 45 + (new Date(r.observed_at) - start) / (end - start) * 515;
  const y = r => 180 - (Number(r.numeric_value) - min) / (max - min) * 150;
  const ids = [...new Set(data.map(r => r.device_id))];
  const colours = ['#e5494a','#1e1d2b','#287a9c','#a96713'];
  const series = ids.map((id,i) => { const points = data.filter(r => r.device_id === id); const colour = colours[i % colours.length]; return `<polyline fill="none" stroke="${colour}" stroke-width="2" points="${points.map(r => `${x(r)},${y(r)}`).join(' ')}"/>${points.map(r => `<circle cx="${x(r)}" cy="${y(r)}" r="3" fill="${colour}"><title>${esc(id)}: ${esc(r.numeric_value)} at ${esc(r.observed_at)}</title></circle>`).join('')}`; }).join('');
  const unit = metric === 'pm25' ? 'Simulator scale (0 to 100)' : [...new Set(data.map(r => r.unit).filter(Boolean))].join(', ') || 'Temperature';
  return `<p>${esc(unit)}</p><svg viewBox="0 0 580 210" role="img" aria-label="${esc(metric)} readings over time"><path d="M45 25 V180 H560" fill="none" stroke="#777"/><text x="2" y="30">${max.toFixed(1)}</text><text x="2" y="180">${min.toFixed(1)}</text>${series}<text x="45" y="202">${esc(start.toLocaleTimeString())}</text><text x="490" y="202">${esc(end.toLocaleTimeString())}</text></svg><p class="legend">${ids.map((id,i) => `<span><b style="color:${colours[i % colours.length]}">&#9679;</b> ${esc(id)}</span>`).join(' ')}</p>`;
}
/** Show false as data and mark absent or old readings unknown. */
function cards(latest, now) {
  return sensors.map(([id, metric]) => { const r = latest.find(v => v.device_id === id && v.metric === metric); const fresh = r && typeof r.boolean_value === 'boolean' && now - new Date(r.observed_at) <= 90000; const value = fresh ? String(r.boolean_value) : 'unknown'; return `<article><p class="eyebrow">${esc(metric)} / ${esc(id)}</p><strong class="status ${value}">${value}</strong><p>${r ? `Observed ${timeMarkup(r.observed_at)}` : 'No observation yet'}</p></article>`; }).join('');
}
/** Draw a separate step path for each Boolean sensor. */
function timelines(rows, start, end) {
  return sensors.map(([id,metric]) => { const points = rows.filter(r => r.device_id === id && r.metric === metric && typeof r.boolean_value === 'boolean'); if (!points.length) return `<p><strong>${id}</strong>: no readings in this window.</p>`; const x = r => 50 + (new Date(r.observed_at)-start)/(end-start)*500; const y = r => r.boolean_value ? 20 : 60; let path = `M${x(points[0])} ${y(points[0])}`; for (let i=1;i<points.length;i++) path += ` H${x(points[i])} V${y(points[i])}`; path += ' H550'; return `<div class="timeline"><strong>${id} / ${metric}</strong><svg viewBox="0 0 570 80" role="img" aria-label="${id} Boolean step timeline"><text x="0" y="24">true</text><text x="0" y="64">false</text><path d="M50 20 H550 M50 60 H550" stroke="#ddd"/><path d="${path}" fill="none" stroke="#e5494a" stroke-width="3"/>${points.map(r => `<circle cx="${x(r)}" cy="${y(r)}" r="3"><title>${esc(r.boolean_value)} at ${esc(r.observed_at)}</title></circle>`).join('')}</svg></div>`; }).join('');
}
async function refresh() {
  state.textContent = 'Loading telemetry...';
  const end = new Date(), start = new Date(end - Number(document.querySelector('#window').value)*60000);
  try { const [rows, latest] = await Promise.all([history(start.toISOString(),end.toISOString()),get('/telemetry/latest')]); document.querySelector('#temperature').innerHTML = chart(rows,'temperature',start,end); document.querySelector('#pm25').innerHTML = chart(rows,'pm25',start,end); document.querySelector('#cards').innerHTML = cards(latest.items,end); document.querySelector('#timelines').innerHTML = timelines(rows,start,end); state.textContent = rows.length ? `Showing ${rows.length} readings.` : 'No history in this window.'; }
  catch (error) { state.textContent = `Unable to load telemetry: ${error.message}`; }
}
document.querySelector('#controls').addEventListener('submit', event => { event.preventDefault(); refresh(); });
document.querySelector('#window').addEventListener('change', refresh);
refresh();


// ===== S09 Oil Registration (US-01, Aung) ====================================
// Phone view: find one source event ID in raw and processed SQL, and show the
// latest processed value, unit and rule status for each TANK-01 field.
const OIL_FIELDS = [['tank_level', 'Tank level'], ['oil_temperature', 'Oil temperature'], ['flow_rate', 'Flow rate'], ['pressure', 'Pressure']];
const OIL_STATUS = {inlet_closed: 'inlet_closed = true', cooling_on: 'cooling_on = true', pump_high: 'pump_high = true', safety_closed: 'safety_closed = true', normal: 'normal'};
const oilStatus = status => OIL_STATUS[status] || status;
const oilValue = row => row.numeric_value == null ? '' : `${row.numeric_value} ${row.unit ?? ''}`.trim();

function oilEventView(data) {
  const raw = data.raw, sql = data.processed;
  if (!raw && !sql) return `<p><strong>${esc(data.event_id)}</strong>: no raw row and no SQL row in this database.</p>`;
  const rows = [
    ['Source event ID', esc(data.event_id)],
    ['Raw row', raw ? `present — received ${timeMarkup(raw.received_at)} via ${esc(raw.source)}` : 'absent'],
    ['SQL row', sql ? `present — processed ${timeMarkup(sql.processed_at)}` : 'absent'],
  ];
  if (sql) rows.push(['Device', esc(sql.device_id)], ['Record', esc(sql.sensor_field || sql.record_kind)],
    ['Value', esc(oilValue(sql) || '—')], ['Status', `<strong class="${sql.alert ? 'oil-alert' : ''}">${esc(oilStatus(sql.status))}</strong>`],
    ['Observed (UTC)', timeMarkup(sql.observed_at)]);
  return `<div class="table-wrap"><table class="oil-kv"><caption>Event ${esc(data.event_id)} (run ${esc(data.run_id)})</caption><tbody>${rows.map(([k, v]) => `<tr><th scope="row">${k}</th><td>${v}</td></tr>`).join('')}</tbody></table></div>`;
}

async function oilLookup(eventId) {
  const result = document.querySelector('#oil-event-result');
  result.textContent = 'Looking up event…';
  try {
    result.innerHTML = oilEventView(await get(`/s09/events/${encodeURIComponent(eventId)}`));
  } catch (error) {
    result.innerHTML = `<p class="oil-error">Lookup failed: ${esc(error.message)}</p>`;
  }
}

async function oilRefreshLatest() {
  const error = document.querySelector('#oil-latest-error');
  try {
    const data = await get('/s09/latest');
    document.querySelector('#oil-run').textContent = data.run_id;
    document.querySelector('#oil-latest').innerHTML = OIL_FIELDS.map(([field, label]) => {
      const row = data.items.find(item => item.sensor_field === field);
      return `<article><p class="eyebrow">${esc(label)}</p>${row ? `<strong class="status">${esc(oilValue(row))}</strong><p class="${row.alert ? 'oil-alert' : ''}">${esc(oilStatus(row.status))}</p><p class="oil-id">Event <code>${esc(row.source_event_id)}</code><br>Observed ${timeMarkup(row.observed_at)}</p>` : '<p>No reading yet.</p>'}</article>`;
    }).join('');
    error.textContent = '';
  } catch (failure) {
    error.textContent = `Could not refresh TANK-01 readings: ${failure.message} Values shown may be old.`;
  }
}

document.querySelector('#oil-lookup').addEventListener('submit', event => {
  event.preventDefault();
  oilLookup(document.querySelector('#oil-event').value.trim());
});
// A link such as /?s09_event=s09-trace-01#oil opens straight on that event.
const oilLinked = new URLSearchParams(location.search).get('s09_event');
if (oilLinked) { document.querySelector('#oil-event').value = oilLinked; oilLookup(oilLinked); }
oilRefreshLatest();
setInterval(oilRefreshLatest, 5000);

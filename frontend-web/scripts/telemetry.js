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
  const raw = data.raw, sql = data.processed, rejected = data.rejections || [];
  const reasons = rejected.map(r => `<li>Rejected at ${esc(r.stage.replaceAll('_', ' '))}: ${esc(r.reason)} (${timeMarkup(r.rejected_at)})</li>`).join('');
  if (!raw && !sql) return `<p><strong>${esc(data.event_id)}</strong>: no raw row and no SQL row in this database.</p>${reasons ? `<ul class="oil-alert-list oil-alert">${reasons}</ul>` : '<p>No rejection is recorded for this ID either. Check the Gateway log: the reading may not have reached ingestion.</p>'}`;
  const rows = [
    ['Source event ID', esc(data.event_id)],
    ['Raw row', raw ? `present — received ${timeMarkup(raw.received_at)} via ${esc(raw.source)}` : 'absent'],
    ...(raw?.duplicate_count ? [['Duplicates', `${esc(raw.duplicate_count)} repeated delivery(ies) recorded and ignored; last ${timeMarkup(raw.last_duplicate_at)}`]] : []),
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
    // F-04: a database read outage is a safe HTTP 503; the event is not lost.
    result.innerHTML = error.status === 503
      ? `<p class="oil-error">HTTP 503 — ${esc(error.message)} The stored event is not lost; try again after the database recovers.</p>`
      : `<p class="oil-error">Lookup failed: ${esc(error.message)}</p>`;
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

// ===== S09 TANK-01 controls (US-02, Aung) ====================================
const OIL_ACTUATOR_ROWS = [
  {id: 'INLET-01', label: 'Inlet valve', states: ['open', 'closed'], engage: 'close inlet', release: 'open inlet'},
  {id: 'COOL-01', label: 'Cooling system', states: ['off', 'on'], engage: 'cool', release: 'stop cooling'},
  {id: 'PUMP-01', label: 'Pump', states: ['normal', 'high'], engage: 'increase pump speed', release: 'normal pump speed'},
  {id: 'SAFETY-01', label: 'Safety shut-off valve', states: ['open', 'closed'], engage: 'close safety valve', release: 'open safety valve'},
];
const OIL_COMMAND_STATES = {pending: 'accepted — waiting for the actuator report', observed: 'confirmed by actuator report',
  publication_failed: 'not delivered to the broker', timed_out: 'no matching report within 10 s', rejected: 'rejected by Gateway'};
const oilSending = new Set();

function oilActuatorRow(config, state) {
  const observed = state?.observed;
  const reported = observed && observed.value != null ? config.states[observed.value ? 1 : 0] : null;
  const freshness = observed?.state === 'fresh' ? 'fresh' : 'stale';
  const command = state?.command;
  const ready = state?.activation === 'active' && command?.state !== 'pending' && !oilSending.has(config.id);
  const button = name => `<button type="button" data-oil-command="${esc(name)}" ${ready ? '' : 'disabled'}>${esc(name)}</button>`;
  return `<tr><th scope="row">${esc(config.label)}<br><code>${esc(config.id)}</code></th>` +
    `<td data-label="Reported state">${state ? (reported ? `<strong>${esc(reported)}</strong> (${freshness}, ${timeMarkup(observed.received_at)})` : 'unknown — no report yet') : 'not registered'}</td>` +
    `<td data-label="Latest command">${command ? `${esc(command.name || (command.value ? 'engage' : 'release'))}: ${esc(OIL_COMMAND_STATES[command.state] || command.state)}<br><code>${esc(command.command_id)}</code>` : 'none'}</td>` +
    `<td class="oil-buttons" data-label="Send">${button(config.engage)} ${button(config.release)}</td></tr>`;
}

async function oilRefreshActuators() {
  try {
    const data = await get('/actuators');
    const byId = new Map(data.actuators.map(item => [item.device_id, item]));
    document.querySelector('#oil-actuator-rows').innerHTML = OIL_ACTUATOR_ROWS.map(config => oilActuatorRow(config, byId.get(config.id))).join('');
  } catch (failure) {
    document.querySelector('#oil-command-message').textContent = `Could not refresh TANK-01 actuators: ${failure.message}`;
  }
}

document.querySelector('#oil-actuator-rows').addEventListener('click', async event => {
  const button = event.target.closest('button[data-oil-command]');
  if (!button || button.disabled) return;
  const command = button.dataset.oilCommand;
  const config = OIL_ACTUATOR_ROWS.find(row => row.engage === command || row.release === command);
  const message = document.querySelector('#oil-command-message');
  oilSending.add(config.id);
  message.textContent = `Sending "${command}"…`;
  try {
    const response = await fetch('/api/v1/s09/commands', {
      method: 'POST', signal: AbortSignal.timeout(8000),
      headers: {'Content-Type': 'application/json', Authorization: `Bearer ${document.querySelector('#oil-token').value}`},
      body: JSON.stringify({device_id: 'TANK-01', command}),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
    message.textContent = `"${command}" accepted as command ${data.command_id}. Waiting for ${data.actuator_id} to report "${data.requested_state}".`;
    oilFollowCommand(data.command_id);
  } catch (failure) {
    message.textContent = `"${command}" was not accepted: ${failure.message}`;
  } finally {
    oilSending.delete(config.id);
    oilRefreshActuators();
  }
});
oilRefreshActuators();
setInterval(oilRefreshActuators, 2000);

// ===== S09 receipts, dispatches and balance (US-03, Aung) ====================
async function oilRefreshTransactions() {
  try {
    const data = await get('/s09/transactions');
    document.querySelector('#oil-balance').textContent = data.balance ? `Balance from stored movements: ${data.balance.status}` : 'Balance unavailable.';
    document.querySelector('#oil-transaction-rows').innerHTML = data.items.length ? data.items.map(row =>
      `<tr><td data-label="Source event ID"><code>${esc(row.source_event_id)}</code></td><td data-label="Record">${esc(row.record_kind)}</td><td data-label="Transaction">${esc(row.transaction_id || '—')}</td>` +
      `<td data-label="Volume">${esc(oilValue(row) || '—')}</td><td data-label="Status" class="${row.alert ? 'oil-alert' : ''}">${esc(row.status)}</td></tr>`).join('') :
      '<tr><td colspan="5">No movements in this run yet.</td></tr>';
  } catch (failure) {
    document.querySelector('#oil-balance').textContent = `Could not refresh movements: ${failure.message}`;
  }
}

document.querySelector('#oil-transaction').addEventListener('submit', async event => {
  event.preventDefault();
  const message = document.querySelector('#oil-transaction-message');
  message.textContent = 'Registering…';
  try {
    const response = await fetch('/api/v1/s09/transactions', {
      method: 'POST', signal: AbortSignal.timeout(8000),
      headers: {'Content-Type': 'application/json', Authorization: `Bearer ${document.querySelector('#oil-token').value}`},
      body: JSON.stringify({kind: document.querySelector('#oil-tx-kind').value,
        transaction_id: document.querySelector('#oil-tx-id').value.trim(),
        volume_l: Number(document.querySelector('#oil-tx-volume').value)}),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
    message.textContent = `${data.status} (event ${data.event_id})`;
  } catch (failure) {
    message.textContent = `Not registered: ${failure.message}`;
  }
  oilRefreshTransactions();
});
oilRefreshTransactions();
setInterval(oilRefreshTransactions, 5000);

// ===== S09 discrepancy alerts (US-04, Aung) ===================================
const oilAlertItem = row => `<li class="${row.alert ? 'oil-alert' : ''}">${esc(row.status)} <span class="oil-id">(event <code>${esc(row.source_event_id)}</code>)</span></li>`;

async function oilRefreshAlerts() {
  try {
    const data = await get('/s09/alerts');
    document.querySelector('#oil-alert-summary').textContent = data.alerts ? `${data.alerts} open discrepancy alert(s) in run ${data.run_id}:` : 'No discrepancy alerts in this run.';
    document.querySelector('#oil-alert-list').innerHTML = data.items.filter(row => row.alert).map(oilAlertItem).join('');
  } catch (failure) {
    document.querySelector('#oil-alert-summary').textContent = `Could not refresh alerts: ${failure.message}`;
  }
}

document.querySelector('#oil-alert-lookup').addEventListener('submit', async event => {
  event.preventDefault();
  const result = document.querySelector('#oil-alert-result');
  const transactionId = document.querySelector('#oil-alert-tx').value.trim();
  try {
    const data = await get('/s09/alerts', {transaction_id: transactionId});
    result.innerHTML = data.items.length ? `<ul class="oil-alert-list">${data.items.map(oilAlertItem).join('')}</ul>` :
      `<p>No discrepancy check recorded for ${esc(transactionId)}.</p>`;
  } catch (failure) {
    result.innerHTML = `<p class="oil-error">Check failed: ${esc(failure.message)}</p>`;
  }
});
oilRefreshAlerts();
setInterval(oilRefreshAlerts, 5000);

// ===== S09 command result (US-05, Aung) ======================================
// Acceptance, the actuator's own report and the process value after the report
// are shown as three separate lines, linked by one command_id.
let oilFollowing = null;
async function oilFollowCommand(commandId, deadline = Date.now() + 40000) {
  oilFollowing = commandId;
  const panel = document.querySelector('#oil-command-result');
  try {
    const data = await get(`/s09/commands/${encodeURIComponent(commandId)}`);
    const c = data.command, after = data.reading_after_report;
    panel.innerHTML = `<div class="table-wrap"><table class="oil-kv"><caption>Command <code>${esc(c.command_id)}</code></caption><tbody>` +
      `<tr><th scope="row">1. Accepted</th><td>${esc(c.command)} → ${esc(c.actuator_id)} (${esc(c.role)}) at ${timeMarkup(c.accepted_at)}</td></tr>` +
      `<tr><th scope="row">2. Actuator report</th><td>${c.reported_state ? `<strong>${esc(c.reported_state)}</strong> at ${timeMarkup(c.reported_at)}<br>report <code>${esc(c.report_event_id)}</code>` : esc(data.live_state === 'pending' || c.outcome === 'accepted' ? 'waiting for the actuator report…' : c.outcome)}</td></tr>` +
      `<tr><th scope="row">3. Effect</th><td>Expected: ${esc(data.expected_effect)}<br>${after ? `${esc(data.process_field)} now ${esc(oilValue(after))} (event <code>${esc(after.source_event_id)}</code>)` : `waiting for a ${esc(data.process_field)} reading after the report…`}</td></tr>` +
      `</tbody></table></div>`;
    if (oilFollowing === commandId && !after && c.outcome !== 'rejected' && c.outcome !== 'publication_failed' && Date.now() < deadline) {
      setTimeout(() => oilFollowCommand(commandId, deadline), 2000);
    }
  } catch (failure) {
    panel.innerHTML = `<p class="oil-error">Could not read command ${esc(commandId)}: ${esc(failure.message)}</p>`;
  }
}

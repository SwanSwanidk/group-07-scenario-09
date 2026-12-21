// S09 Oil Registration dashboard (s09.html), Group 7.
// Moved here from telemetry.js so the home lab page and the S09 page no longer mix.
// Same API calls as before: /api/v1/s09/*, /api/v1/actuators, /api/v1/registrations.
import {get} from './http.js';
import {escapeHtml as esc, timeMarkup} from './common.js';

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

// Tank gauge: newest tank_level reading against the 1000 L capacity.
function oilGauge(row) {
  const fill = document.querySelector('#gauge-fill');
  const text = document.querySelector('#gauge-text');
  if (!row) { fill.style.width = '0%'; text.textContent = 'Waiting for a reading…'; return; }
  const level = Number(row.numeric_value);
  fill.style.width = `${Math.max(0, Math.min(100, level / 10))}%`;
  fill.classList.toggle('high', level >= 900);
  text.innerHTML = `<strong>${esc(oilValue(row))}</strong> · ${esc(oilStatus(row.status))} · event <code>${esc(row.source_event_id)}</code>`;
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
    oilGauge(data.items.find(item => item.sensor_field === 'tank_level'));
    error.textContent = '';
  } catch (failure) {
    error.textContent = `Could not refresh TANK-01 readings: ${failure.message} Values shown may be old.`;
  }
}

document.querySelector('#oil-lookup').addEventListener('submit', event => {
  event.preventDefault();
  oilLookup(document.querySelector('#oil-event').value.trim());
});
// A link such as /s09.html?event=s09-trace-01#lookup opens straight on that event.
const oilParams = new URLSearchParams(location.search);
const oilLinked = oilParams.get('event') || oilParams.get('s09_event');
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

// ===== S09 devices: registration of TANK-01 and its four actuators ==========
const S09_DEVICES = [['TANK-01', 'Tank sensor (level, temperature, flow, pressure)'], ['INLET-01', 'Inlet valve'],
  ['COOL-01', 'Cooling system'], ['PUMP-01', 'Pump'], ['SAFETY-01', 'Safety shut-off valve']];
const S09_ACTIVATION = {pending: 'Pending — waiting for Gateway activation', active: 'Active — admitted by Gateway',
  unavailable: 'Unavailable — Gateway activation not confirmed'};

async function s09RefreshDevices() {
  const message = document.querySelector('#s09-device-message');
  try {
    const data = await get('/registrations');
    const saved = new Map(data.registrations.map(row => [row.device_id, row]));
    document.querySelector('#s09-device-rows').innerHTML = S09_DEVICES.map(([id, role]) => {
      const row = saved.get(id);
      const state = row ? (S09_ACTIVATION[row.activation] || 'Unknown') : 'Not registered';
      return `<tr><th scope="row"><code>${esc(id)}</code></th><td data-label="Role">${esc(role)}</td>` +
        `<td data-label="Registration"><span class="registration-activation ${esc(row?.activation || 'none')}">${esc(state)}</span>${row ? `<br>since ${timeMarkup(row.registered_at)}` : ''}</td>` +
        `<td data-label="Action">${row ? '—' : `<button type="button" data-register="${esc(id)}">Register</button>`}</td></tr>`;
    }).join('');
    if (message.dataset.sticky !== 'yes') message.textContent = '';
  } catch (failure) {
    message.textContent = `Could not refresh device registrations: ${failure.message}`;
  }
}

document.querySelector('#s09-device-rows').addEventListener('click', async event => {
  const button = event.target.closest('button[data-register]');
  if (!button) return;
  const message = document.querySelector('#s09-device-message');
  button.disabled = true;
  message.dataset.sticky = 'yes';
  message.textContent = `Registering ${button.dataset.register}…`;
  try {
    const response = await fetch('/api/v1/registrations', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, signal: AbortSignal.timeout(8000),
      body: JSON.stringify({device_id: button.dataset.register}),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
    message.textContent = `${button.dataset.register} registration saved. Gateway activation follows within a few seconds.`;
  } catch (failure) {
    message.textContent = `${button.dataset.register} was not registered: ${failure.message}`;
  }
  setTimeout(() => { message.dataset.sticky = ''; }, 6000);
  s09RefreshDevices();
});
s09RefreshDevices();
setInterval(s09RefreshDevices, 3000);

// Highlight the nav entry of the section in view.
const navLinks = [...document.querySelectorAll('nav a[href^="#"]')];
const observer = new IntersectionObserver(entries => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    navLinks.forEach(link => link.classList.toggle('active', link.getAttribute('href') === `#${entry.target.id}`));
  }
}, {rootMargin: '-20% 0px -70% 0px'});
document.querySelectorAll('main > section[id]').forEach(section => observer.observe(section));

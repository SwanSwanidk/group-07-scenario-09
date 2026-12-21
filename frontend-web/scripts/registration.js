import {escapeHtml, timeMarkup} from './common.js';

const form = document.querySelector('#registration-form');
const select = document.querySelector('#registration-device');
const submit = document.querySelector('#registration-submit');
const details = document.querySelector('#registration-details');
const result = document.querySelector('#registration-result');
const error = document.querySelector('#registration-error');
const loadError = document.querySelector('#registration-load-error');
const gateway = document.querySelector('#registration-gateway');
const rows = document.querySelector('#registration-rows');
const table = document.querySelector('#registration-table');
const empty = document.querySelector('#registration-empty');
let catalogue = new Map();
let registrations = [];
let loading = false;
let saving = false;
let catalogueLoaded = false;
// S09 devices are registered on their own page (s09.html).
const S09_DEVICES = new Set(['TANK-01', 'INLET-01', 'COOL-01', 'PUMP-01', 'SAFETY-01']);
const readable = value => String(value ?? 'Unavailable').replaceAll('_', ' ');
const capability = device => device.kind === 'actuator' ? 'Manual ON / OFF' :
  `${readable(device.metric)}${device.unit ? ` (${device.unit})` : ''}`;

async function get(path) {
  const response = await fetch(`/api/v1${path}`, {signal: AbortSignal.timeout(5000)});
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
  if (data === null) throw new Error('The server did not return device data.');
  return data;
}

function selectionChanged() {
  const device = catalogue.get(select.value);
  details.textContent = device ? `${readable(device.kind)} · ${readable(device.device_type)} · ${readable(device.room)} · ${capability(device)}${device.interval_seconds != null ? ` · readings every ${device.interval_seconds} seconds` : ''}` : 'Select a device to see its room and capabilities.';
  submit.disabled = saving || !device;
}

async function loadCatalogue() {
  const data = await get('/devices/catalogue');
  const devices = data.devices.filter(device => !S09_DEVICES.has(device.device_id));
  catalogue = new Map(devices.map(device => [device.device_id, device]));
  const selected = select.value;
  select.innerHTML = '<option value="">Select a supported device</option>' + devices.map(device =>
    `<option value="${escapeHtml(device.device_id)}">${escapeHtml(`${device.device_id} — ${readable(device.kind)}, ${readable(device.room)}, ${capability(device)}`)}</option>`).join('');
  select.value = selected;
  catalogueLoaded = true;
  select.disabled = saving;
  selectionChanged();
}

const activationLabels = {
  pending: 'Pending — waiting for Gateway activation',
  active: 'Active — admitted by Gateway',
  unavailable: 'Unavailable — Gateway activation not confirmed',
};

function renderRegistrations(current = true) {
  rows.innerHTML = registrations.map(registration => {
    const device = catalogue.get(registration.device_id) || registration;
    const activation = current ? registration.activation : 'unavailable';
    return `<tr><th scope="row">${escapeHtml(registration.device_id)}</th><td>${escapeHtml(`${readable(registration.kind)} / ${readable(registration.device_type)}`)}</td><td>${escapeHtml(readable(device.room))}</td><td>${escapeHtml(capability(device))}</td><td>${timeMarkup(registration.registered_at)}</td><td><span class="registration-activation ${escapeHtml(activation)}">${escapeHtml(activationLabels[activation] || 'Unknown')}</span></td></tr>`;
  }).join('');
  table.hidden = registrations.length === 0;
  empty.hidden = !current || registrations.length !== 0;
}

async function refresh() {
  if (loading) return;
  loading = true;
  try {
    if (!catalogueLoaded) await loadCatalogue();
    const data = await get('/registrations');
    registrations = data.registrations.filter(registration => !S09_DEVICES.has(registration.device_id));
    renderRegistrations();
    const labels = {unknown: 'Waiting for the Gateway to confirm saved registrations.', active: 'The Gateway has recently confirmed the saved registrations.', unavailable: 'Gateway activation is unavailable. Saved registrations are kept; admission will resume when the Gateway confirms them.'};
    gateway.textContent = labels[data.gateway.state] || 'Gateway activation is unknown.';
    loadError.textContent = '';
  } catch (failure) {
    loadError.textContent = `Could not refresh device registrations: ${failure.message} Retrying every 2 seconds. Any rows shown are the last saved list; current activation cannot be confirmed.`;
    gateway.textContent = 'Gateway activation cannot be checked.';
    renderRegistrations(false);
  } finally {
    loading = false;
  }
}

select.addEventListener('change', selectionChanged);
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (saving || !form.reportValidity()) return;
  if (!catalogue.has(select.value)) {
    error.textContent = 'Choose a supported device from the list.';
    return;
  }
  saving = true;
  select.disabled = true;
  submit.disabled = true;
  error.textContent = '';
  result.textContent = 'Saving registration…';
  try {
    const response = await fetch('/api/v1/registrations', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({device_id: select.value}), signal: AbortSignal.timeout(8000),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
    if (!['registered', 'already_registered'].includes(data?.result) || !data.registration) throw new Error('The server returned an unexpected registration result.');
    result.textContent = data.result === 'already_registered' ? `${data.registration.device_id} is already registered. Its original registration has been kept.` : `${data.registration.device_id} registration saved. Gateway activation is shown separately below.`;
    await refresh();
  } catch (failure) {
    result.textContent = '';
    error.textContent = `Registration could not be confirmed: ${failure.message} Check the saved list before retrying; repeating a registration keeps the original record.`;
  } finally {
    saving = false;
    select.disabled = !catalogueLoaded;
    selectionChanged();
  }
});

refresh();
setInterval(refresh, 2000);

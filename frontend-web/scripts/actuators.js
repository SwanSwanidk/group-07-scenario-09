import {escapeHtml, localTime} from './common.js';

const rows = document.querySelector('#actuator-rows');
const table = document.querySelector('#actuator-table');
const empty = document.querySelector('#actuator-empty');
const error = document.querySelector('#actuator-error');
const requests = new Map();
const messages = new Map();
let states = [];
let current = false;
let refreshing = false;
// S09 safety actuators are controlled only from the authorised TANK-01 panel.
const OIL_ACTUATORS = new Set(['INLET-01', 'COOL-01', 'PUMP-01', 'SAFETY-01']);

async function request(path, options = {}) {
  const response = await fetch(`/api/v1${path}`, {...options, signal: AbortSignal.timeout(5000)});
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const failure = new Error(data?.error?.message || `Request failed (${response.status}).`);
    failure.code = data?.error?.code;
    throw failure;
  }
  return data;
}

function render() {
  const ids = states.map(state => state.device_id);
  // Keep controls mounted during polling so keyboard focus stays on its button.
  for (const row of [...rows.children]) if (!ids.includes(row.dataset.deviceId)) row.remove();
  for (const state of states) {
    let row = [...rows.children].find(item => item.dataset.deviceId === state.device_id);
    if (!row) {
      row = document.createElement('tr');
      row.dataset.deviceId = state.device_id;
      row.innerHTML = `<th scope="row">${escapeHtml(state.device_id)}</th><td data-field="activation"></td><td data-field="observed"></td><td data-field="environment"></td><td><span data-field="command" role="status"></span><p data-field="message" role="status"></p></td><td class="actuator-buttons"><button type="button" data-power="on" aria-label="Turn ${escapeHtml(state.device_id)} ON">ON</button> <button type="button" data-power="off" aria-label="Turn ${escapeHtml(state.device_id)} OFF">OFF</button></td>`;
      rows.append(row);
    }
    const field = name => row.querySelector(`[data-field="${name}"]`);
    field('activation').textContent = current ? ({active: 'Active', pending: 'Pending activation', unavailable: 'Unavailable'}[state.activation] || 'Unknown') : 'Unavailable — cannot check';
    const observed = state.observed;
    const fresh = current && observed.state === 'fresh';
    const power = observed.value === true ? 'ON' : observed.value === false ? 'OFF' : null;
    field('observed').textContent = fresh && power ? `${power} — fresh report, received ${localTime(observed.received_at)}` :
      power ? `${power} — last reported, stale; received ${localTime(observed.received_at)}` : 'Unknown — no observed state available';
    field('observed').className = fresh ? 'actuator-fresh' : 'actuator-uncertain';
    const sync = {synced: 'Synced — applied state delivered to Environment', pending: 'Pending — applied state awaiting Environment', unknown: 'Unknown — no delivery confirmation'};
    field('environment').textContent = fresh ? (sync[observed.environment_sync] || sync.unknown) : 'Unknown — waiting for a fresh actuator report';
    const command = state.command;
    const pending = requests.get(state.device_id);
    const labels = {
      pending: 'Pending — waiting for the actuator to report application',
      observed: 'Observed — actuator reported the requested state',
      publication_failed: 'Publication failed — command delivery was not confirmed',
      timed_out: 'Timed out — no matching report arrived within 10 seconds',
    };
    field('command').textContent = pending ? (pending.command_id ? 'Command accepted — waiting for an actuator report' : 'Sending command — awaiting server response') :
      command ? `${command.value ? 'ON' : 'OFF'} requested: ${labels[command.state] || 'Unknown result'}${current ? '' : ' (last checked; current result unavailable)'}` : 'No command requested';
    field('message').textContent = messages.get(state.device_id) || '';
    const disabled = !current || state.activation !== 'active' || Boolean(pending) || command?.state === 'pending';
    row.querySelectorAll('button').forEach(button => { button.disabled = disabled; });
  }
  table.hidden = states.length === 0;
  empty.hidden = !current || states.length !== 0;
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  const requestsAtStart = new Map(requests);
  try {
    const data = await request('/actuators');
    if (!Array.isArray(data?.actuators)) throw new Error('Unexpected actuator response.');
    states = data.actuators.filter(state => !OIL_ACTUATORS.has(state.device_id));
    current = true;
    for (const state of states) {
      const pending = requests.get(state.device_id);
      // A read begun after acceptance is authoritative, including after a
      // backend restart clears its volatile command history.
      if (pending?.command_id && requestsAtStart.get(state.device_id) === pending) requests.delete(state.device_id);
    }
    error.textContent = '';
  } catch (failure) {
    current = false;
    error.textContent = `Could not refresh actuators: ${failure.message} Controls are unavailable; any values shown are historical. Retrying every 2 seconds.`;
  } finally {
    refreshing = false;
    render();
  }
}

rows.addEventListener('click', async event => {
  const button = event.target.closest('button[data-power]');
  if (!button || button.disabled) return;
  const deviceId = button.closest('tr').dataset.deviceId;
  const state = states.find(item => item.device_id === deviceId);
  if (!current || state?.activation !== 'active' || requests.has(deviceId) || state.command?.state === 'pending') return;
  const value = button.dataset.power === 'on';
  requests.set(deviceId, {});
  messages.delete(deviceId);
  render();
  try {
    const data = await request(`/actuators/${encodeURIComponent(deviceId)}/commands`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({command: 'set_power', value}),
    });
    if (data?.state !== 'pending' || typeof data.command_id !== 'string') throw new Error('Unexpected command response.');
    // A publish response never updates the observed ON/OFF value.
    requests.set(deviceId, {command_id: data.command_id});
    messages.set(deviceId, `${value ? 'ON' : 'OFF'} request accepted. The observed state is reported separately.`);
  } catch (failure) {
    requests.delete(deviceId);
    messages.set(deviceId, failure.code === 'command_pending' ? 'Another command is already pending. Waiting for its result.' : `Command could not be confirmed: ${failure.message} Check the observed state and latest command before retrying.`);
    current = false;
  } finally {
    render();
    await refresh();
  }
});

refresh();
setInterval(refresh, 2000);

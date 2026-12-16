import {get} from './http.js';
import {escapeHtml as esc, timeMarkup} from './common.js';
const form = document.querySelector('#filters'), state = document.querySelector('#state');
let page = 1, totalPages = 0, requestId = 0;
form.elements.device_id.value = new URLSearchParams(location.search).get('device_id') || '';
/** Read active filters and convert local dates to UTC for the API. */
function filters() { const values = Object.fromEntries(new FormData(form)); for (const key of ['start','end']) if (values[key]) values[key] = new Date(values[key]).toISOString(); return values; }
function identifier(value, name) { return value ? `<button class="id" data-filter="${name}" data-value="${esc(value)}" title="Filter by ${esc(value)}">${esc(value.slice(0,8))}...</button> <button class="copy" data-copy="${esc(value)}" title="Copy full ${name}">Copy</button>` : 'Unavailable'; }
function row(r) { const error = [r.error_type, r.error_message].filter(Boolean).join(': '); return `<tr><td>${timeMarkup(r.occurred_at)}</td><td>${identifier(r.event_id,'event_id')}<br>${identifier(r.trace_id,'trace_id')}</td><td>${esc(r.device_id || 'Unavailable')}</td><td>${esc(r.stage)}<br><span class="badge ${esc(r.outcome)}">${esc(r.outcome)}</span></td><td>${esc(r.worker_name || 'Unavailable')}<br>${r.duration_ms == null ? 'Unavailable' : `${esc(r.duration_ms)} ms`}</td><td>${esc(error.length > 100 ? error.slice(0,100)+'...' : error) || 'Unavailable'}</td><td><details><summary>Inspect</summary><p>${esc(r.error_message || 'No error message')}</p><pre>${esc(JSON.stringify(r.details ?? {},null,2))}</pre></details></td></tr>`; }
/** Preserve filters and page on request errors so the user can retry. */
async function load() { const current = ++requestId; state.textContent = 'Loading trace stages...'; try { const data = await get('/traces',{...filters(),page,page_size:50}); if (current !== requestId) return; totalPages = data.total_pages; document.querySelector('#rows').innerHTML = data.items.map(row).join(''); state.textContent = data.items.length ? `${data.total} trace stages match.` : 'No trace rows match these filters. This does not mean telemetry was not published.'; document.querySelector('#page').textContent = `Page ${data.page} of ${data.total_pages}; ${data.total} rows`; document.querySelector('#previous').disabled = page <= 1; document.querySelector('#next').disabled = page >= totalPages; } catch (error) { if (current === requestId) state.textContent = `Unable to load traces: ${error.message}. Filters and page are retained; refresh to retry.`; } }
form.addEventListener('submit', e => { e.preventDefault(); page=1; load(); });
form.addEventListener('change', () => { page=1; load(); });
form.addEventListener('reset', () => { setTimeout(() => { page=1; load(); },0); });
document.querySelector('#refresh').addEventListener('click',load);
document.querySelector('#previous').addEventListener('click',() => { if(page>1) { page--; load(); } });
document.querySelector('#next').addEventListener('click',() => { if(page<totalPages) { page++; load(); } });
document.querySelector('#rows').addEventListener('click', async e => { const filter = e.target.closest('[data-filter]'), copy = e.target.closest('[data-copy]'); if (filter) { form.elements[filter.dataset.filter].value = filter.dataset.value; page=1; load(); } if (copy) { try { await navigator.clipboard.writeText(copy.dataset.copy); state.textContent = 'Full ID copied.'; } catch { state.textContent = `Full ID: ${copy.dataset.copy}`; } } });
load();



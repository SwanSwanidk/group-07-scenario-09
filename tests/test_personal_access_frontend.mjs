import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {mountPersonalAccess} from '../frontend-web/scripts/personal-access.js';

const p1 = '11000000-0000-4000-8000-000000000001';
const p2 = '11000000-0000-4000-8000-000000000002';
const record = person_id => ({person_id, display_name: '<img src=x onerror=alert(1)>',
  home_id: 'synthetic-home', home_label: 'Synthetic label', accommodation_note: 'must be omitted'});
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
};
const response = data => ({ok: true, json: async () => data});

function fixture(fetch) {
  const elements = new Map();
  const document = {getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      textContent: '', value: id === 'personal-actor' ? 'a1' : '', attributes: {}, listeners: {},
      set innerHTML(_) { throw new Error('Unsafe HTML rendering'); },
      setAttribute(key, value) { this.attributes[key] = value; },
      addEventListener(event, callback) { this.listeners[event] = callback; },
      fire(event) { return this.listeners[event](); },
    });
    return elements.get(id);
  }};
  const view = mountPersonalAccess(document, fetch);
  const el = id => document.getElementById(`personal-${id}`);
  return {...view, el};
}

test('distinct list/detail/sensitive routes, fixed fixture identities and safe explicit fields', async () => {
  const calls = [];
  const view = fixture(async (url, options) => {
    calls.push({url, options});
    return response(url.includes('?') ? {items: [record(p1)], total: 1, limit: 20, offset: 0}
      : url.endsWith('/sensitive') ? {person_id: p1, accommodation_note: '<script>unsafe()</script>'} : record(p1));
  });
  await view.el('list').fire('click');
  assert.match(view.el('result').textContent, /<img/);
  assert.equal(view.el('result').textContent.includes('accommodation_note'), false);
  assert.equal(calls[0].url, '/api/v1/personal-records?limit=20&offset=0');
  await view.el('detail').fire('click');
  assert.equal(calls[1].url, `/api/v1/personal-records/${p1}`);
  await view.el('sensitive').fire('click');
  assert.equal(calls[2].url, `/api/v1/personal-records/${p1}/sensitive`);
  assert.equal(view.el('result').textContent, '');
  assert.match(view.el('sensitive-result').textContent, /<script>/);
  const migration = await readFile(new URL('../database/personal_access.sql', import.meta.url), 'utf8');
  const digests = [...migration.matchAll(/INSERT INTO demo_actors VALUES \('[^']+','([a-f0-9]+)'\)/g)].map(match => match[1]);
  for (const [index, actor] of ['a1', 'a2', 'a3'].entries()) {
    view.el('actor').value = actor;
    view.el('actor').fire('change');
    await view.request('detail');
    const {options} = calls.at(-1);
    const token = options.headers.Authorization.slice('Bearer '.length);
    assert.ok(createHash('sha256').update(token).digest('hex') === digests[index], 'Credential must match its seeded actor');
    assert.equal(options.cache, 'no-store');
    assert.ok(options.signal instanceof AbortSignal);
    assert.equal(view.el('person').value, actor === 'a3' ? p2 : p1);
  }
});

test('actor switch clears all prior values and aborts; late fetch cannot repopulate them', async () => {
  const pending = deferred();
  let signal;
  const view = fixture(async (_url, options) => { signal = options.signal; return pending.promise; });
  view.el('result').textContent = 'previous personal';
  view.el('sensitive-result').textContent = 'previous sensitive';
  view.el('error').textContent = 'previous error';
  const request = view.request('detail');
  assert.equal(view.el('result').textContent, '');
  assert.match(view.el('status').textContent, /Loading/);
  view.el('actor').value = 'a3';
  view.el('actor').fire('change');
  assert.equal(signal.aborted, true);
  for (const field of ['result', 'sensitive-result', 'status', 'error']) assert.equal(view.el(field).textContent, '');
  pending.resolve(response(record(p1))); // Mock deliberately ignores AbortSignal.
  await request;
  assert.equal(view.el('result').textContent, '');
  assert.equal(view.el('access').attributes['aria-busy'], 'false');
});

test('actor change during JSON parsing cannot replace the new actor result', async () => {
  const body = deferred();
  const started = deferred();
  let count = 0;
  const view = fixture(async () => ++count === 1
    ? {ok: true, json() { started.resolve(); return body.promise; }} : response(record(p2)));
  const first = view.request('detail');
  await started.promise;
  view.el('actor').value = 'a3';
  view.el('actor').fire('change');
  await view.request('detail');
  body.resolve(record(p1));
  await first;
  assert.equal(JSON.parse(view.el('result').textContent).person_id, p2);
});

test('new request clears sensitive data and supersedes a late failure', async () => {
  const pending = deferred();
  let count = 0;
  const view = fixture(async () => ++count === 1 ? pending.promise : response(record(p1)));
  view.el('sensitive-result').textContent = 'prior sensitive';
  const first = view.request('sensitive');
  assert.equal(view.el('sensitive-result').textContent, '');
  await view.request('detail');
  pending.reject(new Error('raw backend error'));
  await first;
  assert.equal(JSON.parse(view.el('result').textContent).person_id, p1);
  assert.equal(view.el('error').textContent, '');
  assert.equal(view.el('status').textContent, 'Personal read allowed.');
});

test('editing the requested UUID aborts and clears pending data', async () => {
  const pending = deferred();
  const view = fixture(async () => pending.promise);
  const request = view.request('detail');
  view.el('person').value = p2;
  view.el('person').fire('input');
  pending.resolve(response(record(p1)));
  await request;
  assert.equal(view.el('result').textContent, '');
  assert.equal(view.el('status').textContent, '');
});

for (const status of [400, 401, 404, 503]) {
  test(`${status} clears results and displays a safe error without parsing raw error data`, async () => {
    const view = fixture(async () => ({ok: false, status, json() { throw new Error('Do not parse errors'); }}));
    view.el('result').textContent = 'prior';
    await view.request('detail');
    assert.equal(view.el('result').textContent, '');
    assert.match(view.el('error').textContent, new RegExp(String(status)));
    assert.equal(view.el('status').textContent, '');
    assert.equal(view.el('access').attributes['aria-busy'], 'false');
  });
}

test('network and malformed response failures are visible and never echo exceptions', async () => {
  for (const fetch of [async () => { throw new Error('private failure'); },
    async () => ({ok: true, json() { throw new Error('private parse failure'); }})]) {
    const view = fixture(fetch);
    await view.request('list');
    assert.match(view.el('error').textContent, /backend connection/);
    assert.equal(view.el('error').textContent.includes('private'), false);
    assert.equal(view.el('result').textContent, '');
  }
});

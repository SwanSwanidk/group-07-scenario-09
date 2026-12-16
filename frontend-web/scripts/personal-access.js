/** Fixed, public teaching identities; anyone can impersonate these fictional actors. */
const actors = {
  "a1": {
    "credential": "lesson11-peter-granted",
    "personId": "11000000-0000-4000-8000-000000000001"
  },
  "a2": {
    "credential": "lesson11-peter-basic",
    "personId": "11000000-0000-4000-8000-000000000001"
  },
  "a3": {
    "credential": "lesson11-bruce-granted",
    "personId": "11000000-0000-4000-8000-000000000002"
  }
};

const errors = {
  400: '400: Invalid request. Enter a valid person UUID.',
  401: '401: Demo identity is required.',
  404: '404: Record not available for this demo actor.',
  503: '503: Protected data is temporarily unavailable.',
};

/** Each request owns a generation, even if fetch ignores its abort signal. */
export function mountPersonalAccess(document, fetchRequest = globalThis.fetch) {
  const element = id => document.getElementById(id);
  const selector = element('personal-actor');
  const requested = element('personal-person');
  const status = element('personal-status');
  const error = element('personal-error');
  const ordinary = element('personal-result');
  const sensitive = element('personal-sensitive-result');
  let generation = 0;
  let controller;

  function clear() {
    generation += 1;
    controller?.abort();
    controller = undefined;
    ordinary.textContent = '';
    sensitive.textContent = '';
    status.textContent = '';
    error.textContent = '';
    element('personal-access').setAttribute('aria-busy', 'false');
  }

  selector.addEventListener('change', () => {
    clear();
    requested.value = actors[selector.value]?.personId || '';
  });
  // Editing the target also invalidates a pending detail response.
  requested.addEventListener('input', clear);

  async function request(action) {
    clear();
    const actor = actors[selector.value];
    if (!actor) {
      error.textContent = 'Choose a demo actor.';
      return;
    }
    const current = generation;
    controller = new AbortController();
    const path = action === 'list' ? '?limit=20&offset=0'
      : `/${encodeURIComponent(requested.value.trim())}${action === 'sensitive' ? '/sensitive' : ''}`;
    status.textContent = 'Loading protected data...';
    element('personal-access').setAttribute('aria-busy', 'true');
    try {
      const response = await fetchRequest(`/api/v1/personal-records${path}`, {
        headers: {Authorization: `Bearer ${actor.credential}`},
        signal: controller.signal,
        cache: 'no-store',
      });
      if (generation !== current) return;
      if (!response.ok) {
        error.textContent = errors[response.status] || 'Protected request failed.';
        return;
      }
      const data = await response.json();
      if (generation !== current) return;
      // Explicit fields keep unexpected response fields out of ordinary output.
      const personal = record => ({person_id: record.person_id, display_name: record.display_name,
        home_id: record.home_id, home_label: record.home_label});
      if (action === 'sensitive') {
        sensitive.textContent = JSON.stringify({person_id: data.person_id,
          accommodation_note: data.accommodation_note}, null, 2);
      } else {
        ordinary.textContent = JSON.stringify(action === 'list'
          ? {items: data.items.map(personal), total: data.total, limit: data.limit, offset: data.offset}
          : personal(data), null, 2);
      }
      status.textContent = action === 'sensitive' ? 'Sensitive read allowed.' : 'Personal read allowed.';
    } catch {
      if (generation === current) error.textContent = 'Unable to load protected data. Check the backend connection and try again.';
    } finally {
      if (generation === current) {
        if (error.textContent) status.textContent = '';
        element('personal-access').setAttribute('aria-busy', 'false');
        controller = undefined;
      }
    }
  }

  element('personal-list').addEventListener('click', () => request('list'));
  element('personal-detail').addEventListener('click', () => request('detail'));
  element('personal-sensitive').addEventListener('click', () => request('sensitive'));
  requested.value = actors[selector.value]?.personId || '';
  return {request, clear};
}

if (typeof document !== 'undefined' && document.getElementById('personal-access')) {
  mountPersonalAccess(document);
}

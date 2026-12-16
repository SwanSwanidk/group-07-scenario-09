/** Request JSON through the same-origin proxy. */
export async function get(path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== '' && value != null));
  const response = await fetch(`/api/v1${path}${query.size ? `?${query}` : ''}`);
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error?.message || `Request failed (${response.status}).`);
  return data;
}
/** Fetch every page in a fixed history window before rendering. */
export async function history(start, end) {
  const items = [];
  let offset = 0;
  do {
    const page = await get('/telemetry', {start, end, limit: 1000, offset});
    items.push(...page.items);
    offset += page.items.length;
    if (!page.items.length && offset < page.total) throw new Error('History pagination did not advance.');
    if (offset >= page.total) break;
  } while (true);
  return items;
}

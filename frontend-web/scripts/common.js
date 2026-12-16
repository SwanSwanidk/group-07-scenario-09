/** Escape API data before inserting it into HTML. */
export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
export function localTime(value) { return value ? new Date(value).toLocaleString() : 'Unavailable'; }
export function timeMarkup(value) { return value ? `<time datetime="${escapeHtml(value)}" title="UTC: ${escapeHtml(value)}">${escapeHtml(localTime(value))}</time>` : 'Unavailable'; }


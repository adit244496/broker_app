const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function formatDate(iso?: string, withTime = false) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const date = `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  if (!withTime) return date;
  const h = d.getHours() % 12 || 12;
  const m = d.getMinutes().toString().padStart(2, '0');
  return `${date}, ${h}:${m} ${d.getHours() < 12 ? 'am' : 'pm'}`;
}

/** "₹1,25,000" or "₹21,604.92": Indian grouping, paise only when there are some. */
export function formatRupees(n?: number | null) {
  if (n == null) return '—';
  const [whole, paise] = Math.abs(n).toFixed(2).split('.');
  // Last three digits, then pairs: 1,23,45,678. Done by hand: Hermes' Intl may lack en-IN grouping.
  const grouped = whole!.length > 3 ? whole!.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + whole!.slice(-3) : whole;
  return `${n < 0 ? '-' : ''}₹${grouped}${paise === '00' ? '' : `.${paise}`}`;
}

export function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('');
}

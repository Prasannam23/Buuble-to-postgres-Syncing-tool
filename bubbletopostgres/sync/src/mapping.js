
export const KEY = { pg: 'id', bubble: 'order_id' };


export const FIELDS = [
  { pg: 'customer_name', bubble: 'customer_name', type: 'text', owner: null },
  { pg: 'book_title',    bubble: 'book_title',    type: 'text', owner: null },
  { pg: 'quantity',      bubble: 'quantity',      type: 'int',  owner: null },
  { pg: 'status',        bubble: 'status',        type: 'text', owner: 'bubble' },
  { pg: 'tracking_note', bubble: 'tracking_note', type: 'text', owner: 'postgres' },
];

export function coerce(type, v) {
  if (v === undefined || v === null || v === '') return null;
  if (type === 'int') {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return String(v);
}

// Bubble object -> { pgColumn: value }
export const bubbleToRow = (obj) =>
  Object.fromEntries(FIELDS.map((f) => [f.pg, coerce(f.type, obj[f.bubble])]));

// Postgres row -> { pgColumn: value }
export const pgValues = (row) =>
  Object.fromEntries(FIELDS.map((f) => [f.pg, coerce(f.type, row[f.pg])]));

// { pgColumn: value } -> Bubble payload (only the given columns)
export function toBubblePayload(values) {
  const out = {};
  for (const f of FIELDS) if (f.pg in values) out[f.bubble] = values[f.pg];
  return out;
}

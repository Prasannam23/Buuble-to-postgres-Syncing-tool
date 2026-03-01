
const norm = (v) => (v === undefined || v === '' ? null : v);
const same = (a, b) => JSON.stringify(norm(a)) === JSON.stringify(norm(b));

export function merge3({ base, pg, bubble, fields }) {
  const toPg = {};
  const toBubble = {};
  const nextBase = { ...(base ?? {}) };
  const conflicts = [];
  const ownerWins = [];

  for (const f of fields) {
    const k = f.pg;
    const p = norm(pg[k]);
    const u = norm(bubble[k]);

    if (same(p, u)) {            // already identical -> nothing to do
      nextBase[k] = p;
      continue;
    }

    const known = base != null && k in base;
    const b = known ? norm(base[k]) : undefined;
    const pgChanged = !known || !same(p, b);
    const bubbleChanged = !known || !same(u, b);

    if (pgChanged && !bubbleChanged) {
      toBubble[k] = p;
      nextBase[k] = p;
    } else if (bubbleChanged && !pgChanged) {
      toPg[k] = u;
      nextBase[k] = u;
    } else {
      
      const entry = { field: k, pg: p, bubble: u, base: known ? b : null, owner: f.owner ?? null };
      if (f.owner === 'bubble') {
        toPg[k] = u;
        nextBase[k] = u;
        ownerWins.push(entry);
      } else if (f.owner === 'postgres') {
        toBubble[k] = p;
        nextBase[k] = p;
        ownerWins.push(entry);
      } else {
        conflicts.push(entry);  
      }
    }
  }
  return { toPg, toBubble, nextBase, conflicts, ownerWins };
}

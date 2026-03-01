import { NextResponse } from 'next/server';
import { pool } from '../../../../lib/db';
import { ALLOWED } from '../../../../lib/fields';

// Optimistic locking: the client says which version it edited.
export async function PATCH(req, { params }) {
  const { expectedVersion, changes } = await req.json();
  const keys = Object.keys(changes || {}).filter((k) => ALLOWED.includes(k));
  if (!keys.length || !Number.isInteger(expectedVersion)) {
    return NextResponse.json({ error: 'bad request' }, { status: 400 });
  }
  const sets = keys.map((k, i) => `"${k}" = $${i + 3}`);
  const { rows } = await pool.query(
    `update orders set ${sets.join(', ')}, last_writer = 'app' where id = $1 and version = $2 returning *`,
    [params.id, expectedVersion, ...keys.map((k) => (changes[k] === '' ? null : changes[k]))],
  );
  if (!rows.length) return NextResponse.json({ error: 'version conflict, reload and retry' }, { status: 409 });
  return NextResponse.json({ version: rows[0].version });
}

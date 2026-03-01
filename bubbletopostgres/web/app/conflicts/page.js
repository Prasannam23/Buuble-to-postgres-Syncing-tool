import { pool } from '../../lib/db';
import ConflictCard from './ConflictCard';
export const dynamic = 'force-dynamic';

export default async function Conflicts() {
  const { rows: open } = await pool.query("select * from sync_conflicts where status='open' order by id");
  const { rows: recent } = await pool.query(
    "select * from sync_conflicts where status <> 'open' order by resolved_at desc nulls last limit 15");
  const clean = (c) => ({
    id: c.id, order_id: c.order_id, field: c.field, pg_value: c.pg_value, bubble_value: c.bubble_value,
    base_value: c.base_value, ai_suggestion: c.ai_suggestion,
  });
  return (
    <main>
      <h1>Conflict review</h1>
      {open.length === 0 && <p>Nothing to review 🎉</p>}
      {open.map((c) => <ConflictCard key={c.id} c={clean(c)} />)}
      <h2>Recently closed</h2>
      <table>
        <thead><tr><th>Order</th><th>Field</th><th>Postgres</th><th>Bubble</th><th>Outcome</th></tr></thead>
        <tbody>{recent.map((c) => (
          <tr key={c.id}><td>{c.order_id}</td><td>{c.field}</td>
            <td>{JSON.stringify(c.pg_value)}</td><td>{JSON.stringify(c.bubble_value)}</td><td>{c.resolution}</td></tr>
        ))}</tbody>
      </table>
    </main>
  );
}

import { pool } from './db';
import { ALLOWED } from './fields';

const fail = (status, message) => Object.assign(new Error(message), { status });


export async function resolveConflict(id, choice) {
  if (!['postgres', 'bubble'].includes(choice)) throw fail(400, 'choice must be postgres or bubble');
  const c = await pool.connect();
  try {
    await c.query('begin');
    
    await c.query('select pg_advisory_xact_lock(727001)');
    const { rows: [cf] } = await c.query("select * from sync_conflicts where id=$1 and status='open' for update", [id]);
    if (!cf) throw fail(404, 'conflict not found or already resolved');
    if (!ALLOWED.includes(cf.field)) throw fail(400, 'unknown field');

    if (choice === 'bubble') {
      await c.query(`update orders set "${cf.field}" = $1, last_writer = 'review' where id = $2`, [cf.bubble_value, cf.order_id]);
    }
    
    await c.query(
      `update sync_state set base = jsonb_set(base, array[$1::text], $2::jsonb, true) where order_id = $3`,
      [cf.field, JSON.stringify(cf.bubble_value), cf.order_id],
    );
    await c.query(`update sync_conflicts set status='resolved', resolution=$1, resolved_at=now() where id=$2`, ['keep_' + choice, id]);
    await c.query('commit');
  } catch (e) {
    await c.query('rollback').catch(() => {});
    throw e;
  } finally {
    c.release();
  }
}

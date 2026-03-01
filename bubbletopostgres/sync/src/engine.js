import { FIELDS, KEY, bubbleToRow, pgValues, toBubblePayload } from './mapping.js';
import { merge3 } from './merge.js';

const LOCK_ID = 727001; // same id is used by the web app when resolving conflicts
const COLS = new Set(FIELDS.map((f) => f.pg));

// UPDATE ... WHERE version = $expected. Returns the new version, or null if
// somebody else (the web app) changed the row since we read it.
async function guardedUpdate(db, id, version, patch) {
  const keys = Object.keys(patch).filter((k) => COLS.has(k) || k === 'bubble_id');
  const sets = keys.map((k, i) => `"${k}" = $${i + 3}`);
  sets.push(`last_writer = 'sync'`);
  const { rows } = await db.query(
    `update orders set ${sets.join(', ')} where id = $1 and version = $2 returning version`,
    [id, version, ...keys.map((k) => patch[k])],
  );
  return rows[0]?.version ?? null;
}

async function saveState(db, id, base, bubbleId) {
  await db.query(
    `insert into sync_state (order_id, base, bubble_id, synced_at)
     values ($1, $2::jsonb, $3, now())
     on conflict (order_id) do update
       set base = excluded.base, bubble_id = excluded.bubble_id, synced_at = now()`,
    [id, JSON.stringify(base), bubbleId],
  );
}

const writeLog = (db, id, direction, fields, note = null) =>
  db.query('insert into sync_log (order_id, direction, fields, note) values ($1,$2,$3::jsonb,$4)', [
    id, direction, JSON.stringify(fields), note,
  ]);

async function recordConflicts(db, id, merged) {
  for (const c of merged.conflicts) {
    await db.query(
      `insert into sync_conflicts (order_id, field, pg_value, bubble_value, base_value)
       values ($1,$2,$3::jsonb,$4::jsonb,$5::jsonb)
       on conflict (order_id, field) where status = 'open'
       do update set pg_value = excluded.pg_value, bubble_value = excluded.bubble_value`,
      [id, c.field, JSON.stringify(c.pg), JSON.stringify(c.bubble), JSON.stringify(c.base)],
    );
  }
  for (const w of merged.ownerWins) {
    await db.query(
      `insert into sync_conflicts
         (order_id, field, pg_value, bubble_value, base_value, owner, status, resolution, resolved_at)
       values ($1,$2,$3::jsonb,$4::jsonb,$5::jsonb,$6,'auto_resolved',$7,now())`,
      [id, w.field, JSON.stringify(w.pg), JSON.stringify(w.bubble), JSON.stringify(w.base), w.owner, `owner:${w.owner}`],
    );
  }
  // an open conflict whose field is no longer in conflict has converged
  await db.query(
    `update sync_conflicts set status='resolved', resolution='converged', resolved_at=now()
     where order_id=$1 and status='open' and field <> all($2::text[])`,
    [id, merged.conflicts.map((c) => c.field)],
  );
}

async function syncOne({ db, bubble, log }, id, row, bobj) {
  // 1) exists only in Bubble -> create in Postgres
  if (!row && bobj) {
    const vals = bubbleToRow(bobj);
    const cols = FIELDS.map((f) => f.pg);
    await db.query(
      `insert into orders (id, bubble_id, ${cols.map((c) => `"${c}"`).join(',')}, last_writer)
       values ($1, $2, ${cols.map((_, i) => `$${i + 3}`).join(',')}, 'sync')
       on conflict (id) do nothing`,
      [id, bobj._id, ...cols.map((c) => vals[c])],
    );
    await saveState(db, id, vals, bobj._id);
    await writeLog(db, id, 'create', vals, 'bubble -> postgres');
    log.info(`${id}: created in Postgres`);
    return;
  }

  // 2) exists only in Postgres -> create in Bubble
  if (row && !bobj) {
    if (row.bubble_id) {
      log.warn(`${id}: has a bubble_id but is missing in Bubble (deleted there?). Deletes are not synced.`);
      return;
    }
    const vals = pgValues(row);
    const bubbleId = await bubble.create({ [KEY.bubble]: id, ...toBubblePayload(vals) });
    await guardedUpdate(db, id, row.version, { bubble_id: bubbleId });
    await saveState(db, id, vals, bubbleId);
    await writeLog(db, id, 'create', vals, 'postgres -> bubble');
    log.info(`${id}: created in Bubble`);
    return;
  }

  // 3) exists on both sides -> three-way merge
  const pg = pgValues(row);
  const bv = bubbleToRow(bobj);
  const merged = merge3({ base: row.state_base ?? null, pg, bubble: bv, fields: FIELDS });

  const pgPatch = { ...merged.toPg };
  if (!row.bubble_id) pgPatch.bubble_id = bobj._id;

  if (Object.keys(pgPatch).length) {
    const v = await guardedUpdate(db, id, row.version, pgPatch);
    if (v === null) {
      log.info(`${id}: row changed while syncing, retrying next cycle`);
      return; // nothing else done yet, so nothing to undo
    }
  }
  if (Object.keys(merged.toBubble).length) {
    await bubble.update(bobj._id, toBubblePayload(merged.toBubble));
  }

  await recordConflicts(db, id, merged);
  await saveState(db, id, merged.nextBase, bobj._id);

  if (Object.keys(merged.toPg).length) {
    await writeLog(db, id, 'bubble->pg', merged.toPg);
    log.info(`${id}: bubble -> pg ${Object.keys(merged.toPg)}`);
  }
  if (Object.keys(merged.toBubble).length) {
    await writeLog(db, id, 'pg->bubble', merged.toBubble);
    log.info(`${id}: pg -> bubble ${Object.keys(merged.toBubble)}`);
  }
  if (merged.conflicts.length) log.warn(`${id}: ${merged.conflicts.length} conflict(s) need review`);
}

async function sendAlerts({ pool, cfg, log }) {
  if (!cfg.n8nWebhookUrl) return;
  const { rows } = await pool.query(
    `select id, order_id, field, pg_value, bubble_value
     from sync_conflicts where status='open' and alerted_at is null order by id`,
  );
  if (!rows.length) return;
  try {
    const res = await fetch(cfg.n8nWebhookUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ conflicts: rows, review_url: cfg.reviewUrl }),
    });
    if (!res.ok) throw new Error(`n8n responded ${res.status}`);
    await pool.query('update sync_conflicts set alerted_at = now() where id = any($1)', [rows.map((r) => r.id)]);
    log.info(`alerted n8n about ${rows.length} conflict(s)`);
  } catch (e) {
    log.warn(`alert failed (will retry next cycle): ${e.message}`);
  }
}

export async function runCycle({ pool, bubble, cfg, log }) {
  const lock = await pool.connect();
  try {
    const { rows: [{ ok }] } = await lock.query('select pg_try_advisory_lock($1) as ok', [LOCK_ID]);
    if (!ok) {
      log.info('another sync (or a conflict resolution) holds the lock, skipping this cycle');
      return;
    }

    const bubbleRows = await bubble.listAll();
    const bubbleMap = new Map();
    for (const b of bubbleRows) {
      if (!b[KEY.bubble]) { log.warn(`Bubble object ${b._id} has no ${KEY.bubble}, skipped`); continue; }
      bubbleMap.set(b[KEY.bubble], b);
    }

    const { rows: pgRows } = await pool.query(
      `select o.*, s.base as state_base from orders o left join sync_state s on s.order_id = o.id`,
    );
    const pgMap = new Map(pgRows.map((r) => [r.id, r]));

    const ids = new Set([...bubbleMap.keys(), ...pgMap.keys()]);
    for (const id of ids) {
      try {
        await syncOne({ db: pool, bubble, log }, id, pgMap.get(id), bubbleMap.get(id));
      } catch (e) {
        log.error(`${id}: ${e.message}`); // one bad row must not stop the cycle
      }
    }
    await sendAlerts({ pool, cfg, log });
  } finally {
    await lock.query('select pg_advisory_unlock($1)', [LOCK_ID]).catch(() => {});
    lock.release();
  }
}

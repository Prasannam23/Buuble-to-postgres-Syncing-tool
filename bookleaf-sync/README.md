# BookLeaf two-way sync (Bubble <-> Postgres)

Stack from the JD: Node.js worker, Next.js review UI, Postgres, n8n alerts, Anthropic API for advisory suggestions.
The mock Bubble service is NOT included: point the worker at yours.

## Run
```
cp .env.example .env          # set BUBBLE_API_URL (and ANTHROPIC_API_KEY if you want AI hints)
docker compose up --build
```
- Review UI: http://localhost:3000  (orders + /conflicts)
- n8n: http://localhost:5678 -> Import `n8n/conflict-alert.json`, paste your Slack webhook URL in the last node, **activate** the workflow.
- Worker only (no Docker): `cd sync && npm i && DATABASE_URL=... BUBBLE_API_URL=... npm start`
- Tests: `cd sync && node --test test/merge.test.js`

## Adapt to your mock Bubble API (3 places)
1. `.env` -> `BUBBLE_API_URL`, `BUBBLE_TYPE`, `BUBBLE_API_TOKEN`
2. `sync/src/mapping.js` -> field names + who owns each field (change owners at cutover)
3. `sync/src/bubble.js` -> only if your mock's response shape differs from Bubble's Data API
   (`{response:{results,remaining}}`, POST returns `{id}`, PATCH returns 204)

## How each problem is solved
| Problem | Where | How |
|---|---|---|
| Echo loop | `merge.js`, `sync_state` | We store the last agreed state (`base`) per order. After copying a change, both sides equal `base`, so the next cycle sees no change. A "source" stamp can be overwritten by the next edit; comparing to `base` can't. `orders.last_writer` is kept for audit. |
| Conflicts | `merge.js` | Three-way merge per field. Only one side changed -> copy it. Both changed -> field owner wins (logged as `auto_resolved`), no owner -> `sync_conflicts` review queue. |
| Version, not time | `schema.sql`, web PATCH, `engine.js` | `version` bumped by trigger. App edits and worker writes use `WHERE version = $expected`; 0 rows updated = real conflict, never overwritten blindly. |
| Review table + alert | `/conflicts`, `engine.js` -> n8n | Both values + base stored. Person picks one. Worker POSTs new conflicts to the n8n webhook (retried until it succeeds). |
| One clock | `schema.sql` | Only `now()` in Postgres is used. Bubble's "Modified Date" is never compared. |
| AI | `suggest/route.js` | Optional advisory recommendation on each conflict. A human still decides. |

## Try it
1. Start everything, wait for the first cycle: Bubble orders appear in Postgres.
2. Different fields: edit `status` in Bubble and `tracking_note` in the UI within one poll interval -> both sync, no conflict.
3. Same owned field: edit `status` in both -> Bubble wins, row appears as `auto_resolved` in "Recently closed".
4. Real conflict: edit `customer_name` in both -> appears in /conflicts, n8n alert fires. Resolve it, watch the winner propagate.
5. Stale edit: open the UI, change the row in Bubble, wait a cycle, press Save on the old page -> 409 reload.

## Known limits (be honest about these in the interview)
- Deletes are not synced (use a status like "Cancelled" instead).
- Polling + full scan each cycle: fine for hundreds/thousands of rows. Next step is Bubble webhooks/"Modified Date" filtering plus a nightly full scan.
- Worker is single-instance by design (advisory lock).
- No auth on the review UI. Add it before showing real data.

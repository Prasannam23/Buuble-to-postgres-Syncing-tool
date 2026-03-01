import { NextResponse } from 'next/server';
import { pool } from '../../../../../lib/db';

export async function POST(_req, { params }) {
  const key = process.env.ANTHROPIC_API_KEY;
  if (!key) return NextResponse.json({ error: 'Set ANTHROPIC_API_KEY to enable AI suggestions' }, { status: 501 });

  const { rows: [cf] } = await pool.query('select * from sync_conflicts where id=$1', [params.id]);
  if (!cf) return NextResponse.json({ error: 'not found' }, { status: 404 });
  const { rows: [order] } = await pool.query('select * from orders where id=$1', [cf.order_id]);

  const prompt = `A publishing company is migrating from an old no-code app (Bubble) to a new database.
The same order field was edited in both systems at about the same time.

Order: ${JSON.stringify(order)}
Field: ${cf.field}
Last agreed value: ${JSON.stringify(cf.base_value)}
New app (Postgres) value: ${JSON.stringify(cf.pg_value)}
Old app (Bubble) value: ${JSON.stringify(cf.bubble_value)}

Recommend which value a human reviewer should keep. Reply with ONLY JSON, no markdown:
{"recommendation":"postgres"|"bubble"|"unsure","reason":"one short sentence"}`;

  try {
    const res = await fetch('https://api.anthropic.com/v1/messages', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-api-key': key, 'anthropic-version': '2023-06-01' },
      body: JSON.stringify({
        model: process.env.ANTHROPIC_MODEL || 'claude-sonnet-5-5',
        max_tokens: 300,
        messages: [{ role: 'user', content: prompt }],
      }),
    });
    if (!res.ok) throw new Error(`Anthropic API ${res.status}`);
    const data = await res.json();
    const text = data.content.find((b) => b.type === 'text').text.replace(/```json|```/g, '').trim();
    const parsed = JSON.parse(text);
    if (!['postgres', 'bubble', 'unsure'].includes(parsed.recommendation)) throw new Error('bad AI output');
    const suggestion = { recommendation: parsed.recommendation, reason: String(parsed.reason).slice(0, 300) };
    await pool.query('update sync_conflicts set ai_suggestion=$1::jsonb where id=$2', [JSON.stringify(suggestion), cf.id]);
    return NextResponse.json(suggestion);
  } catch (e) {
    return NextResponse.json({ error: e.message }, { status: 502 });
  }
}

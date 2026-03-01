'use client';
import { useState } from 'react';
import { useRouter } from 'next/navigation';

export default function ConflictCard({ c }) {
  const router = useRouter();
  const [ai, setAi] = useState(c.ai_suggestion);
  const [err, setErr] = useState('');

  async function resolve(choice) {
    const res = await fetch(`/api/conflicts/${c.id}/resolve`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ choice }),
    });
    if (!res.ok) setErr((await res.json()).error || 'failed');
    router.refresh();
  }
  async function suggest() {
    setErr('');
    const res = await fetch(`/api/conflicts/${c.id}/suggest`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) setErr(data.error || 'failed'); else setAi(data);
  }

  return (
    <div className="card">
      <b>{c.order_id}</b> · field <code>{c.field}</code>
      <p className="muted">Last agreed value: {JSON.stringify(c.base_value)}</p>
      <table><tbody>
        <tr><td>Postgres (new app)</td><td><pre>{JSON.stringify(c.pg_value)}</pre></td>
          <td><button onClick={() => resolve('postgres')}>Keep this</button></td></tr>
        <tr><td>Bubble (old app)</td><td><pre>{JSON.stringify(c.bubble_value)}</pre></td>
          <td><button onClick={() => resolve('bubble')}>Keep this</button></td></tr>
      </tbody></table>
      <button onClick={suggest}>Ask AI for a suggestion</button>
      {ai && <p><b>AI suggests: {ai.recommendation}</b> — {ai.reason} <span className="muted">(advisory only)</span></p>}
      {err && <p style={{ color: '#c0392b' }}>{err}</p>}
    </div>
  );
}

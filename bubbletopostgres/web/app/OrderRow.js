'use client';
import { useState } from 'react';
import { useRouter } from 'next/navigation';

export default function OrderRow({ order }) {
  const router = useRouter();
  const [status, setStatus] = useState(order.status ?? '');
  const [note, setNote] = useState(order.tracking_note ?? '');
  const [msg, setMsg] = useState('');

  async function save() {
    setMsg('saving…');
    const res = await fetch(`/api/orders/${order.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expectedVersion: order.version, changes: { status, tracking_note: note } }),
    });
    if (res.status === 409) setMsg('Row changed meanwhile, reloading…');
    else if (!res.ok) setMsg('error');
    else setMsg('saved');
    router.refresh();
  }

  return (
    <tr>
      <td>{order.id}</td>
      <td>{order.customer_name}<br /><span className="muted">{order.book_title} × {order.quantity}</span></td>
      <td><input value={status} onChange={(e) => setStatus(e.target.value)} /></td>
      <td><input value={note} onChange={(e) => setNote(e.target.value)} /></td>
      <td>{order.version}<br /><span className="muted">{order.last_writer}</span></td>
      <td><button onClick={save}>Save</button><span className="muted">{msg}</span></td>
    </tr>
  );
}

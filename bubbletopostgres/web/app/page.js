import { pool } from '../lib/db';
import OrderRow from './OrderRow';
export const dynamic = 'force-dynamic';

export default async function Home() {
  const { rows } = await pool.query('select * from orders order by id');
  const { rows: [{ n }] } = await pool.query("select count(*)::int n from sync_conflicts where status='open'");
  const orders = rows.map((o) => ({
    id: o.id, customer_name: o.customer_name, book_title: o.book_title, quantity: o.quantity,
    status: o.status, tracking_note: o.tracking_note, version: o.version, last_writer: o.last_writer,
  }));
  return (
    <main>
      <h1>Orders (Postgres) {n > 0 && <a href="/conflicts" className="badge">{n} conflict{n > 1 ? 's' : ''}</a>}</h1>
      <table>
        <thead><tr><th>ID</th><th>Customer / Book</th><th>Status</th><th>Tracking note</th><th>v</th><th></th></tr></thead>
        <tbody>{orders.map((o) => <OrderRow key={`${o.id}-${o.version}`} order={o} />)}</tbody>
      </table>
    </main>
  );
}

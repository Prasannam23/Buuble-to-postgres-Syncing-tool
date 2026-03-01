import { NextResponse } from 'next/server';
import { resolveConflict } from '../../../../../lib/resolve';

export async function POST(req, { params }) {
  try {
    const { choice } = await req.json();
    await resolveConflict(Number(params.id), choice);
    return NextResponse.json({ ok: true });
  } catch (e) {
    return NextResponse.json({ error: e.message }, { status: e.status || 500 });
  }
}

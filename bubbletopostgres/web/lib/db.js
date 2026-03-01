import pg from 'pg';
const g = globalThis;
export const pool = g.__pgPool ?? (g.__pgPool = new pg.Pool({ connectionString: process.env.DATABASE_URL }));

import pg from 'pg';
import { cfg } from './config.js';
import { createBubbleClient } from './bubble.js';
import { runCycle } from './engine.js';

const stamp = () => new Date().toISOString();
const log = {
  info: (m) => console.log(`${stamp()} INFO  ${m}`),
  warn: (m) => console.warn(`${stamp()} WARN  ${m}`),
  error: (m) => console.error(`${stamp()} ERROR ${m}`),
};

const pool = new pg.Pool({ connectionString: cfg.databaseUrl });
const bubble = createBubbleClient({ baseUrl: cfg.bubbleUrl, token: cfg.bubbleToken, type: cfg.bubbleType });
const once = process.argv.includes('--once');

let stopping = false;
process.on('SIGTERM', () => (stopping = true));
process.on('SIGINT', () => (stopping = true));

log.info(`sync worker started (Bubble: ${cfg.bubbleUrl}/${cfg.bubbleType}, every ${cfg.pollMs}ms)`);
do {
  try {
    await runCycle({ pool, bubble, cfg, log });
  } catch (e) {
    log.error(`cycle failed: ${e.message}`);
  }
  if (once) break;
  await new Promise((r) => setTimeout(r, cfg.pollMs));
} while (!stopping);

await pool.end();

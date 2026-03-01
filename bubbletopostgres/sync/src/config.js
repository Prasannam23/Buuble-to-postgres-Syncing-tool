export const cfg = {
  databaseUrl: process.env.DATABASE_URL,
  bubbleUrl: (process.env.BUBBLE_API_URL || 'http://localhost:4000/api/1.1/obj').replace(/\/$/, ''),
  bubbleToken: process.env.BUBBLE_API_TOKEN || '',
  bubbleType: process.env.BUBBLE_TYPE || 'order',
  pollMs: Number(process.env.POLL_INTERVAL_MS || 5000),
  n8nWebhookUrl: process.env.N8N_WEBHOOK_URL || '',
  reviewUrl: process.env.REVIEW_URL || 'http://localhost:3000/conflicts',
};

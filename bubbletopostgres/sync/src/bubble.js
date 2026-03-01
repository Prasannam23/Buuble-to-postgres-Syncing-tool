

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function createBubbleClient({ baseUrl, token, type }) {
  const headers = { 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;

  async function req(method, path, body) {
    let lastErr;
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        const res = await fetch(`${baseUrl}${path}`, {
          method,
          headers,
          body: body ? JSON.stringify(body) : undefined,
        });
        if (res.status === 429 || res.status >= 500) throw new Error(`HTTP ${res.status}`);
        if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}: ${await res.text()}`), { fatal: true });
        const text = await res.text();
        return text ? JSON.parse(text) : null;
      } catch (e) {
        if (e.fatal) throw e;
        lastErr = e;
        await sleep(300 * 2 ** attempt);
      }
    }
    throw lastErr;
  }

  return {
    async listAll() {
      const out = [];
      let cursor = 0;
      for (;;) {
        const r = await req('GET', `/${type}?cursor=${cursor}&limit=100`);
        const results = r?.response?.results ?? [];
        out.push(...results);
        if (!results.length || !r.response.remaining) break;
        cursor += results.length;
      }
      return out;
    },
    async create(fields) {
      const r = await req('POST', `/${type}`, fields);
      return r.id;
    },
    async update(id, fields) {
      await req('PATCH', `/${type}/${id}`, fields);
    },
  };
}

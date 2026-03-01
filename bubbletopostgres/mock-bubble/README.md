# mock-bubble

A small stand-in for the **Bubble Data API (v1.1)**, so the TiffinDesk sync tool can be built and tested
without a paid Bubble plan. When you get a real Bubble app with the Data API turned on, you change two
settings (base URL and token) and nothing else.

Data: 50 customers and 200 orders (all fake), loaded from `seed/*.csv` on first start.

## Run it

```bash
pip install -r requirements.txt
BUBBLE_API_TOKEN=dev-token uvicorn mock_bubble.app:create_app --factory --port 8000
# or with Docker:  docker build -t mock-bubble . && docker run -p 8000:8000 -e BUBBLE_API_TOKEN=dev-token mock-bubble
pytest            # 30 tests
```

```bash
curl -H "Authorization: Bearer dev-token" \
  "http://localhost:8000/version-test/api/1.1/obj/order?limit=2"
```

## What it copies from Bubble (from Bubble's own docs)

- URL: `/api/1.1/obj/<type>` and `/version-test/api/1.1/obj/<type>`; type names are lowercase, no spaces
- Auth: `Authorization: Bearer <token>`
- List: `constraints` (JSON array of `key` / `constraint_type` / `value`), `cursor`, `limit`,
  `sort_field`, `descending`, `additional_sort_fields`
- Response: `{"response": {"cursor", "results", "count", "remaining"}}`
- `cursor` is an **offset**, so rows shift if data changes while you page (the mock does this too, on purpose)
- Page size is 100
- Built-in fields: `_id`, `Created Date`, `Modified Date` (ISO 8601 with ms and `Z`)
- Create: `POST` returns `{"status": "success", "id": ...}`. Modify: `PATCH` (only the fields you send).
  Bulk create: `POST .../bulk` with one JSON object per line, max 1000, each line succeeds or fails alone
- Deleted rows simply stop appearing. Nothing tells you they were deleted

## What is a best guess (check against a real Bubble app before you rely on it)

| Area | What the mock does | Why it is a guess |
|---|---|---|
| Max `limit` | Caps at 100 | Docs only say the default is 100; forum posts say 100 is the max |
| Error body | `{"statusCode": 400, "body": {"status": "INVALID_DATA", "message": ...}}` | Docs name `INVALID_DATA` but I could not see every error body |
| PATCH status | 204 (change with `MOCK_PATCH_STATUS`) | The docs page I read says 201, my understanding is 204. Treat any 2xx as success in your client |
| PUT / DELETE | PUT replaces all fields (204), DELETE returns 204 | Not on the doc pages I could read |
| Constraint types | equals, not equal, is_empty/is_not_empty, text contains, not text contains, greater than, less than, in, not in | The docs page only shows two; the rest are from memory. No geographic_search, no list-field types |
| Case rules | `equals` is case-sensitive, `text contains` is not | Not documented |
| Default order | Order of creation | Not documented |
| Field keys | Your field names exactly as in the schema (`order_code`) | Docs examples show display names with spaces; check what your real app returns |
| Unknown fields on create | 400 | Not documented |
| Rate limits, privacy rules, `Created By` | Not simulated | Out of scope |

## Not Bubble (test helpers)

- `GET /_mock/stats`: row counts
- `POST /_mock/reset`: put the seed data back
- `MOCK_WEBHOOK_URL` / `MOCK_WEBHOOK_SECRET`: on create, modify or delete the mock POSTs
  `{event, type, id, sent_at, thing}` and signs it with an HMAC-SHA256 header `X-Mock-Signature: sha256=...`.
  In real Bubble you would build this with a backend workflow that calls your n8n webhook.

## Be honest about it

In the README of the main project and in the interview, say that the sync tool was developed against a
mock of the Bubble Data API that follows Bubble's documentation, and say what you verified against a real app.

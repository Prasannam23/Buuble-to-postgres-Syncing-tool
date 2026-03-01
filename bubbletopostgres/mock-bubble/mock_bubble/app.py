"""Mock of the Bubble Data API (v1.1) for the TiffinDesk app.

Written against Bubble's public docs for the Data API:
  - base path   /api/1.1/obj/<typename>   (also /version-test/api/1.1/obj/...)
  - auth        Authorization: Bearer <token>
  - list        GET  with constraints, cursor, limit, sort_field, descending,
                additional_sort_fields -> {"response": {cursor, results, count, remaining}}
  - cursor is an OFFSET, limit defaults to 100 and is capped at 100
  - built-in fields: _id, "Created Date", "Modified Date" (ISO 8601, ms, Z)
  - empty fields are left out of responses
  - create 201 {"status": "success", "id": ...}, modify/replace/delete 204

Anything under /_mock/ is NOT part of Bubble. It only exists to help test.
Things that are best-effort (not confirmed by the docs) are listed in README.md.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import logging
import os
import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

log = logging.getLogger("mock_bubble")

# Data types are exposed by lowercase name with no spaces, like Bubble does.
SCHEMA: dict[str, dict[str, str]] = {
    "customer": {"name": "text", "email": "text", "phone": "text", "city": "text"},
    "order": {
        "order_code": "text",
        "customer": "ref:customer",
        "item": "text",
        "quantity": "number",
        "amount": "number",
        "status": "text",
        "order_date": "date",
    },
}
BUILTIN = {"_id": "text", "Created Date": "date", "Modified Date": "date"}
MAX_LIMIT = 100
MAX_BULK = 1000


class BubbleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


# ---------- small helpers ----------

def now_dt() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_iso(s: Any) -> datetime:
    try:
        if isinstance(s, (int, float)) and not isinstance(s, bool):
            return datetime.fromtimestamp(s / 1000, tz=timezone.utc)
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        raise BubbleError(400, "INVALID_DATA", f"Could not read '{s}' as a date")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def make_id(dt: datetime) -> str:
    # Bubble ids look like 1700000000000x123456789012345678
    return f"{int(dt.timestamp() * 1000)}x{random.randint(10**17, 10**18 - 1)}"


def truthy(v: Any) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "yes")


# ---------- storage ----------

class Store:
    def __init__(self, data_file: str):
        self.lock = threading.RLock()
        self.data_file = Path(data_file)
        self.things: dict[str, dict[str, dict]] = {t: {} for t in SCHEMA}

    def save(self) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.data_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.things))
        os.replace(tmp, self.data_file)

    def load(self) -> bool:
        if not self.data_file.exists():
            return False
        self.things = json.loads(self.data_file.read_text())
        for t in SCHEMA:
            self.things.setdefault(t, {})
        return True


def coerce(store: Store, typ: str, field: str, value: Any) -> Any:
    ftype = SCHEMA[typ][field]
    if value is None or value == "":
        return None  # empty values are not stored, like Bubble
    if ftype == "text":
        if not isinstance(value, str):
            raise BubbleError(400, "INVALID_DATA", f"Field '{field}' must be text")
        return value
    if ftype == "number":
        if isinstance(value, bool):
            raise BubbleError(400, "INVALID_DATA", f"Field '{field}' must be a number")
        try:
            num = float(value)
        except (TypeError, ValueError):
            raise BubbleError(400, "INVALID_DATA", f"Field '{field}' must be a number")
        return int(num) if num.is_integer() else num
    if ftype == "date":
        return iso(parse_iso(value))
    if ftype.startswith("ref:"):
        target = ftype[4:]
        if not isinstance(value, str) or value not in store.things[target]:
            raise BubbleError(400, "INVALID_DATA", f"Field '{field}' must be the id of an existing {target}")
        return value
    raise BubbleError(400, "INVALID_DATA", f"Unsupported field '{field}'")


def validate_body(store: Store, typ: str, body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise BubbleError(400, "INVALID_DATA", "Body must be a JSON object")
    out: dict[str, Any] = {}
    for key, value in body.items():
        if key not in SCHEMA[typ]:
            raise BubbleError(400, "INVALID_DATA", f"Unrecognized field '{key}'")
        v = coerce(store, typ, key, value)
        if v is not None:
            out[key] = v
    return out


def render(thing: dict) -> dict:
    out = {"Created Date": thing["Created Date"], "Modified Date": thing["Modified Date"]}
    out.update({k: v for k, v in thing.items() if k not in BUILTIN})
    out["_id"] = thing["_id"]
    return out


# ---------- search: constraints + sorting ----------

def field_type(typ: str, key: str) -> str:
    if key in BUILTIN:
        return BUILTIN[key]
    if key in SCHEMA[typ]:
        return SCHEMA[typ][key].split(":")[0]
    raise BubbleError(400, "INVALID_DATA", f"Unknown field '{key}' for type '{typ}'")


def to_compare(ftype: str, v: Any) -> Any:
    if v is None:
        return None
    if ftype == "number":
        return float(v)
    if ftype == "date":
        return parse_iso(v)
    return v


def parse_json_param(raw: str | None, name: str) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise BubbleError(400, "INVALID_DATA", f"'{name}' is not valid JSON")


def matches(thing: dict, typ: str, c: Any) -> bool:
    if not isinstance(c, dict) or "key" not in c or "constraint_type" not in c:
        raise BubbleError(400, "INVALID_DATA", "Each constraint needs 'key' and 'constraint_type'")
    key, ctype = c["key"], c["constraint_type"]
    ft = field_type(typ, key)
    have = to_compare(ft, thing.get(key))
    if ctype in ("is_empty", "empty"):
        return have is None
    if ctype in ("is_not_empty", "not empty"):
        return have is not None
    if "value" not in c:
        raise BubbleError(400, "INVALID_DATA", f"Constraint '{ctype}' needs a 'value'")

    def conv(x: Any) -> Any:
        try:
            return to_compare(ft, x if ft in ("number", "date") else str(x))
        except ValueError:
            raise BubbleError(400, "INVALID_DATA", f"Bad value for '{key}'")

    if ctype in ("in", "not in"):
        if not isinstance(c["value"], list):
            raise BubbleError(400, "INVALID_DATA", f"Constraint '{ctype}' needs a list")
        hit = have is not None and have in [conv(x) for x in c["value"]]
        return hit if ctype == "in" else not hit
    want = conv(c["value"])
    if ctype == "equals":
        return have is not None and have == want
    if ctype == "not equal":
        return have != want
    if ctype in ("text contains", "not text contains"):
        if ft != "text":
            raise BubbleError(400, "INVALID_DATA", f"'{ctype}' only works on text fields")
        hit = have is not None and str(want).lower() in have.lower()
        return hit if ctype == "text contains" else not hit
    if ctype == "greater than":
        return have is not None and have > want
    if ctype == "less than":
        return have is not None and have < want
    raise BubbleError(400, "INVALID_DATA", f"Unsupported constraint_type '{ctype}'")


def sort_key(typ: str, field: str):
    ft = field_type(typ, field)

    def k(thing: dict):
        v = to_compare(ft, thing.get(field))
        return (v is not None, v if v is not None else 0)

    return k


# ---------- the app ----------

def seed(store: Store, seed_dir: str) -> None:
    # Seed rows get timestamps in the past (1 ms apart), so anything created or
    # edited after startup is always newer than the seeded data.
    base = datetime.fromtimestamp(now_dt().timestamp() - 600, tz=timezone.utc)
    step = 0
    by_email: dict[str, str] = {}
    with open(Path(seed_dir) / "customers.csv", newline="") as f:
        for row in csv.DictReader(f):
            created = datetime.fromtimestamp(base.timestamp() + step / 1000, tz=timezone.utc)
            step += 1
            tid = make_id(created)
            store.things["customer"][tid] = {
                "_id": tid, "Created Date": iso(created), "Modified Date": iso(created),
                **{k: v for k, v in row.items() if v},
            }
            by_email[row["email"]] = tid
    with open(Path(seed_dir) / "orders.csv", newline="") as f:
        for row in csv.DictReader(f):
            created = datetime.fromtimestamp(base.timestamp() + step / 1000, tz=timezone.utc)
            step += 1
            tid = make_id(created)
            thing = {
                "_id": tid, "Created Date": iso(created), "Modified Date": iso(created),
                "order_code": row["order_code"],
                "customer": by_email[row["customer_email"]],
                "item": row["item"],
                "quantity": int(row["quantity"]),
                "amount": int(row["amount"]),
                "status": row["status"],
                "order_date": iso(parse_iso(row["order_date"] + "T00:00:00.000Z")),
            }
            store.things["order"][tid] = thing
    store.save()


def create_app(
    token: str | None = None,
    data_file: str | None = None,
    seed_dir: str | None = None,
    webhook_url: str | None = None,
    webhook_secret: str | None = None,
    patch_status: int | None = None,
) -> FastAPI:
    token = token or os.getenv("BUBBLE_API_TOKEN", "dev-token")
    data_file = data_file or os.getenv("DATA_FILE", "./data/store.json")
    seed_dir = seed_dir or os.getenv("SEED_DIR", "./seed")
    webhook_url = webhook_url if webhook_url is not None else os.getenv("MOCK_WEBHOOK_URL", "")
    webhook_secret = webhook_secret if webhook_secret is not None else os.getenv("MOCK_WEBHOOK_SECRET", "")
    patch_status = patch_status or int(os.getenv("MOCK_PATCH_STATUS", "204"))

    store = Store(data_file)
    if not store.load():
        seed(store, seed_dir)

    app = FastAPI(title="Mock Bubble Data API", docs_url=None, redoc_url=None)

    @app.exception_handler(BubbleError)
    async def bubble_error(_: Request, exc: BubbleError):
        return JSONResponse(
            status_code=exc.status,
            content={"statusCode": exc.status, "body": {"status": exc.code, "message": exc.message}},
        )

    def authorize(request: Request) -> None:
        header = request.headers.get("authorization", "")
        if header != f"Bearer {token}":
            raise BubbleError(401, "NOT_AUTHORIZED", "Missing or invalid bearer token")

    def check_type(typ: str) -> None:
        if typ not in SCHEMA:
            raise BubbleError(404, "NOT_FOUND", f"Data type '{typ}' not found or not exposed by the Data API")

    def find(typ: str, tid: str) -> dict:
        thing = store.things[typ].get(tid)
        if thing is None:
            raise BubbleError(404, "NOT_FOUND", f"Could not find {typ} with ID {tid}")
        return thing

    def emit(event: str, typ: str, tid: str, thing: dict | None) -> None:
        if not webhook_url:
            return
        payload = {"event": event, "type": typ, "id": tid, "sent_at": iso(now_dt()),
                   "thing": render(thing) if thing else None}
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if webhook_secret:
            headers["X-Mock-Signature"] = "sha256=" + hmac.new(webhook_secret.encode(), body, hashlib.sha256).hexdigest()

        def send() -> None:
            try:
                httpx.post(webhook_url, content=body, headers=headers, timeout=5)
            except Exception as exc:  # a failed webhook must never break the API
                log.warning("webhook failed: %s", exc)

        threading.Thread(target=send, daemon=True).start()

    def new_thing(typ: str, fields: dict) -> dict:
        created = now_dt()
        tid = make_id(created)
        thing = {"_id": tid, "Created Date": iso(created), "Modified Date": iso(created), **fields}
        store.things[typ][tid] = thing
        return thing

    async def read_json(request: Request) -> Any:
        try:
            return json.loads((await request.body()) or b"{}")
        except json.JSONDecodeError:
            raise BubbleError(400, "INVALID_DATA", "Could not parse body as JSON")

    router = APIRouter(prefix="/api/1.1/obj")

    @router.get("/{typ}")
    def list_things(typ: str, request: Request):
        authorize(request)
        check_type(typ)
        qp = request.query_params
        try:
            cursor = int(qp.get("cursor", 0))
            limit = int(qp.get("limit", MAX_LIMIT))
        except ValueError:
            raise BubbleError(400, "INVALID_DATA", "cursor and limit must be integers")
        if cursor < 0 or limit < 1:
            raise BubbleError(400, "INVALID_DATA", "cursor must be >= 0 and limit >= 1")
        limit = min(limit, MAX_LIMIT)

        constraints = parse_json_param(qp.get("constraints"), "constraints") or []
        if not isinstance(constraints, list):
            raise BubbleError(400, "INVALID_DATA", "'constraints' must be a JSON array")
        extra = parse_json_param(qp.get("additional_sort_fields"), "additional_sort_fields") or []
        if not isinstance(extra, list):
            raise BubbleError(400, "INVALID_DATA", "'additional_sort_fields' must be a JSON array")

        with store.lock:
            items = [t for t in store.things[typ].values() if all(matches(t, typ, c) for c in constraints)]
            specs: list[tuple[str, bool]] = []
            if qp.get("sort_field"):
                specs.append((qp["sort_field"], truthy(qp.get("descending", "false"))))
            for e in extra:
                if not isinstance(e, dict) or "sort_field" not in e:
                    raise BubbleError(400, "INVALID_DATA", "Each additional sort needs 'sort_field'")
                specs.append((e["sort_field"], truthy(e.get("descending", False))))
            for field, desc in reversed(specs):  # stable sorts, last key first
                items.sort(key=sort_key(typ, field), reverse=desc)
            total = len(items)
            page = items[cursor:cursor + limit]
            result = [render(t) for t in page]
        return {"response": {"cursor": cursor, "results": result, "count": len(result),
                             "remaining": max(0, total - cursor - len(result))}}

    @router.post("/{typ}/bulk")
    async def bulk_create(typ: str, request: Request):
        authorize(request)
        check_type(typ)
        lines = [ln for ln in (await request.body()).decode("utf-8", "replace").splitlines() if ln.strip()]
        if len(lines) > MAX_BULK:
            raise BubbleError(400, "INVALID_DATA", f"Bulk create is limited to {MAX_BULK} records")
        out = []
        with store.lock:
            for ln in lines:
                try:
                    try:
                        body = json.loads(ln)
                    except json.JSONDecodeError as exc:
                        raise BubbleError(400, "INVALID_DATA", f"Could not parse as JSON: {exc.msg}")
                    thing = new_thing(typ, validate_body(store, typ, body))
                    out.append(json.dumps({"status": "success", "id": thing["_id"]}))
                    emit("created", typ, thing["_id"], thing)
                except BubbleError as exc:
                    out.append(json.dumps({"status": "error", "message": exc.message}))
            store.save()
        return PlainTextResponse("\n".join(out))

    @router.post("/{typ}")
    async def create(typ: str, request: Request):
        authorize(request)
        check_type(typ)
        body = await read_json(request)
        with store.lock:
            thing = new_thing(typ, validate_body(store, typ, body))
            store.save()
        emit("created", typ, thing["_id"], thing)
        return JSONResponse(status_code=201, content={"status": "success", "id": thing["_id"]})

    @router.get("/{typ}/{tid}")
    def get_one(typ: str, tid: str, request: Request):
        authorize(request)
        check_type(typ)
        with store.lock:
            return {"response": render(find(typ, tid))}

    @router.patch("/{typ}/{tid}")
    async def modify(typ: str, tid: str, request: Request):
        authorize(request)
        check_type(typ)
        body = await read_json(request)
        with store.lock:
            thing = find(typ, tid)
            if not isinstance(body, dict):
                raise BubbleError(400, "INVALID_DATA", "Body must be a JSON object")
            for key, value in body.items():  # a sent empty value clears the field
                if key not in SCHEMA[typ]:
                    raise BubbleError(400, "INVALID_DATA", f"Unrecognized field '{key}'")
                v = coerce(store, typ, key, value)
                if v is None:
                    thing.pop(key, None)
                else:
                    thing[key] = v
            thing["Modified Date"] = iso(now_dt())
            store.save()
        emit("modified", typ, tid, thing)
        return Response(status_code=patch_status)

    @router.put("/{typ}/{tid}")
    async def replace(typ: str, tid: str, request: Request):
        authorize(request)
        check_type(typ)
        body = await read_json(request)
        with store.lock:
            thing = find(typ, tid)
            fields = validate_body(store, typ, body)
            for key in list(thing):
                if key not in BUILTIN:
                    del thing[key]
            thing.update(fields)
            thing["Modified Date"] = iso(now_dt())
            store.save()
        emit("modified", typ, tid, thing)
        return Response(status_code=204)

    @router.delete("/{typ}/{tid}")
    def delete(typ: str, tid: str, request: Request):
        authorize(request)
        check_type(typ)
        with store.lock:
            find(typ, tid)
            del store.things[typ][tid]
            store.save()
        emit("deleted", typ, tid, None)
        return Response(status_code=204)

    # Bubble serves the same API under /version-test/ (development) and live.
    app.include_router(router)
    app.include_router(router, prefix="/version-test")

    # ---- NOT part of Bubble: test helpers ----
    @app.get("/_mock/stats")
    def stats(request: Request):
        authorize(request)
        with store.lock:
            return {t: len(v) for t, v in store.things.items()}

    @app.post("/_mock/reset")
    def reset(request: Request):
        authorize(request)
        with store.lock:
            store.things = {t: {} for t in SCHEMA}
            seed(store, seed_dir)
        return {"status": "reset", **{t: len(v) for t, v in store.things.items()}}

    return app

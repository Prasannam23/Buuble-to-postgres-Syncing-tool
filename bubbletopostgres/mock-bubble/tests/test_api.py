import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mock_bubble.app import create_app

SEED = str(Path(__file__).resolve().parent.parent / "seed")
AUTH = {"Authorization": "Bearer test-token"}
BASE = "/api/1.1/obj"


@pytest.fixture()
def client(tmp_path):
    app = create_app(token="test-token", data_file=str(tmp_path / "s.json"), seed_dir=SEED)
    return TestClient(app)


def listing(client, typ="order", **params):
    r = client.get(f"{BASE}/{typ}", params=params, headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()["response"]


# ---------- auth and routing ----------

def test_requires_bearer_token(client):
    assert client.get(f"{BASE}/order").status_code == 401
    assert client.get(f"{BASE}/order", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_error_body_shape(client):
    r = client.get(f"{BASE}/order")
    assert r.json() == {"statusCode": 401, "body": {"status": "NOT_AUTHORIZED", "message": r.json()["body"]["message"]}}


def test_version_test_prefix_works(client):
    assert client.get("/version-test/api/1.1/obj/order", headers=AUTH).status_code == 200


def test_unknown_type_is_404(client):
    assert client.get(f"{BASE}/book", headers=AUTH).status_code == 404


# ---------- pagination (the thing that bites you) ----------

def test_first_page_is_100_with_remaining(client):
    r = listing(client)
    assert (r["cursor"], r["count"], r["remaining"], len(r["results"])) == (0, 100, 100, 100)


def test_cursor_is_an_offset(client):
    r = listing(client, cursor=100)
    assert (r["cursor"], r["count"], r["remaining"]) == (100, 100, 0)
    r = listing(client, cursor=150)
    assert (r["count"], r["remaining"]) == (50, 0)


def test_limit_is_capped_at_100(client):
    assert listing(client, limit=500)["count"] == 100


def test_small_limit_and_past_the_end(client):
    r = listing(client, limit=30, cursor=190)
    assert (r["count"], r["remaining"]) == (10, 0)
    r = listing(client, cursor=5000)
    assert (r["count"], r["remaining"], r["results"]) == (0, 0, [])


def test_bad_cursor_or_limit_is_400(client):
    for params in ({"cursor": "x"}, {"limit": 0}, {"cursor": -1}):
        assert client.get(f"{BASE}/order", params=params, headers=AUTH).status_code == 400


def test_paging_through_everything_gets_all_rows_once(client):
    seen, cursor = [], 0
    while True:
        r = listing(client, cursor=cursor)
        seen += [t["_id"] for t in r["results"]]
        if r["remaining"] == 0:
            break
        cursor += r["count"]
    assert len(seen) == 200 and len(set(seen)) == 200


def test_offset_paging_duplicates_rows_when_data_changes_mid_read(client):
    """The bug that the sync tool has to survive: newest-first paging while orders arrive."""
    sort = {"sort_field": "Created Date", "descending": "true"}
    page1 = listing(client, **sort)["results"]
    client.post(f"{BASE}/order", json={"order_code": "ORD-NEW", "item": "Masala Dosa"}, headers=AUTH)
    page2 = listing(client, cursor=100, **sort)["results"]
    assert page1[-1]["_id"] == page2[0]["_id"]  # same row seen twice


# ---------- shape of a thing ----------

def test_thing_has_builtin_fields_and_iso_dates(client):
    t = listing(client, limit=1)["results"][0]
    assert {"_id", "Created Date", "Modified Date", "order_code", "status"} <= set(t)
    assert t["Created Date"].endswith("Z") and len(t["Created Date"]) == 24
    assert "x" in t["_id"]
    cust = client.get(f"{BASE}/customer/{t['customer']}", headers=AUTH).json()["response"]
    assert cust["email"].endswith("@example.com")  # references hold the other thing's _id


def test_empty_fields_are_omitted(client):
    tid = client.post(f"{BASE}/order", json={"order_code": "ORD-X"}, headers=AUTH).json()["id"]
    t = client.get(f"{BASE}/order/{tid}", headers=AUTH).json()["response"]
    assert "status" not in t and "amount" not in t and t["order_code"] == "ORD-X"


# ---------- constraints ----------

def cons(client, constraints, **extra):
    return listing(client, constraints=json.dumps(constraints), **extra)


def test_equals_and_and_semantics(client):
    all_delivered = cons(client, [{"key": "status", "constraint_type": "equals", "value": "Delivered"}])
    assert all_delivered["count"] > 0 and all(t["status"] == "Delivered" for t in all_delivered["results"][:100])
    both = cons(client, [
        {"key": "status", "constraint_type": "equals", "value": "Delivered"},
        {"key": "amount", "constraint_type": "greater than", "value": "200"},
    ])
    assert all(t["status"] == "Delivered" and t["amount"] > 200 for t in both["results"])


def test_text_contains_is_case_insensitive(client):
    r = cons(client, [{"key": "item", "constraint_type": "text contains", "value": "THALI"}])
    assert r["count"] > 0 and all("thali" in t["item"].lower() for t in r["results"])


def test_in_and_not_equal(client):
    r = cons(client, [{"key": "status", "constraint_type": "in", "value": ["Placed", "Cancelled"]}], limit=100)
    assert all(t["status"] in ("Placed", "Cancelled") for t in r["results"])
    r = cons(client, [{"key": "status", "constraint_type": "not equal", "value": "Delivered"}])
    assert all(t["status"] != "Delivered" for t in r["results"])


def test_modified_date_constraint_for_incremental_sync(client):
    # checkpoint = newest Modified Date seen so far, like a real sync would keep
    t0 = listing(client, limit=1, sort_field="Modified Date", descending="true")["results"][0]["Modified Date"]
    time.sleep(0.01)
    tid = listing(client, limit=1)["results"][0]["_id"]
    assert client.patch(f"{BASE}/order/{tid}", json={"status": "Delivered"}, headers=AUTH).status_code == 204
    r = cons(client, [{"key": "Modified Date", "constraint_type": "greater than", "value": t0}])
    assert [t["_id"] for t in r["results"]] == [tid]


def test_is_empty(client):
    client.post(f"{BASE}/order", json={"order_code": "ORD-E"}, headers=AUTH)
    r = cons(client, [{"key": "status", "constraint_type": "is_empty"}])
    assert r["count"] == 1 and r["results"][0]["order_code"] == "ORD-E"


def test_bad_constraints_are_400(client):
    for c in ([{"key": "nope", "constraint_type": "equals", "value": "x"}],
              [{"key": "status", "constraint_type": "weird", "value": "x"}],
              [{"key": "amount", "constraint_type": "greater than", "value": "abc"}],
              [{"key": "status"}]):
        r = client.get(f"{BASE}/order", params={"constraints": json.dumps(c)}, headers=AUTH)
        assert r.status_code == 400, c
    assert client.get(f"{BASE}/order", params={"constraints": "{bad"}, headers=AUTH).status_code == 400


# ---------- sorting ----------

def test_sort_descending_and_additional_sort(client):
    r = listing(client, sort_field="amount", descending="true", limit=100)
    amounts = [t["amount"] for t in r["results"]]
    assert amounts == sorted(amounts, reverse=True)
    r = listing(client, sort_field="status", additional_sort_fields=json.dumps([{"sort_field": "amount", "descending": "true"}]))
    rows = r["results"]
    for a, b in zip(rows, rows[1:]):
        assert (a["status"], -a["amount"]) <= (b["status"], -b["amount"])


# ---------- create / modify / replace / delete ----------

def test_create_returns_201_and_id(client):
    r = client.post(f"{BASE}/order", json={"order_code": "ORD-9", "quantity": 2, "amount": "180", "status": "Placed",
                                            "order_date": "2026-12-01T00:00:00.000Z"}, headers=AUTH)
    assert r.status_code == 201 and r.json()["status"] == "success"
    t = client.get(f"{BASE}/order/{r.json()['id']}", headers=AUTH).json()["response"]
    assert t["amount"] == 180 and t["quantity"] == 2


def test_create_validation(client):
    for body in ({"quantity": "many"}, {"nope": 1}, {"customer": "not-an-id"}, {"order_date": "yesterday"}, {"status": 5}):
        assert client.post(f"{BASE}/order", json=body, headers=AUTH).status_code == 400, body
    assert client.post(f"{BASE}/order", content="{oops", headers=AUTH).status_code == 400


def test_patch_updates_modified_date_only(client):
    t = listing(client, limit=1)["results"][0]
    time.sleep(0.01)
    assert client.patch(f"{BASE}/order/{t['_id']}", json={"status": "Cancelled"}, headers=AUTH).status_code == 204
    t2 = client.get(f"{BASE}/order/{t['_id']}", headers=AUTH).json()["response"]
    assert t2["status"] == "Cancelled"
    assert t2["Created Date"] == t["Created Date"] and t2["Modified Date"] > t["Modified Date"]
    assert t2["item"] == t["item"]  # untouched


def test_put_replaces_everything(client):
    t = listing(client, limit=1)["results"][0]
    assert client.put(f"{BASE}/order/{t['_id']}", json={"order_code": "ONLY"}, headers=AUTH).status_code == 204
    t2 = client.get(f"{BASE}/order/{t['_id']}", headers=AUTH).json()["response"]
    assert "status" not in t2 and "item" not in t2 and t2["order_code"] == "ONLY"


def test_delete_is_silent_to_list_consumers(client):
    t = listing(client, limit=1)["results"][0]
    assert client.delete(f"{BASE}/order/{t['_id']}", headers=AUTH).status_code == 204
    assert client.get(f"{BASE}/order/{t['_id']}", headers=AUTH).status_code == 404
    r = listing(client)
    assert r["count"] + r["remaining"] == 199
    assert t["_id"] not in [x["_id"] for x in r["results"]]  # nothing tells you it was deleted
    assert client.delete(f"{BASE}/order/{t['_id']}", headers=AUTH).status_code == 404


def test_bulk_create_reports_each_line(client):
    body = '{"order_code": "B-1", "quantity": 1}\n{"order_code": "B-2", "quantity": "x"}\nnot json\n{"order_code": "B-3"}'
    r = client.post(f"{BASE}/order/bulk", content=body, headers={**AUTH, "Content-Type": "text/plain"})
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert [x["status"] for x in lines] == ["success", "error", "error", "success"]
    assert client.get(f"{BASE}/order", params={"limit": 1, "constraints": json.dumps(
        [{"key": "order_code", "constraint_type": "text contains", "value": "B-"}])}, headers=AUTH).json()["response"]["count"] == 1


def test_bulk_limit(client):
    body = "\n".join('{"order_code": "x"}' for _ in range(1001))
    assert client.post(f"{BASE}/order/bulk", content=body, headers=AUTH).status_code == 400


# ---------- persistence and helpers ----------

def test_data_survives_restart(tmp_path):
    kw = dict(token="test-token", data_file=str(tmp_path / "s.json"), seed_dir=SEED)
    c1 = TestClient(create_app(**kw))
    c1.post(f"{BASE}/order", json={"order_code": "KEEP"}, headers=AUTH)
    c2 = TestClient(create_app(**kw))
    assert c2.get("/_mock/stats", headers=AUTH).json() == {"customer": 50, "order": 201}


def test_reset_restores_seed(client):
    client.post(f"{BASE}/order", json={"order_code": "TMP"}, headers=AUTH)
    assert client.post("/_mock/reset", headers=AUTH).json()["order"] == 200


# ---------- webhook ----------

def test_webhook_is_signed_and_sent_on_change(tmp_path):
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((self.headers.get("X-Mock-Signature"), body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    app = create_app(token="test-token", data_file=str(tmp_path / "s.json"), seed_dir=SEED,
                     webhook_url=f"http://127.0.0.1:{srv.server_port}/hook", webhook_secret="s3cret")
    c = TestClient(app)
    tid = listing(c, limit=1)["results"][0]["_id"]
    c.patch(f"{BASE}/order/{tid}", json={"status": "Delivered"}, headers=AUTH)
    for _ in range(50):
        if got:
            break
        time.sleep(0.05)
    srv.shutdown()
    sig, body = got[0]
    assert sig == "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    payload = json.loads(body)
    assert payload["event"] == "modified" and payload["id"] == tid and payload["thing"]["status"] == "Delivered"

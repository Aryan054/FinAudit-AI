from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.routes import documents as docs_route
from app.services.redis_service import RedisService, set_redis_client


def test_upload_strips_nul_bytes_and_truncates_long_filename(client, auth_headers):
    long_name = ("very_long_vendor_invoice_name_" * 12) + ".txt"
    payload = (
        b"Vendor: Delta Cloud\x00 Ltd\n"
        b"GSTIN: 29AABCD1234E1Z5\n"
        b"Invoice Number: DLT-101\n"
        b"Subtotal: 1000\x00\nTotal Tax: 180\nGrand Total: 1180\nConfidence: 0.94\n"
    )
    resp = client.post(
        "/api/v1/documents/batch-upload",
        files=[("files", (long_name, payload, "text/plain"))],
        headers={**auth_headers, "Idempotency-Key": "resilience-nul-long-name"},
    )
    assert resp.status_code == 202
    data = resp.json()
    assert len(data["documents"]) == 1
    assert len(data["documents"][0]["filename"]) <= 200
    assert data["documents"][0]["filename"].endswith(".txt")

    docs = client.get("/api/v1/documents", headers=auth_headers).json()
    assert len(docs) == 1
    assert "\x00" not in (docs[0]["raw_text"] or "")


def test_upload_survives_redis_connection_errors(client, auth_headers):
    class BrokenRedis:
        def pipeline(self, transaction=True):
            raise RedisConnectionError("Simulated Redis drop")

        def get(self, *_args, **_kwargs):
            raise RedisConnectionError("Simulated Redis drop")

        def set(self, *_args, **_kwargs):
            raise RedisConnectionError("Simulated Redis drop")

        def delete(self, *_args, **_kwargs):
            raise RedisConnectionError("Simulated Redis drop")

    set_redis_client(BrokenRedis())  # type: ignore[arg-type]
    try:
        resp = client.post(
            "/api/v1/documents/batch-upload",
            files=[
                (
                    "files",
                    (
                        "clean.txt",
                        b"Vendor: Alpha\nGSTIN: 29AABCA1234F1Z5\nInvoice Number: A-1\nSubtotal: 100\nTotal Tax: 18\nGrand Total: 118\n",
                        "text/plain",
                    ),
                )
            ],
            headers={**auth_headers, "Idempotency-Key": "resilience-redis-drop"},
        )
        assert resp.status_code == 202
    finally:
        set_redis_client(None)


def test_upload_falls_back_when_celery_delay_fails(client, auth_headers, monkeypatch):
    def _broken_delay(*_args, **_kwargs):
        raise RuntimeError("Broker unavailable")

    monkeypatch.setattr(docs_route.process_document_task, "delay", _broken_delay)

    resp = client.post(
        "/api/v1/documents/batch-upload",
        files=[
            (
                "files",
                (
                    "fallback.txt",
                    b"Vendor: Beta\nGSTIN: 29AABCB1234F1Z5\nInvoice Number: B-1\nSubtotal: 500\nTotal Tax: 90\nGrand Total: 590\n",
                    "text/plain",
                ),
            )
        ],
        headers={**auth_headers, "Idempotency-Key": "resilience-celery-fallback"},
    )
    assert resp.status_code == 202
    assert resp.json()["documents"][0]["celery_task_id"] == "background-fallback"

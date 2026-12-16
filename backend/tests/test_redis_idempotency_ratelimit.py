from app.services.redis_service import RedisService, get_redis_client


def test_redis_sliding_window_rate_limiter(test_db):
    svc = RedisService(get_redis_client())
    for i in range(3):
        res = svc.check_rate_limit("client-1:/upload", limit=3, window_seconds=60)
        assert res.allowed is True
        assert res.remaining == 2 - i

    blocked = svc.check_rate_limit("client-1:/upload", limit=3, window_seconds=60)
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.retry_after_seconds >= 1


def test_batch_upload_idempotency_key_prevents_duplicates(client, auth_headers):
    files = [
        ("files", ("inv1.txt", b"Vendor: Idemp Co\nInvoice Number: ID-01\nSubtotal: 1000\nTotal Tax: 180\nGrand Total: 1180\n", "text/plain"))
    ]
    headers = {**auth_headers, "Idempotency-Key": "batch-key-xyz-001"}

    r1 = client.post("/api/v1/documents/batch-upload", files=files, headers=headers)
    assert r1.status_code == 202
    data1 = r1.json()
    assert data1["idempotent_replay"] is False
    assert data1["total_files"] == 1

    # Replay with same Idempotency-Key must return exact cached response without creating new docs
    r2 = client.post("/api/v1/documents/batch-upload", files=files, headers=headers)
    assert r2.status_code == 202
    data2 = r2.json()
    assert data2["idempotent_replay"] is True
    assert data2["batch_id"] == data1["batch_id"]
    assert data2["documents"][0]["document_id"] == data1["documents"][0]["document_id"]

    docs_list = client.get("/api/v1/documents", headers=auth_headers).json()
    assert len(docs_list) == 1


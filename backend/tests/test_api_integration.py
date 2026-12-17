def test_end_to_end_api_upload_hitl_and_observability(client, auth_headers):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Multi-file batch upload: 1 clean + 1 anomalous
    clean_bytes = (
        b"Vendor: Alpha Supplies\nGSTIN: 29AABCA1234F1Z5\nInvoice Number: ALP-001\nInvoice Date: 2026-08-01\n"
        b"Subtotal: 5000\nCGST: 450\nSGST: 450\nTotal Tax: 900\nGrand Total: 5900\n"
        b"Notes: Clean supplies invoice.\nConfidence: 0.95\n"
    )
    bad_bytes = (
        b"Vendor: Beta Telecom\nInvoice Number: BET-002\nInvoice Date: 2026-08-02\n"
        b"Subtotal: 10000\nTotal Tax: 1800\nGrand Total: 14000\n"
        b"Notes: Tax discrepancy of 2200 needs audit review.\nConfidence: 0.88\n"
    )
    resp = client.post(
        "/api/v1/documents/batch-upload",
        files=[
            ("files", ("alpha.txt", clean_bytes, "text/plain")),
            ("files", ("beta.txt", bad_bytes, "text/plain")),
        ],
        headers={**auth_headers, "Idempotency-Key": "integration-batch-1"},
    )
    assert resp.status_code == 202
    batch_id = resp.json()["batch_id"]

    batch_status = client.get(f"/api/v1/documents/batches/{batch_id}", headers=auth_headers).json()
    assert batch_status["total_files"] == 2
    assert batch_status["flagged_files"] == 1
    assert batch_status["completed_files"] == 1

    # Fetch flagged document and approve via HITL endpoint
    flagged_docs = client.get("/api/v1/documents?requires_review=true", headers=auth_headers).json()
    assert len(flagged_docs) == 1
    flagged_id = flagged_docs[0]["id"]

    review_resp = client.post(
        f"/api/v1/documents/{flagged_id}/review",
        json={
            "decision": "approve",
            "reviewer": "lead.auditor@finaudit.ai",
            "review_notes": "Approved after manual confirmation.",
        },
        headers=auth_headers,
    )
    assert review_resp.status_code == 200
    assert review_resp.json()["status"] == "approved"

    overview = client.get("/api/v1/analytics/overview", headers=auth_headers).json()
    assert overview["total_documents"] == 2
    assert overview["approved_documents"] == 2
    assert overview["pending_review"] == 0
    assert len(overview["monthly_spending"]) >= 1

    # Original file endpoint & vendor analytics
    file_resp = client.get(f"/api/v1/documents/{flagged_id}/file", headers=auth_headers)
    assert file_resp.status_code == 200
    assert b"Beta Telecom" in file_resp.content

    vendors = client.get("/api/v1/analytics/vendors", headers=auth_headers).json()
    assert len(vendors) == 2

    # Unsupported extension validation
    bad_ext = client.post(
        "/api/v1/documents/batch-upload",
        files=[("files", ("malware.exe", b"MZ", "application/octet-stream"))],
        headers=auth_headers,
    )
    assert bad_ext.status_code == 400

    obs = client.get("/api/v1/analytics/observability", headers=auth_headers).json()
    assert obs["total_traces"] >= 2
    assert len(obs["recent_metrics"]) >= 2


def test_audit_findings_exposure_actions_and_settings(client, auth_headers):
    bad_invoice = (
        b"Vendor: Gamma Freight Pvt Ltd\n"
        b"Invoice Number: GAM-9001\n"
        b"Invoice Date: 2026-09-10\n"
        b"Subtotal: 20000\n"
        b"Total Tax: 3600\n"
        b"Grand Total: 25600\n"
        b"Notes: Total discrepancy of 2000 and missing vendor GSTIN.\n"
        b"Confidence: 0.92\n"
    )
    upload = client.post(
        "/api/v1/documents/batch-upload",
        files=[("files", ("gamma.txt", bad_invoice, "text/plain"))],
        headers={**auth_headers, "Idempotency-Key": "insights-batch-1"},
    )
    assert upload.status_code == 202

    # 1. Enriched findings endpoint
    findings = client.get("/api/v1/analytics/findings", headers=auth_headers).json()
    assert len(findings) >= 2
    math_finding = next((f for f in findings if f["rule_code"] == "MATH_TOTAL_MISMATCH"), None)
    assert math_finding is not None
    assert float(math_finding["financial_impact"]) == 2000.0
    assert math_finding["severity"] == "high"
    assert "corrected total" in math_finding["action_required"].lower()

    gstin_finding = next((f for f in findings if f["rule_code"] == "MISSING_VENDOR_GSTIN"), None)
    assert gstin_finding is not None
    assert float(gstin_finding["financial_impact"]) == 25600.0
    assert "gstin" in gstin_finding["action_required"].lower()

    # 2. Overview risk summary
    overview = client.get("/api/v1/analytics/overview", headers=auth_headers).json()
    assert overview["unresolved_findings_count"] >= 2
    assert float(overview["total_exposure_value"]) == 25600.0
    assert len(overview["findings_by_severity"]) >= 1
    assert len(overview["top_risk_actions"]) >= 1

    # 3. Vendor risk exposure & recommended action
    vendors = client.get("/api/v1/analytics/vendors", headers=auth_headers).json()
    assert len(vendors) == 1
    assert float(vendors[0]["risk_exposure_value"]) == 25600.0
    assert vendors[0]["highest_severity"] in {"high", "critical", "medium"}
    assert vendors[0]["recommended_action"]

    # 4. Document detail includes enriched findings
    docs = client.get("/api/v1/documents", headers=auth_headers).json()
    assert len(docs) == 1
    assert len(docs[0]["audit_findings"]) >= 2
    assert all(f["action_required"] for f in docs[0]["audit_findings"])

    # 5. Settings endpoint
    settings_res = client.get("/api/v1/analytics/settings", headers=auth_headers)
    assert settings_res.status_code == 200
    settings_data = settings_res.json()
    assert settings_data["company_name"]
    assert settings_data["user_email"]
    assert settings_data["confidence_threshold"] > 0
    assert settings_data["price_spike_multiplier"] > 1

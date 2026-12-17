def test_qa_agent_q3_tax_discrepancy_and_overdue_over_50k(client, auth_headers):
    seed_resp = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert seed_resp.status_code == 200

    # Query 1: Q3 tax discrepancy
    qa1 = client.post(
        "/api/v1/qa/ask",
        json={"question": "Which vendor had the highest tax discrepancy in Q3?"},
        headers=auth_headers,
    )
    assert qa1.status_code == 200
    body1 = qa1.json()
    assert "SELECT" in body1["sql_query"].upper()
    assert len(body1["sql_rows"]) >= 1
    assert body1["sql_rows"][0]["vendor_name"] == "Nexus Freight & Logistics Ltd"
    assert body1["chart"] is not None
    assert len(body1["semantic_matches"]) >= 1

    # Query 2: Overdue invoices over 50,000
    qa2 = client.post(
        "/api/v1/qa/ask",
        json={"question": "Summarize overdue invoices over ₹50,000."},
        headers=auth_headers,
    )
    assert qa2.status_code == 200
    body2 = qa2.json()
    assert len(body2["sql_rows"]) >= 2
    amounts = [row["total_amount"] for row in body2["sql_rows"]]
    assert all(a > 50000 for a in amounts)
    assert body2["trace_id"] is not None


def test_pgvector_embedding_comparator_compiles_for_postgresql():
    from sqlalchemy.dialects import postgresql
    from app.db.models import DocumentNoteEmbedding

    expr = DocumentNoteEmbedding.embedding.cosine_distance([0.0] * 768)
    compiled = str(expr.compile(dialect=postgresql.dialect()))
    assert "<=>" in compiled


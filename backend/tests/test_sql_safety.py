import pytest

from app.services.sql_safety import SQLSafetyError, validate_readonly_sql


def test_allows_valid_select_and_adds_limit():
    sql = "SELECT v.name, SUM(d.total_amount) FROM documents d JOIN vendors v ON v.id = d.vendor_id GROUP BY v.name"
    safe = validate_readonly_sql(sql)
    assert "SELECT v.name" in safe
    assert "LIMIT 100" in safe


def test_allows_with_cte_query():
    sql = """
    WITH q3_docs AS (
        SELECT vendor_id, tax_discrepancy FROM documents WHERE tax_discrepancy > 0
    )
    SELECT v.name, SUM(q3_docs.tax_discrepancy) AS disc
    FROM q3_docs JOIN vendors v ON v.id = q3_docs.vendor_id
    GROUP BY v.name
    LIMIT 10
    """
    safe = validate_readonly_sql(sql)
    assert safe.startswith("WITH q3_docs")
    assert "LIMIT 10" in safe


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE documents",
        "DELETE FROM documents WHERE id = '1'",
        "UPDATE documents SET status = 'approved'",
        "INSERT INTO vendors (id, name) VALUES ('1', 'hack')",
        "SELECT * FROM documents; DROP TABLE vendors;",
        "SELECT * FROM documents -- comment injection",
        "SELECT pg_sleep(10) FROM documents",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM users_secret_table",
    ],
)
def test_blocks_unsafe_or_mutating_sql(bad_sql):
    with pytest.raises(SQLSafetyError):
        validate_readonly_sql(bad_sql)


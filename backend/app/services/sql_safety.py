from __future__ import annotations

import re

import sqlparse
from sqlparse.sql import Identifier, IdentifierList
from sqlparse.tokens import Comment, DML, Keyword

ALLOWED_TABLES = {"vendors", "documents", "line_items", "audit_findings"}

FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "REPLACE",
    "GRANT",
    "REVOKE",
    "EXEC",
    "EXECUTE",
    "CALL",
    "COPY",
    "VACUUM",
    "ANALYZE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "MERGE",
    "UPSERT",
    "LOCK",
    "COMMENT",
    "SET",
    "SHOW",
}

FORBIDDEN_FUNCTIONS_AND_SCHEMAS = (
    "pg_sleep",
    "pg_read_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "lo_import",
    "lo_export",
    "dblink",
    "information_schema",
    "pg_catalog",
)


class SQLSafetyError(ValueError):
    """Raised when generated SQL violates read-only or allowlist safety rules."""


def _extract_table_candidates(parsed) -> set[str]:
    """Extract table names referenced after FROM or JOIN clauses, excluding CTE aliases."""
    tables: set[str] = set()
    cte_names: set[str] = set()

    # Collect CTE names in WITH clauses
    tokens = [t for t in parsed.tokens if not t.is_whitespace]
    if tokens and tokens[0].ttype is Keyword.CTE:
        for tok in tokens[1:]:
            if isinstance(tok, IdentifierList):
                for ident in tok.get_identifiers():
                    if ident.get_name():
                        cte_names.add(ident.get_name().lower())
            elif isinstance(tok, Identifier) and tok.get_name():
                cte_names.add(tok.get_name().lower())
            elif tok.ttype is DML:
                break

    from_seen = False
    for token in parsed.flatten():
        if token.is_whitespace:
            continue
        upper_val = token.value.upper()
        if token.ttype is Keyword and (upper_val == "FROM" or "JOIN" in upper_val):
            from_seen = True
            continue
        if from_seen:
            if token.ttype is Keyword and upper_val in {
                "WHERE",
                "GROUP",
                "HAVING",
                "ORDER",
                "LIMIT",
                "OFFSET",
                "UNION",
                "INTERSECT",
                "EXCEPT",
                "ON",
                "USING",
                "AS",
                "SET",
            }:
                if upper_val not in {"AS", "ON", "USING"}:
                    from_seen = False
                continue
            if token.value in {"(", ")"}:
                if token.value == "(":
                    from_seen = False
                continue
            if token.ttype in (sqlparse.tokens.Name, None) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", token.value):
                candidate = token.value.lower()
                if candidate not in cte_names:
                    tables.add(candidate)
                from_seen = False

    return tables


def validate_readonly_sql(sql: str, default_limit: int = 100) -> str:
    """
    Validate that SQL is a single read-only SELECT/WITH query over allowed tables.
    Returns sanitized SQL with an enforced LIMIT.
    """
    if not sql or not sql.strip():
        raise SQLSafetyError("SQL query is empty.")

    cleaned = sql.strip().rstrip(";").strip()
    if ";" in cleaned:
        raise SQLSafetyError("Multiple SQL statements are not permitted.")

    parsed_list = sqlparse.parse(cleaned)
    if len(parsed_list) != 1:
        raise SQLSafetyError("Exactly one SQL statement is permitted.")

    parsed = parsed_list[0]

    # Block SQL comments to avoid obfuscated payloads
    for token in parsed.flatten():
        if token.ttype in Comment or token.ttype in (Comment.Single, Comment.Multiline):
            raise SQLSafetyError("SQL comments are not allowed in generated queries.")
        val_upper = token.value.upper()
        if token.ttype in (DML, Keyword, Keyword.DDL, Keyword.DML) and val_upper in FORBIDDEN_KEYWORDS:
            raise SQLSafetyError(f"Forbidden SQL keyword detected: {val_upper}")

    stmt_type = parsed.get_type()
    first_meaningful = next((t for t in parsed.tokens if not t.is_whitespace), None)
    is_with_cte = first_meaningful is not None and first_meaningful.ttype is Keyword.CTE
    if stmt_type != "SELECT" and not is_with_cte:
        raise SQLSafetyError(f"Only SELECT / WITH read-only queries are allowed (got {stmt_type}).")

    lowered = cleaned.lower()
    for bad in FORBIDDEN_FUNCTIONS_AND_SCHEMAS:
        if re.search(rf"\b{re.escape(bad)}\b", lowered):
            raise SQLSafetyError(f"Forbidden SQL function or system schema referenced: {bad}")

    # Block schema-qualified table references like public.documents or main.documents
    for schema_prefix in ("public", "main", "temp", "pg_temp"):
        if re.search(rf"\b{schema_prefix}\s*\.", lowered):
            raise SQLSafetyError(f"Schema-qualified references ({schema_prefix}.) are not permitted.")

    # Block named parameters so caller-bound :company_id cannot be tampered with
    if re.search(r"(?<!:):[A-Za-z_][A-Za-z0-9_]*", cleaned):
        raise SQLSafetyError("Bind parameter syntax is not allowed in generated SQL.")

    referenced_tables = _extract_table_candidates(parsed)
    disallowed = referenced_tables - ALLOWED_TABLES
    if disallowed:
        raise SQLSafetyError(f"Query references unauthorized tables: {', '.join(sorted(disallowed))}")

    # Enforce LIMIT
    if not re.search(r"\bLIMIT\s+\d+\b", cleaned, flags=re.IGNORECASE):
        cleaned = f"{cleaned}\nLIMIT {default_limit}"

    return cleaned


def scope_sql_to_company(safe_sql: str, dialect: str) -> str:
    """
    Wrap validated SELECT/WITH SQL with tenant-filtered CTEs so every table read
    (vendors, documents, line_items, audit_findings) is strictly isolated to :company_id.
    """
    schema = "public" if dialect == "postgresql" else "main"
    tenant_ctes = (
        f"vendors AS (SELECT * FROM {schema}.vendors WHERE company_id = :company_id),\n"
        f"  documents AS (SELECT * FROM {schema}.documents WHERE company_id = :company_id),\n"
        f"  line_items AS (SELECT li.* FROM {schema}.line_items li "
        f"JOIN {schema}.documents _d ON _d.id = li.document_id WHERE _d.company_id = :company_id),\n"
        f"  audit_findings AS (SELECT af.* FROM {schema}.audit_findings af "
        f"JOIN {schema}.documents _d ON _d.id = af.document_id WHERE _d.company_id = :company_id)"
    )

    stripped = safe_sql.strip()
    with_match = re.match(r"^\s*WITH\b(?:\s+RECURSIVE\b)?\s*", stripped, flags=re.IGNORECASE)
    if with_match:
        rest = stripped[with_match.end() :]
        return f"WITH {tenant_ctes},\n  {rest}"
    return f"WITH {tenant_ctes}\n{stripped}"


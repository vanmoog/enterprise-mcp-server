"""Security tests: SQL injection / write guardrails, RBAC enforcement, and JSON audit logging."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_server.database import build_engine
from mcp_server.security import AuditLogger
from mcp_server.services import ERPService
from scripts.seed_db import seed_database


@pytest.fixture()
def security_env(tmp_path: Path):
    db_file = tmp_path / "sec_erp.db"
    audit_file = tmp_path / "sec_audit.jsonl"
    engine = build_engine(database_url=f"sqlite:///{db_file.as_posix()}")
    seed_database(engine, reset=True)
    audit_logger = AuditLogger(log_path=str(audit_file))
    return engine, audit_logger, audit_file


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "DROP TABLE customers",
        "DELETE FROM invoices WHERE id = 1",
        "UPDATE customers SET status = 'inactive'",
        "INSERT INTO customers (company_name, industry, status, account_manager) VALUES ('X','Y','Z','A')",
        "ALTER TABLE customers ADD COLUMN hacked TEXT",
        "TRUNCATE TABLE orders",
        "SELECT * FROM customers; DROP TABLE orders",
        "SELECT * FROM customers -- comment injection",
        "SELECT * FROM customers /* block comment */",
        "PRAGMA table_info(customers)",
        "ATTACH DATABASE 'evil.db' AS evil",
        "   ",
    ],
)
def test_readonly_sql_guardrail_blocks_dangerous_queries(security_env, malicious_sql: str):
    engine, audit, audit_file = security_env
    svc = ERPService(engine=engine, role="admin", audit_logger=audit)

    res = svc.run_readonly_sql(malicious_sql)
    assert res["ok"] is False
    assert res["error_code"] == "SQL_GUARDRAIL_BLOCKED"

    # Confirm database integrity was never modified
    check = svc.run_readonly_sql("SELECT COUNT(*) AS cnt FROM customers")
    assert check["ok"] is True
    assert check["rows"][0]["cnt"] == 20

    # Confirm blocked query was recorded in structured JSON audit log
    records = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines()]
    assert any(r["tool"] == "run_readonly_sql" and r["status"] == "denied" for r in records)


def test_rbac_blocks_support_from_finance_and_sql(security_env):
    engine, audit, audit_file = security_env
    support_svc = ERPService(engine=engine, role="support", audit_logger=audit)

    inv_res = support_svc.get_overdue_invoices()
    assert inv_res["ok"] is False
    assert inv_res["error_code"] == "RBAC_DENIED"

    sql_res = support_svc.run_readonly_sql("SELECT * FROM invoices")
    assert sql_res["ok"] is False
    assert sql_res["error_code"] == "RBAC_DENIED"

    # Verify audit log captured both denied attempts with role="support"
    records = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines()]
    denied_tools = {r["tool"] for r in records if r["status"] == "denied" and r["role"] == "support"}
    assert denied_tools == {"get_overdue_invoices", "run_readonly_sql"}


def test_rbac_blocks_finance_from_creating_tickets(security_env):
    engine, audit, _ = security_env
    finance_svc = ERPService(engine=engine, role="finance", audit_logger=audit)

    res = finance_svc.create_ticket_draft(
        customer_id=1,
        priority="low",
        summary="Attempt by finance role to open ticket",
    )
    assert res["ok"] is False
    assert res["error_code"] == "RBAC_DENIED"


def test_audit_log_format_and_pii_sanitization(security_env):
    engine, audit, audit_file = security_env
    svc = ERPService(engine=engine, role="support", audit_logger=audit)

    svc.create_ticket_draft(
        customer_id=1,
        priority="medium",
        summary="Contact user@example.com regarding DE89 3704 0044 0532 0130 00",
    )

    lines = audit_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert set(entry.keys()) >= {"timestamp", "role", "tool", "parameters", "latency_ms", "status"}
    assert entry["status"] == "allowed"
    assert "user@example.com" not in entry["parameters"]["summary"]
    assert "<EMAIL_REDACTED>" in entry["parameters"]["summary"]
    assert "<IBAN_REDACTED>" in entry["parameters"]["summary"]

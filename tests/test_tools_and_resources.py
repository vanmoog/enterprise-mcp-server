"""Functional tests for all MCP tools, resources, prompts, and seed script."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_server.database import build_engine, describe_database_schema
from mcp_server.security import AuditLogger
from mcp_server.server import (
    customer_risk_briefing,
    resource_escalation_rules,
    weekly_finance_summary,
)
from mcp_server.services import ERPService
from scripts.seed_db import seed_database


@pytest.fixture()
def seeded_env(tmp_path: Path):
    """Provide an isolated seeded SQLite database + AuditLogger."""
    db_file = tmp_path / "test_erp.db"
    audit_file = tmp_path / "audit.jsonl"
    engine = build_engine(database_url=f"sqlite:///{db_file.as_posix()}")
    counts = seed_database(engine, reset=True)
    audit_logger = AuditLogger(log_path=str(audit_file))
    return engine, audit_logger, audit_file, counts


def test_seed_database_counts(seeded_env):
    _, _, _, counts = seeded_env
    assert counts["customers"] == 20
    assert counts["orders"] == 50
    assert counts["invoices"] == 40
    assert counts["support_tickets"] == 25


def test_search_customers_filters(seeded_env):
    engine, audit, _, _ = seeded_env
    svc = ERPService(engine=engine, role="admin", audit_logger=audit)

    by_name = svc.search_customers(name="Nordlicht")
    assert by_name["ok"] is True
    assert by_name["count"] == 1
    assert by_name["customers"][0]["company_name"] == "Nordlicht Digital GmbH"

    at_risk = svc.search_customers(status="at_risk")
    assert at_risk["ok"] is True
    assert at_risk["count"] >= 3
    assert all(c["status"] == "at_risk" for c in at_risk["customers"])


def test_get_customer_360_admin_vs_support_redaction(seeded_env):
    engine, audit, _, _ = seeded_env
    admin_svc = ERPService(engine=engine, role="admin", audit_logger=audit)
    support_svc = ERPService(engine=engine, role="support", audit_logger=audit)

    res_admin = admin_svc.get_customer_360(customer_id=1)
    assert res_admin["ok"] is True
    assert res_admin["finance_fields_redacted"] is False
    assert res_admin["customer"]["id"] == 1
    assert len(res_admin["recent_orders"]) >= 1

    res_support = support_svc.get_customer_360(customer_id=1)
    assert res_support["ok"] is True
    assert res_support["finance_fields_redacted"] is True
    assert res_support["open_invoices"] == []
    assert all(o["order_value"] == 0.0 for o in res_support["recent_orders"])


def test_get_overdue_invoices(seeded_env):
    engine, audit, _, _ = seeded_env
    svc = ERPService(engine=engine, role="finance", audit_logger=audit)

    res = svc.get_overdue_invoices(min_amount=1000.0, min_days_overdue=1)
    assert res["ok"] is True
    assert res["count"] > 0
    assert res["total_overdue_amount"] > 0
    assert all(inv["payment_status"] == "overdue" for inv in res["invoices"])


def test_run_readonly_sql_select_and_cte(seeded_env):
    engine, audit, _, _ = seeded_env
    svc = ERPService(engine=engine, role="finance", audit_logger=audit)

    res = svc.run_readonly_sql(
        "SELECT industry, COUNT(*) AS cnt FROM customers GROUP BY industry ORDER BY cnt DESC"
    )
    assert res["ok"] is True
    assert res["row_count"] > 0
    assert "industry" in res["columns"]

    cte_res = svc.run_readonly_sql(
        "WITH overdue AS (SELECT customer_id, amount FROM invoices WHERE payment_status = 'overdue') "
        "SELECT COUNT(*) AS total FROM overdue;"
    )
    assert cte_res["ok"] is True
    assert cte_res["rows"][0]["total"] == 15


def test_create_ticket_draft_hitl_pending_approval(seeded_env):
    engine, audit, _, _ = seeded_env
    svc = ERPService(engine=engine, role="support", audit_logger=audit)

    res = svc.create_ticket_draft(
        customer_id=1,
        priority="high",
        summary="Customer reported intermittent SAML SSO timeout on EU cluster.",
    )
    assert res["ok"] is True
    assert res["requires_human_approval"] is True
    assert res["ticket"]["status"] == "pending_approval"
    assert res["ticket"]["priority"] == "high"


def test_resources_and_prompts(seeded_env):
    engine, _, _, _ = seeded_env
    schema_text = describe_database_schema(engine)
    for table in ("customers", "orders", "invoices", "support_tickets"):
        assert f"TABLE {table}:" in schema_text

    policy = resource_escalation_rules()
    assert "Tier 3" in policy
    assert "pending_approval" in policy

    p1 = customer_risk_briefing(customer_id=3)
    assert "customer_id=3" in p1
    assert "policy://escalation-rules" in p1

    p2 = weekly_finance_summary(min_amount=10000.0)
    assert "10000.00" in p2


def test_missing_customer_returns_structured_error(seeded_env):
    engine, audit, _, _ = seeded_env
    svc = ERPService(engine=engine, role="admin", audit_logger=audit)
    res = svc.get_customer_360(customer_id=99999)
    assert res["ok"] is False
    assert res["error_code"] == "VALIDATION_ERROR"
    assert "not found" in res["message"]
    # Ensure JSON serializable without stack traces
    encoded = json.dumps(res)
    assert "Traceback" not in encoded

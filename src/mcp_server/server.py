"""Production-ready Enterprise MCP Server (FastMCP) for ERP/CRM access."""

from __future__ import annotations

import json
from typing import Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]

from mcp_server.config import get_settings
from mcp_server.database import build_engine, describe_database_schema, init_db
from mcp_server.security import AuditLogger
from mcp_server.services import ERPService

mcp = MCPServer(
    name="enterprise-erp-mcp",
    instructions=(
        "Secure, RBAC-enforced Enterprise ERP/CRM MCP Server. "
        "Always inspect `db://schema` before calling `run_readonly_sql`. "
        "Ticket creation creates a draft (`pending_approval`) requiring human approval."
    ),
)

ESCALATION_POLICY_TEXT = """# Internal Escalation & Dunning Rules (Policy FIN-ESC-2026)

1. Overdue Invoice Thresholds:
   - Tier 1 (1–14 days overdue, any amount): Automated friendly reminder by Account Manager.
   - Tier 2 (15–30 days overdue OR amount >= 10,000 EUR): Mandatory Finance review & formal dunning notice.
   - Tier 3 (> 30 days overdue AND amount >= 25,000 EUR): Immediate escalation to VP Finance + Legal hold on new orders.

2. At-Risk Customer Rule:
   - Any customer with status = 'at_risk' AND >= 1 critical/high open support ticket must be flagged
     for an executive retention call within 24 hours.

3. Human-in-the-Loop (HITL) Governance:
   - AI agents may NEVER execute direct write SQL (`INSERT`/`UPDATE`/`DELETE`/`DROP`).
   - Support ticket creation via `create_ticket_draft` always defaults to `pending_approval`
     until reviewed by a human operator.
"""


def _get_service() -> ERPService:
    """Build an ERPService bound to current environment settings."""
    settings = get_settings()
    engine = build_engine(settings=settings)
    init_db(engine)
    audit_logger = AuditLogger(log_path=settings.audit_log_path)
    return ERPService(
        engine=engine,
        role=settings.mcp_user_role,
        audit_logger=audit_logger,
        max_sql_rows=settings.max_sql_rows,
    )


# =============================================================================
# MCP TOOLS
# =============================================================================


@mcp.tool()
def search_customers(
    name: Optional[str] = None,
    industry: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 20,
) -> str:
    """Search B2B customers by company name, industry, or status (active, at_risk, onboarding, inactive)."""
    result = _get_service().search_customers(
        name=name,
        industry=industry,
        status=status,
        limit=limit,
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def get_customer_360(customer_id: int) -> str:
    """Return a 360-degree view of a customer: profile, recent orders, open invoices, and support tickets."""
    result = _get_service().get_customer_360(customer_id=customer_id)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def get_overdue_invoices(
    min_amount: float = 0.0,
    min_days_overdue: int = 1,
) -> str:
    """List overdue invoices filtered by minimum amount (EUR) and minimum days overdue. Restricted to finance/admin."""
    result = _get_service().get_overdue_invoices(
        min_amount=min_amount,
        min_days_overdue=min_days_overdue,
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def run_readonly_sql(query: str) -> str:
    """Execute a strictly validated read-only SELECT query against the ERP database. Restricted to finance/admin."""
    result = _get_service().run_readonly_sql(query=query)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
def create_ticket_draft(
    customer_id: int,
    priority: str = "medium",
    summary: str = "",
) -> str:
    """Create a support ticket draft with status 'pending_approval' (Human-in-the-Loop). Restricted to support/admin."""
    result = _get_service().create_ticket_draft(
        customer_id=customer_id,
        priority=priority,
        summary=summary,
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


# =============================================================================
# MCP RESOURCES
# =============================================================================


@mcp.resource("db://schema")
def resource_db_schema() -> str:
    """Return the live relational database schema (tables, columns, types, foreign keys)."""
    settings = get_settings()
    engine = build_engine(settings=settings)
    init_db(engine)
    return describe_database_schema(engine)


@mcp.resource("policy://escalation-rules")
def resource_escalation_rules() -> str:
    """Return internal dunning, escalation, and Human-in-the-Loop governance policies."""
    return ESCALATION_POLICY_TEXT


# =============================================================================
# MCP PROMPTS
# =============================================================================


@mcp.prompt()
def customer_risk_briefing(customer_id: int) -> str:
    """Structured workflow template for an executive customer risk & retention briefing."""
    return (
        f"Prepare a concise executive risk briefing for customer_id={customer_id}.\n\n"
        "Steps:\n"
        f"1. Call `get_customer_360(customer_id={customer_id})` to gather profile, "
        "orders, open invoices, and tickets.\n"
        "2. Read `policy://escalation-rules` to evaluate whether any overdue invoice "
        "or open ticket triggers Tier 2/3 escalation.\n"
        "3. Summarize findings in 3 sections: (a) Account Health & Status, (b) Financial & Operational Risks, "
        "(c) Concrete Recommended Actions (and propose a `create_ticket_draft` if escalation is warranted)."
    )


@mcp.prompt()
def weekly_finance_summary(min_amount: float = 5000.0) -> str:
    """Structured workflow template for a weekly management report on overdue receivables."""
    return (
        f"Create a concise Weekly Finance Management Summary for overdue invoices >= {min_amount:.2f} EUR.\n\n"
        "Steps:\n"
        f"1. Call `get_overdue_invoices(min_amount={min_amount}, min_days_overdue=1)`.\n"
        "2. Read `policy://escalation-rules` and classify each overdue invoice into Tier 1, Tier 2, or Tier 3.\n"
        "3. Output: Total Overdue Exposure (EUR), Top 5 Highest-Risk Accounts, "
        "and Immediate Dunning/Escalation Actions."
    )


def main() -> None:
    """Run the Enterprise MCP Server over stdio transport."""
    mcp.run()


if __name__ == "__main__":
    main()

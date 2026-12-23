"""Enterprise security guardrails: Read-Only SQL validator, RBAC, and structured JSON audit log."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, FrozenSet, Literal

from mcp_server.config import RoleType

logger = logging.getLogger(__name__)

AuditStatus = Literal["allowed", "denied", "error"]


class SecurityError(Exception):
    """Base class for MCP security violations."""


class SQLGuardrailError(SecurityError):
    """Raised when a SQL query violates the strict read-only guardrail."""


class RBACDeniedError(SecurityError):
    """Raised when the active role is not authorized to invoke a tool."""


# Role-Based Access Control Matrix
RBAC_PERMISSIONS: Dict[RoleType, FrozenSet[str]] = {
    "support": frozenset(
        {
            "search_customers",
            "get_customer_360",
            "create_ticket_draft",
        }
    ),
    "finance": frozenset(
        {
            "search_customers",
            "get_customer_360",
            "get_overdue_invoices",
            "run_readonly_sql",
        }
    ),
    "admin": frozenset(
        {
            "search_customers",
            "get_customer_360",
            "get_overdue_invoices",
            "run_readonly_sql",
            "create_ticket_draft",
        }
    ),
}

_FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b("
    r"DROP|DELETE|UPDATE|INSERT|ALTER|TRUNCATE|CREATE|REPLACE|MERGE|"
    r"GRANT|REVOKE|EXEC|EXECUTE|CALL|ATTACH|DETACH|PRAGMA|VACUUM|"
    r"COPY|LOAD|OUTFILE|DUMPFILE"
    r")\b",
    re.IGNORECASE,
)

_SQL_COMMENTS = re.compile(r"(--|/\*|\*/)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?\d{4}){4}(?:\s?\d{1,4})?\b")


def enforce_rbac(role: RoleType, tool_name: str) -> None:
    """Verify that `role` is permitted to invoke `tool_name`."""
    allowed_tools = RBAC_PERMISSIONS.get(role, frozenset())
    if tool_name not in allowed_tools:
        raise RBACDeniedError(
            f"Access denied: role '{role}' is not authorized to call tool '{tool_name}'. "
            f"Allowed tools for '{role}': {sorted(allowed_tools)}."
        )


def validate_readonly_sql(query: str) -> str:
    """Strictly validate that `query` is a single read-only SELECT statement."""
    if not query or not query.strip():
        raise SQLGuardrailError("SQL query must not be empty.")

    cleaned = query.strip()

    # Reject SQL comments used to hide injected statements
    if _SQL_COMMENTS.search(cleaned):
        raise SQLGuardrailError("SQL comments (-- or /* */) are not permitted.")

    # Allow at most one trailing semicolon; reject any embedded multi-statement semicolons
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        raise SQLGuardrailError("Multiple SQL statements (;) are strictly prohibited.")

    upper = cleaned.upper()
    if not (upper.startswith("SELECT ") or upper.startswith("WITH ")):
        raise SQLGuardrailError(
            "Only read-only SELECT (or WITH ... SELECT) queries are permitted."
        )

    if upper.startswith("WITH ") and "SELECT " not in upper:
        raise SQLGuardrailError("CTE queries (WITH) must contain a SELECT statement.")

    forbidden = _FORBIDDEN_SQL_KEYWORDS.search(cleaned)
    if forbidden:
        raise SQLGuardrailError(
            f"Forbidden SQL keyword detected: '{forbidden.group(1).upper()}'. "
            "Only read-only SELECT queries are allowed."
        )

    return cleaned


def sanitize_parameters(params: Dict[str, Any]) -> Dict[str, Any]:
    """Anonymize PII patterns and truncate long parameter strings for audit logs."""
    sanitized: Dict[str, Any] = {}
    for key, val in params.items():
        if isinstance(val, str):
            masked = _EMAIL_RE.sub("<EMAIL_REDACTED>", val)
            masked = _IBAN_RE.sub("<IBAN_REDACTED>", masked)
            sanitized[key] = masked[:200] + ("..." if len(masked) > 200 else "")
        else:
            sanitized[key] = val
    return sanitized


class AuditLogger:
    """Appends structured JSON audit records for every MCP tool execution."""

    def __init__(self, log_path: str = "audit_logs/mcp_audit.jsonl") -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        role: str,
        tool: str,
        parameters: Dict[str, Any],
        latency_ms: float,
        status: AuditStatus,
        detail: str = "",
    ) -> Dict[str, Any]:
        """Write a structured JSON audit entry to disk and standard logger."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "role": role,
            "tool": tool,
            "parameters": sanitize_parameters(parameters),
            "latency_ms": round(latency_ms, 2),
            "status": status,
            "detail": detail,
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        logger.info("MCP_AUDIT %s", line)
        return entry

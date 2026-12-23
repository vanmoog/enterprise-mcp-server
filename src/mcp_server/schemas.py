"""Pydantic input/output schemas for MCP tools and structured error responses."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Structured error returned to the LLM without leaking Python stack traces."""

    ok: Literal[False] = False
    error_code: str
    message: str


class CustomerSummary(BaseModel):
    """Compact customer representation."""

    id: int
    company_name: str
    industry: str
    status: str
    account_manager: str
    country: str


class OrderSummary(BaseModel):
    """Compact order representation."""

    id: int
    order_number: str
    status: str
    delivery_date: str
    order_value: float


class InvoiceSummary(BaseModel):
    """Compact invoice representation."""

    id: int
    invoice_number: str
    customer_id: int
    company_name: Optional[str] = None
    due_date: str
    days_overdue: int = 0
    payment_status: str
    amount: float
    currency: str = "EUR"


class TicketSummary(BaseModel):
    """Compact support ticket representation."""

    id: int
    customer_id: int
    priority: str
    status: str
    summary: str
    created_at: str


class SearchCustomersResult(BaseModel):
    ok: Literal[True] = True
    count: int
    customers: List[CustomerSummary]


class Customer360Result(BaseModel):
    ok: Literal[True] = True
    customer: CustomerSummary
    recent_orders: List[OrderSummary]
    open_invoices: List[InvoiceSummary]
    recent_tickets: List[TicketSummary]
    finance_fields_redacted: bool = False


class OverdueInvoicesResult(BaseModel):
    ok: Literal[True] = True
    count: int
    total_overdue_amount: float
    invoices: List[InvoiceSummary]


class ReadonlySQLResult(BaseModel):
    ok: Literal[True] = True
    row_count: int
    truncated: bool
    columns: List[str]
    rows: List[Dict[str, Any]]


class CreateTicketDraftInput(BaseModel):
    customer_id: int = Field(..., ge=1)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    summary: str = Field(..., min_length=5, max_length=500)


class CreateTicketDraftResult(BaseModel):
    ok: Literal[True] = True
    ticket: TicketSummary
    requires_human_approval: Literal[True] = True
    note: str = "Ticket draft created with status 'pending_approval' (Human-in-the-Loop)."

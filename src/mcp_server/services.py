"""Business logic layer backing all Enterprise MCP Server tools with RBAC & audit logging."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from mcp_server.config import RoleType
from mcp_server.database import create_session_factory
from mcp_server.models import Customer, Invoice, Order, SupportTicket
from mcp_server.schemas import (
    CreateTicketDraftInput,
    CreateTicketDraftResult,
    Customer360Result,
    CustomerSummary,
    ErrorResponse,
    InvoiceSummary,
    OrderSummary,
    OverdueInvoicesResult,
    ReadonlySQLResult,
    SearchCustomersResult,
    TicketSummary,
)
from mcp_server.security import (
    AuditLogger,
    RBACDeniedError,
    SQLGuardrailError,
    enforce_rbac,
    validate_readonly_sql,
)


class ERPService:
    """Executes guarded, RBAC-enforced, audit-logged ERP/CRM operations."""

    def __init__(
        self,
        engine: Engine,
        role: RoleType = "admin",
        audit_logger: Optional[AuditLogger] = None,
        max_sql_rows: int = 100,
    ) -> None:
        self.engine = engine
        self.role: RoleType = role
        self.audit = audit_logger or AuditLogger()
        self.max_sql_rows = max_sql_rows
        self._session_factory: sessionmaker[Session] = create_session_factory(engine)

    def _run_guarded(self, tool_name: str, params: Dict[str, Any], fn) -> Dict[str, Any]:
        """Wrap tool execution with RBAC enforcement, clean error handling, and JSON audit log."""
        t0 = time.perf_counter()
        try:
            enforce_rbac(self.role, tool_name)
            result = fn()
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.record(
                role=self.role,
                tool=tool_name,
                parameters=params,
                latency_ms=latency_ms,
                status="allowed",
            )
            return result
        except RBACDeniedError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.record(
                role=self.role,
                tool=tool_name,
                parameters=params,
                latency_ms=latency_ms,
                status="denied",
                detail=str(exc),
            )
            return ErrorResponse(error_code="RBAC_DENIED", message=str(exc)).model_dump()
        except SQLGuardrailError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.record(
                role=self.role,
                tool=tool_name,
                parameters=params,
                latency_ms=latency_ms,
                status="denied",
                detail=str(exc),
            )
            return ErrorResponse(error_code="SQL_GUARDRAIL_BLOCKED", message=str(exc)).model_dump()
        except ValueError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.record(
                role=self.role,
                tool=tool_name,
                parameters=params,
                latency_ms=latency_ms,
                status="error",
                detail=str(exc),
            )
            return ErrorResponse(error_code="VALIDATION_ERROR", message=str(exc)).model_dump()
        except Exception as exc:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.audit.record(
                role=self.role,
                tool=tool_name,
                parameters=params,
                latency_ms=latency_ms,
                status="error",
                detail=f"{type(exc).__name__}: {exc}",
            )
            return ErrorResponse(
                error_code="INTERNAL_ERROR",
                message="The operation could not be completed. Check query syntax or parameters.",
            ).model_dump()

    def search_customers(
        self,
        name: Optional[str] = None,
        industry: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        params = {"name": name, "industry": industry, "status": status, "limit": limit}

        def _exec() -> Dict[str, Any]:
            safe_limit = max(1, min(limit, 100))
            with self._session_factory() as session:
                stmt = select(Customer)
                if name:
                    stmt = stmt.where(Customer.company_name.ilike(f"%{name.strip()}%"))
                if industry:
                    stmt = stmt.where(Customer.industry.ilike(f"%{industry.strip()}%"))
                if status:
                    stmt = stmt.where(Customer.status.ilike(status.strip()))
                rows = session.scalars(stmt.order_by(Customer.id.asc()).limit(safe_limit)).all()
                items = [
                    CustomerSummary(
                        id=c.id,
                        company_name=c.company_name,
                        industry=c.industry,
                        status=c.status,
                        account_manager=c.account_manager,
                        country=c.country,
                    )
                    for c in rows
                ]
                return SearchCustomersResult(count=len(items), customers=items).model_dump()

        return self._run_guarded("search_customers", params, _exec)

    def get_customer_360(self, customer_id: int) -> Dict[str, Any]:
        params = {"customer_id": customer_id}

        def _exec() -> Dict[str, Any]:
            with self._session_factory() as session:
                cust = session.get(Customer, customer_id)
                if cust is None:
                    raise ValueError(f"Customer with id={customer_id} not found.")

                orders = session.scalars(
                    select(Order)
                    .where(Order.customer_id == customer_id)
                    .order_by(Order.delivery_date.desc())
                    .limit(5)
                ).all()

                tickets = session.scalars(
                    select(SupportTicket)
                    .where(SupportTicket.customer_id == customer_id)
                    .order_by(SupportTicket.created_at.desc())
                    .limit(5)
                ).all()

                # Support role does not see sensitive invoice details
                redact_finance = self.role == "support"
                open_invoices: List[InvoiceSummary] = []
                if not redact_finance:
                    today = date.today()
                    invs = session.scalars(
                        select(Invoice)
                        .where(
                            Invoice.customer_id == customer_id,
                            Invoice.payment_status.in_(["open", "overdue"]),
                        )
                        .order_by(Invoice.due_date.asc())
                    ).all()
                    open_invoices = [
                        InvoiceSummary(
                            id=inv.id,
                            invoice_number=inv.invoice_number,
                            customer_id=inv.customer_id,
                            company_name=cust.company_name,
                            due_date=inv.due_date.isoformat(),
                            days_overdue=max(0, (today - inv.due_date).days),
                            payment_status=inv.payment_status,
                            amount=float(inv.amount),
                            currency=inv.currency,
                        )
                        for inv in invs
                    ]

                return Customer360Result(
                    customer=CustomerSummary(
                        id=cust.id,
                        company_name=cust.company_name,
                        industry=cust.industry,
                        status=cust.status,
                        account_manager=cust.account_manager,
                        country=cust.country,
                    ),
                    recent_orders=[
                        OrderSummary(
                            id=o.id,
                            order_number=o.order_number,
                            status=o.status,
                            delivery_date=o.delivery_date.isoformat(),
                            order_value=0.0 if redact_finance else float(o.order_value),
                        )
                        for o in orders
                    ],
                    open_invoices=open_invoices,
                    recent_tickets=[
                        TicketSummary(
                            id=t.id,
                            customer_id=t.customer_id,
                            priority=t.priority,
                            status=t.status,
                            summary=t.summary,
                            created_at=t.created_at.isoformat(),
                        )
                        for t in tickets
                    ],
                    finance_fields_redacted=redact_finance,
                ).model_dump()

        return self._run_guarded("get_customer_360", params, _exec)

    def get_overdue_invoices(
        self,
        min_amount: float = 0.0,
        min_days_overdue: int = 1,
    ) -> Dict[str, Any]:
        params = {"min_amount": min_amount, "min_days_overdue": min_days_overdue}

        def _exec() -> Dict[str, Any]:
            today = date.today()
            with self._session_factory() as session:
                stmt = (
                    select(Invoice, Customer.company_name)
                    .join(Customer, Customer.id == Invoice.customer_id)
                    .where(Invoice.payment_status == "overdue")
                    .order_by(Invoice.due_date.asc())
                )
                rows = session.execute(stmt).all()
                filtered: List[InvoiceSummary] = []
                total = Decimal("0.00")

                for inv, comp_name in rows:
                    days_over = max(0, (today - inv.due_date).days)
                    if float(inv.amount) < min_amount or days_over < min_days_overdue:
                        continue
                    total += inv.amount
                    filtered.append(
                        InvoiceSummary(
                            id=inv.id,
                            invoice_number=inv.invoice_number,
                            customer_id=inv.customer_id,
                            company_name=comp_name,
                            due_date=inv.due_date.isoformat(),
                            days_overdue=days_over,
                            payment_status=inv.payment_status,
                            amount=float(inv.amount),
                            currency=inv.currency,
                        )
                    )

                return OverdueInvoicesResult(
                    count=len(filtered),
                    total_overdue_amount=round(float(total), 2),
                    invoices=filtered,
                ).model_dump()

        return self._run_guarded("get_overdue_invoices", params, _exec)

    def run_readonly_sql(self, query: str) -> Dict[str, Any]:
        params = {"query": query}

        def _exec() -> Dict[str, Any]:
            safe_sql = validate_readonly_sql(query)
            with self.engine.connect() as conn:
                result = conn.execute(text(safe_sql))
                columns = list(result.keys())
                fetched = result.fetchmany(self.max_sql_rows + 1)
                truncated = len(fetched) > self.max_sql_rows
                rows_to_return = fetched[: self.max_sql_rows]

                serialized_rows: List[Dict[str, Any]] = []
                for row in rows_to_return:
                    row_dict: Dict[str, Any] = {}
                    for col, val in zip(columns, row):
                        if isinstance(val, Decimal):
                            row_dict[col] = float(val)
                        elif isinstance(val, (date,)):
                            row_dict[col] = val.isoformat()
                        else:
                            row_dict[col] = val
                    serialized_rows.append(row_dict)

                return ReadonlySQLResult(
                    row_count=len(serialized_rows),
                    truncated=truncated,
                    columns=columns,
                    rows=serialized_rows,
                ).model_dump()

        return self._run_guarded("run_readonly_sql", params, _exec)

    def create_ticket_draft(
        self,
        customer_id: int,
        priority: str = "medium",
        summary: str = "",
    ) -> Dict[str, Any]:
        params = {"customer_id": customer_id, "priority": priority, "summary": summary}

        def _exec() -> Dict[str, Any]:
            validated = CreateTicketDraftInput(
                customer_id=customer_id,
                priority=priority,  # type: ignore[arg-type]
                summary=summary,
            )
            with self._session_factory() as session:
                cust = session.get(Customer, validated.customer_id)
                if cust is None:
                    raise ValueError(f"Customer with id={validated.customer_id} not found.")

                ticket = SupportTicket(
                    customer_id=validated.customer_id,
                    priority=validated.priority,
                    status="pending_approval",
                    summary=validated.summary.strip(),
                )
                session.add(ticket)
                session.commit()
                session.refresh(ticket)

                return CreateTicketDraftResult(
                    ticket=TicketSummary(
                        id=ticket.id,
                        customer_id=ticket.customer_id,
                        priority=ticket.priority,
                        status=ticket.status,
                        summary=ticket.summary,
                        created_at=ticket.created_at.isoformat(),
                    )
                ).model_dump()

        return self._run_guarded("create_ticket_draft", params, _exec)

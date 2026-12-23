"""Deterministic database seed script for the Enterprise ERP/CRM database.

Populates:
  - 20 B2B customers across DACH industries
  - 50 orders across statuses
  - 40 invoices (including realistic overdue invoices of varying severity)
  - 25 support tickets
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from sqlalchemy import Engine, func, select  # noqa: E402

from mcp_server.database import build_engine, create_session_factory, init_db  # noqa: E402
from mcp_server.models import Customer, Invoice, Order, SupportTicket  # noqa: E402

COMPANIES = [
    ("Nordlicht Digital GmbH", "SaaS", "active", "Anna Schneider", "Germany"),
    ("RheinWerk Maschinenbau AG", "Manufacturing", "active", "Markus Weber", "Germany"),
    ("AlpenLogistik Solutions GmbH", "Logistics", "at_risk", "Tobias Fischer", "Austria"),
    ("Helvetia MedTech AG", "Healthcare", "active", "Laura Keller", "Switzerland"),
    ("Hanseatic FinSystems GmbH", "FinTech", "active", "Anna Schneider", "Germany"),
    ("Bavaria AutoParts GmbH", "Automotive", "at_risk", "Markus Weber", "Germany"),
    ("ElbeCloud Commerce GmbH", "E-Commerce", "active", "Sophie Brandt", "Germany"),
    ("MainEnergy Grid Systems AG", "Energy", "active", "Tobias Fischer", "Germany"),
    ("SpreeBio Analytics GmbH", "Biotech", "onboarding", "Laura Keller", "Germany"),
    ("Neckar Precision Tools GmbH", "Manufacturing", "active", "Markus Weber", "Germany"),
    ("DonauRetail Group GmbH", "Retail", "at_risk", "Sophie Brandt", "Austria"),
    ("Zuerich CyberDefense AG", "Cybersecurity", "active", "Laura Keller", "Switzerland"),
    ("WeserPort Freight GmbH", "Logistics", "active", "Tobias Fischer", "Germany"),
    ("Taunus Pharma Supply GmbH", "Healthcare", "active", "Anna Schneider", "Germany"),
    ("Isar Robotics GmbH", "Robotics", "onboarding", "Markus Weber", "Germany"),
    ("RuhrSteel Industrial AG", "Manufacturing", "inactive", "Tobias Fischer", "Germany"),
    ("SachsenSolar Energy GmbH", "Energy", "active", "Sophie Brandt", "Germany"),
    ("Bodensee FoodTech GmbH", "FoodTech", "active", "Laura Keller", "Switzerland"),
    ("FrankenMedia Publishing GmbH", "Media", "at_risk", "Sophie Brandt", "Germany"),
    ("BalticShip Maritime GmbH", "Logistics", "active", "Anna Schneider", "Germany"),
]

TICKET_SUMMARIES = [
    "SSO SAML 2.0 callback timeout for EU tenant login",
    "ERP webhook retries failing with HTTP 502 on invoice sync",
    "Request to add two read-only finance analyst seats",
    "Discrepancy on monthly invoice line items for Q3 usage",
    "API rate limit reached during nightly inventory sync",
    "Data residency confirmation needed for Frankfurt region",
    "PDF export formatting truncated on multi-page delivery notes",
    "Urgent: delayed shipment tracking numbers not updating",
    "Question regarding upcoming annual contract renewal terms",
    "Permission error when exporting quarterly VAT summary",
]


def seed_database(engine: Engine, reset: bool = False) -> dict[str, int]:
    """Populate the ERP/CRM database with deterministic sample records."""
    init_db(engine)
    session_factory = create_session_factory(engine)
    rng = random.Random(42)
    today = date.today()

    with session_factory() as session:
        existing_customers = session.scalar(select(func.count(Customer.id))) or 0
        if existing_customers > 0 and not reset:
            return {
                "customers": existing_customers,
                "orders": session.scalar(select(func.count(Order.id))) or 0,
                "invoices": session.scalar(select(func.count(Invoice.id))) or 0,
                "support_tickets": session.scalar(select(func.count(SupportTicket.id))) or 0,
            }

        if reset:
            session.query(SupportTicket).delete()
            session.query(Invoice).delete()
            session.query(Order).delete()
            session.query(Customer).delete()
            session.commit()

        # 1. Insert 20 customers
        customers = [
            Customer(
                company_name=name,
                industry=industry,
                status=status,
                account_manager=am,
                country=country,
            )
            for name, industry, status, am, country in COMPANIES
        ]
        session.add_all(customers)
        session.flush()

        # 2. Insert 50 orders
        order_statuses = ["delivered", "shipped", "processing", "delayed", "cancelled"]
        orders: list[Order] = []
        for idx in range(1, 51):
            cust = customers[(idx - 1) % len(customers)]
            status = order_statuses[rng.randrange(len(order_statuses))]
            delta_days = rng.randint(-60, 30)
            value = Decimal(str(rng.randrange(1500, 48000, 250)))
            orders.append(
                Order(
                    customer_id=cust.id,
                    order_number=f"ORD-2026-{idx:04d}",
                    status=status,
                    delivery_date=today + timedelta(days=delta_days),
                    order_value=value,
                )
            )
        session.add_all(orders)
        session.flush()

        # 3. Insert 40 invoices (15 clearly overdue, 15 paid, 10 open/upcoming)
        invoices: list[Invoice] = []
        for idx in range(1, 41):
            order = orders[idx - 1]
            if idx <= 15:
                payment_status = "overdue"
                due = today - timedelta(days=rng.randint(5, 75))
            elif idx <= 30:
                payment_status = "paid"
                due = today - timedelta(days=rng.randint(10, 90))
            else:
                payment_status = "open"
                due = today + timedelta(days=rng.randint(5, 45))

            invoices.append(
                Invoice(
                    customer_id=order.customer_id,
                    order_id=order.id,
                    invoice_number=f"INV-2026-{idx:04d}",
                    due_date=due,
                    payment_status=payment_status,
                    amount=order.order_value,
                    currency="EUR",
                )
            )
        session.add_all(invoices)

        # 4. Insert 25 support tickets
        priorities = ["low", "medium", "high", "critical"]
        ticket_statuses = ["open", "in_progress", "resolved", "pending_approval"]
        tickets: list[SupportTicket] = []
        for idx in range(1, 26):
            cust = customers[(idx * 3) % len(customers)]
            tickets.append(
                SupportTicket(
                    customer_id=cust.id,
                    priority=priorities[rng.randrange(len(priorities))],
                    status=ticket_statuses[rng.randrange(len(ticket_statuses))],
                    summary=f"{TICKET_SUMMARIES[(idx - 1) % len(TICKET_SUMMARIES)]} (#{idx:02d})",
                )
            )
        session.add_all(tickets)
        session.commit()

        return {
            "customers": len(customers),
            "orders": len(orders),
            "invoices": len(invoices),
            "support_tickets": len(tickets),
        }


def main() -> None:
    engine = build_engine()
    counts = seed_database(engine, reset=True)
    print(f"Database dialect: {engine.dialect.name}")
    print(
        "Seeded successfully -> "
        f"customers={counts['customers']}, "
        f"orders={counts['orders']}, "
        f"invoices={counts['invoices']}, "
        f"support_tickets={counts['support_tickets']}"
    )


if __name__ == "__main__":
    main()

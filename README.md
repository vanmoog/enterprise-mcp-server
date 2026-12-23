# Enterprise MCP Server (ERP/CRM) with RBAC, SQL Guardrails & Audit Logging

A production-oriented **Model Context Protocol (MCP)** server built in Python (`mcp` / `FastMCP`) that connects AI agents (Claude Desktop, Cursor, or custom LLM agents) safely, reproducibly, and audibly to a relational B2B ERP/CRM database (**PostgreSQL 16** with automatic **SQLite** fallback).

---

## Problem Statement

Connecting AI agents directly to enterprise databases introduces severe risks: accidental `DELETE`/`DROP` queries, SQL injection, unauthorized access to financial data across departments, and zero auditability.

**Enterprise MCP Server** solves this by placing a standardized, security-hardened MCP boundary between AI agents and relational business data.

## Architecture

```mermaid
flowchart LR
    A["AI Agent (Claude Desktop / Cursor / Custom)"] -- "MCP (stdio)" --> B["FastMCP Server (Tools, Resources, Prompts)"]
    B --> C["Security Layer: RBAC + Read-Only SQL Guardrail"]
    C -- "Denied / Blocked" --> E["Structured Error (No Stacktrace)"]
    C -- "Allowed" --> D["SQLAlchemy ERP Service"]
    D --> F["PostgreSQL 16 (Docker) / SQLite Fallback"]
    C --> G["Structured JSONL Audit Log (PII-Sanitized)"]
    D --> G
```

---

## Exposed MCP Primitives

### Tools
| Tool | Purpose | Allowed Roles |
| :--- | :--- | :--- |
| `search_customers` | Search customers by company name, industry, or status | `support`, `finance`, `admin` |
| `get_customer_360` | 360-degree view (profile, orders, invoices, tickets; finance fields redacted for `support`) | `support`, `finance`, `admin` |
| `get_overdue_invoices` | List overdue invoices filtered by minimum amount and days overdue | `finance`, `admin` |
| `run_readonly_sql` | Execute strictly validated read-only `SELECT` / `WITH ... SELECT` queries | `finance`, `admin` |
| `create_ticket_draft` | Create a support ticket draft with status `pending_approval` (Human-in-the-Loop) | `support`, `admin` |

### Resources
- `db://schema` — Live introspected relational schema (tables, columns, types, PKs, FKs).
- `policy://escalation-rules` — Internal dunning tiers, at-risk customer rules, and HITL governance policy.

### Prompts
- `customer_risk_briefing` — Structured executive risk analysis workflow for a specific customer.
- `weekly_finance_summary` — Structured weekly management report on overdue receivables.

---

## Security Model

- **Strict Read-Only SQL Guardrail (`src/mcp_server/security.py`):** Only single `SELECT` (or `WITH ... SELECT`) queries pass. Blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `TRUNCATE`, `PRAGMA`, `ATTACH`, SQL comments (`--`, `/* */`), and multi-statement `;` injections.
- **Role-Based Access Control (RBAC):** Controlled via `MCP_USER_ROLE` (`support`, `finance`, `admin`). Unauthorized calls return structured `RBAC_DENIED` responses and never expose Python stack traces.
- **Human-in-the-Loop (HITL):** Write operations (`create_ticket_draft`) always persist with `status = "pending_approval"`.
- **Structured JSON Audit Logging:** Every tool call is appended as JSONL (`audit_logs/mcp_audit.jsonl`) with UTC timestamp, role, tool name, PII-sanitized parameters, latency (`ms`), and status (`allowed` / `denied` / `error`).

---

## Quickstart

### 1. Local Setup (Zero-Config SQLite Fallback)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# Seed sample ERP/CRM database (20 customers, 50 orders, 40 invoices, 25 tickets)
python scripts/seed_db.py

# Run linter and full functional + security test suite
ruff check src scripts tests
pytest -v
```

### 2. Optional: Production-Like PostgreSQL 16 via Docker Compose

```bash
cp .env.example .env
docker compose up -d
# Set DATABASE_URL=postgresql+psycopg2://mcp_user:change_me_local_dev@localhost:5434/enterprise_erp in .env
python scripts/seed_db.py
```

### 3. Test Interactively with the Official MCP Inspector

```bash
# Using the installed mcp CLI (or npx @modelcontextprotocol/inspector)
mcp dev src/mcp_server/server.py
# Or via Node/npx:
npx @modelcontextprotocol/inspector python src/mcp_server/server.py
```

---

## Client Configuration (`claude_desktop_config.json` / Cursor)

Drop this snippet into your Claude Desktop or Cursor MCP configuration (replace paths with your local checkout):

```json
{
  "mcpServers": {
    "enterprise-erp": {
      "command": "C:/Users/iamva/Desktop/antigravity/enterprise-mcp-server/.venv/Scripts/python.exe",
      "args": [
        "-m",
        "mcp_server.server"
      ],
      "env": {
        "PYTHONPATH": "C:/Users/iamva/Desktop/antigravity/enterprise-mcp-server/src",
        "MCP_USER_ROLE": "finance",
        "DATABASE_URL": ""
      }
    }
  }
}
```

---

## MCP Inspector Demo Screenshot

> *Add a screenshot showing an MCP Inspector tool call (e.g., `get_overdue_invoices` or a blocked `DROP TABLE` guardrail test) and its structured JSON response:*
> `![MCP Inspector Tool Execution](docs/screenshots/mcp_inspector_demo.png)`

# Refund Approval Agent ⚡
### LangGraph StateGraph &middot; Human-in-the-Loop Review &middot; Durable Checkpoint Persistence

[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-purple.svg)](https://langchain-ai.github.io/langgraph/)
[![Docker](https://img.shields.io/badge/Docker-compose-2496ED.svg)](https://www.docker.com/)

An automated refund decision workflow powered by **LangGraph** and **FastAPI**. Small refunds (amounts below or equal to a configurable threshold, default `$100.00`) are evaluated and issued automatically. Large refunds exceeding the threshold automatically **pause** at a gate interrupt, awaiting review from a human finance reviewer. Reviewers can **Approve as Drafted**, **Edit Amount / Reason**, or **Reject**. All state checkpoints and audit records are durably saved to a persistent SQLite volume, allowing pending runs to survive full system restarts without data loss.

---

## 🏛 Architecture Diagram

The refund processing lifecycle is built as a stateful directed acyclic graph (DAG) using LangGraph:

```mermaid
flowchart TD
    Start(["Support signs in and submits POST /refunds"]) --> Intake[Node 1: intake\nValidate order & fetch customer data]
    Intake --> Assess[Node 2: assess\nAI/rule engine drafts decision, amount & reason]
    Assess --> Gate{Node 3: gate\nDrafted amount > Threshold?}
    
    Gate -- "No (<= $100.00)\nResolve automatically" --> Execute
    
    Gate -- "Yes (> $100.00)\nTrigger interrupt()" --> Paused[⏸ Paused at Checkpoint\nStatus: pending_approval\nSaved to Persistent DB]
    
    Paused -.-> Reviewer(["Finance signs in and reviews"])
    Reviewer -- "POST /refunds/{id}/decision\nCommand(resume=decision)" --> Resume[Resume Gate Execution]
    
    Resume -- "Approve / Edit / Reject" --> Execute[Node 4: execute\nRecord in mock payments table &\nwrite finance audit log]
    
    Execute --> Notify[Node 5: notify\nDraft customer notification message]
    Notify --> Finished([End / HTTP Response])

    subgraph Storage ["Persistent Volume (/data/refunds.db)"]
        Checkpointer[(LangGraph Checkpoints & Writes)]
        Orders[(Mock Orders Table)]
        Refunds[(Refund Requests)]
        Payments[(Payments Table)]
        AuditLog[(Finance Audit Trail)]
    end

    Gate <--> Checkpointer
    Resume <--> Checkpointer
    Execute --> Payments
    Execute --> AuditLog
    Intake <--> Orders
    Assess <--> Refunds
```

### Graph Execution Steps:
1. **`intake`**: Reads the incoming request (`order_id`, `requested_amount`, `reason`) and validates against the mock orders database (`orders` table). Retrieves customer profile and order line items.
2. **`assess`**: Drafts a recommended decision (`approve`, `partial`, `deny`), recommended amount, and explanatory reason. Checks order limits and flags policy violations or risk keywords.
3. **`gate`**: Compares drafted amount against `APPROVAL_THRESHOLD` (default `$100.00`).
   - If **`<= threshold`**: Resolves the draft as `automated_agent` and continues immediately to `execute`.
   - If **`> threshold`**: Triggers `interrupt(...)`. LangGraph checkpoints the current state to the persistent SQLite database, and the execution suspends.
   - Upon resumption with `Command(resume=payload)` (`approve`, `edit`, or `reject`), evaluates the human input and sets the final amount and decider to the human reviewer.
4. **`execute`**: If approved, records a completed transaction in the mock `payments` table. Records an audit entry in the `audit_logs` table (`who decided what and when`).
5. **`notify`**: Formats a personalized customer notification message containing final decision status, credit timeline, or rejection explanation.

---

## 🚀 Quickstart & How to Run Locally

### Prerequisites
- Python 3.11+ or 3.12+
- Node.js and npm for the local React build
- `pip` or `uv`

### 1. Clone the repository
```bash
git clone https://github.com/<your-username>/refund-approval-agent.git
cd refund-approval-agent
```

### 2. Set up virtual environment and install dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment
```bash
cp .env.example .env
```
Set distinct, strong passwords for `SUPPORT_PASSWORD` and `FINANCE_PASSWORD` in
the untracked `.env` file. The default usernames are `support` and `finance`.
Give the credentials to different operators. For an offline demo, set
`LLM_PROVIDER=rules` and leave the Gemini credentials blank.

### 4. Run the application
```bash
npm --prefix frontend ci
npm --prefix frontend run build
uvicorn app.api:app --host 0.0.0.0 --port 8000 --reload
```

The application is now live at:
- **Interactive Review UI**: [http://localhost:8000/](http://localhost:8000/)
- **API Documentation (Swagger)**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Health Check**: [http://localhost:8000/health](http://localhost:8000/health)

### Try the review workflow

Sign in as **support** and choose **New refund**. After you select an order, its
products, quantities, and line prices appear above the description field. Use
the product name from the list when entering what the customer reported, then
enter the amount they requested.
Drafts above the configured threshold wait in the review queue. Drafts at or below
the threshold resolve automatically.

Open **My requests** to track the status. Sign in as **finance** in a separate
browser session to review the pending draft. Choose **Approve**, **Edit**, or
**Reject**. The audit entry uses the signed-in finance identity. An edit can
update the amount, the reason, or both. **Decision history** shows the outcome, reviewer, and timestamp.
Open **View details** to read the final reason and customer message draft.
Decision details show the original request, drafted amount, final refund, and
assessment source. A rejected request keeps the requested amount in its record
and shows a final refund of `$0.00`.

The sandbox stores mock payments in SQLite and drafts customer messages.
Support can read its own requests. Finance can access the review queue and audit
history. The API checks these permissions and blocks a reviewer from deciding a
request recorded under the same identity. Requests created before sign-in was
introduced remain available to finance with no requester assigned.

---

## 🐳 How to Deploy with Docker & Docker Compose

The application is fully containerized and configured with a **persistent Docker volume** so pending refund checkpoints survive restarts:

```bash
# Build and start container in background
docker compose up -d --build

# View container logs
docker compose logs -f

# Verify health status
curl -s http://localhost:8000/health | jq .
```

For the public submission, clone the repository on a Docker host, configure the
untracked `.env`, and start the app with `docker compose up -d --build`. Put the
service behind an HTTPS reverse proxy that forwards the original Host header. Set
`SESSION_COOKIE_SECURE=true` and keep direct access to port 8000 restricted to
the proxy. Confirm `/health` on the public URL. Share the reviewer credentials
privately with your mentor and keep the host and database volume running until
grading is complete.

To restart without losing pending refunds:
```bash
docker compose restart
```

To shut down while preserving volume data:
```bash
docker compose down
# (Volume refund_data remains intact)
```

---

## 🧪 How to Run the Tests

The automated test suite covers the graph workflow, API routes, edge cases, and durable restart persistence:

```bash
# Run pytest with verbose output
LLM_PROVIDER=rules pytest -v
```

### Test Coverage Highlights:
- `tests/test_graph.py`:
  - `test_small_refund_auto_approved`: Validates amount `<= 100` auto-approves with `automated_agent`.
  - `test_large_refund_interrupted_and_approved`: Validates amount `> 100` interrupts and resumes with approval.
  - `test_large_refund_edited_by_human`: Validates human adjustment of amount (e.g. `$120` &rarr; `$80`) and reason.
  - `test_large_refund_rejected_by_human`: Validates human rejection (`$0.00` payment, rejection audit log).
- `tests/test_persistence.py`:
  - `test_pending_refund_survives_restart`: Pauses a large refund, completely closes database connection and destroys all in-memory graph objects, re-initializes from disk storage, and verifies the pending refund can be queried and resumed.
- `tests/test_api.py`:
  - Validates all REST endpoints (`/health`, `/orders`, `/refunds`, `/refunds/pending`, `/refunds/{id}/decision`, `/audit-logs`, `/`).

---

## ⚙️ How to Set the Approval Threshold

The approval threshold controls the dollar amount above which a refund requires human approval.

### Method 1: Environment Variable (`.env` or shell)
Edit `.env`:
```ini
APPROVAL_THRESHOLD=100.0
```
Or export directly:
```bash
export APPROVAL_THRESHOLD=150.0
```

### Method 2: Docker Compose
In `docker-compose.yml`:
```yaml
environment:
  - APPROVAL_THRESHOLD=100.0
```
Or set before starting:
```bash
APPROVAL_THRESHOLD=200.0 docker compose up -d
```

---

## 📋 Sample of the Finance Audit Log

Finance requires a permanent record of **who decided what and when**. The audit log records decisions from both the automated agent and human reviewers.

### Sample API Response (`GET /audit-logs`):
```json
[
  {
    "audit_id": "AUD-6B9E2A01",
    "refund_id": "REF-7A1C8E90",
    "order_id": "ORD-1002",
    "action": "rejected",
    "decider": "finance",
    "decided_amount": 0.0,
    "decided_reason": "Return request is outside policy limit (exceeds 30 days).",
    "timestamp": "2026-11-23T12:05:40.128450Z",
    "details": {
      "requested_by": "support",
      "review_action": "reject",
      "assessment_source": "rules",
      "requested_amount": 350.0,
      "requested_reason": "Changed my mind after 90 days",
      "payment_id": null,
      "payment_status": "no_payment_rejected"
    }
  },
  {
    "audit_id": "AUD-F4C90812",
    "refund_id": "REF-3D8B41E2",
    "order_id": "ORD-1004",
    "action": "approved",
    "decider": "hardware_lead",
    "decided_amount": 80.0,
    "decided_reason": "Partial refund approved: replacement keycaps issued, 33% retained.",
    "timestamp": "2026-11-23T12:04:15.890123Z",
    "details": {
      "requested_amount": 120.0,
      "requested_reason": "Keyboard spacebar sticky",
      "payment_id": "PAY-8F21B904",
      "payment_status": "completed"
    }
  },
  {
    "audit_id": "AUD-C1A5799D",
    "refund_id": "REF-9B4E63F1",
    "order_id": "ORD-1003",
    "action": "approved",
    "decider": "finance_sarah",
    "decided_amount": 175.0,
    "decided_reason": "Approved within standard return policy for reason: 'Office chair tilt lock broken'.",
    "timestamp": "2026-11-23T12:02:50.412890Z",
    "details": {
      "requested_amount": 175.0,
      "requested_reason": "Office chair tilt lock broken",
      "payment_id": "PAY-4A99D812",
      "payment_status": "completed"
    }
  },
  {
    "audit_id": "AUD-89B0E5D4",
    "refund_id": "REF-1A2B3C4D",
    "order_id": "ORD-1005",
    "action": "approved",
    "decider": "automated_agent",
    "decided_amount": 45.0,
    "decided_reason": "Approved within standard return policy for reason: 'Customer changed mind before opening'.",
    "timestamp": "2026-11-23T12:00:22.109845Z",
    "details": {
      "requested_amount": 45.0,
      "requested_reason": "Customer changed mind before opening",
      "payment_id": "PAY-1C2D3E4F",
      "payment_status": "completed"
    }
  }
]
```

### Audit Log Field Summary:
| Timestamp | Refund ID | Order ID | Decision | Decider (Who) | Amount | Reason (What & Why) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `12:05:40` | `REF-7A1C8E90` | `ORD-1002` | `rejected` | `finance_reviewer` | **$0.00** | Exceeds 30-day policy limit |
| `12:04:15` | `REF-3D8B41E2` | `ORD-1004` | `approved` | `hardware_lead` | **$80.00** | Partial refund approved ($40 retained) |
| `12:02:50` | `REF-9B4E63F1` | `ORD-1003` | `approved` | `finance_sarah` | **$175.00** | Chair defect confirmed |
| `12:00:22` | `REF-1A2B3C4D` | `ORD-1005` | `approved` | `automated_agent` | **$45.00** | Standard return policy (<= $100 auto) |

---

## 🧠 Deep Dive: How the Interrupt Works & Why a Normal Function Call Cannot Do This

### 1. The Temporal Mismatch of Human-in-the-Loop
A typical synchronous function call (`def process_refund(...)`) executes sequentially on a single CPU thread. In automated operations, standard tasks take milliseconds. However, human review introduces **indeterminate latency**: a finance manager might review a refund in 2 minutes, 4 hours, or 3 days.

If you attempt this with standard function calls or blocking loops:
- **Thread Starvation & Memory Leaks**: Holding an execution thread open (e.g., `time.sleep()` or waiting on an in-memory queue/future) locks server thread workers and consumes active stack memory.
- **HTTP Socket Timeout**: The HTTP client initiating `POST /refunds` drops connection after 30–60 seconds with `504 Gateway Timeout`.
- **Zero Fault Tolerance**: If the server restarts, crashes, deploys a new build, or re-scales, the entire in-memory call stack is destroyed. The refund run is lost forever.

### 2. How LangGraph's Durable `interrupt()` Works
LangGraph separates **execution state** from **runtime processes**:
1. When the `gate` node encounters an amount exceeding the threshold, it calls `interrupt(payload)`.
2. Rather than blocking the thread, LangGraph intercepts the execution, captures the snapshot of all state keys (`order`, `drafted_amount`, `reason`), and commits this checkpoint into SQLite via `SqliteSaver`.
3. The HTTP request immediately completes, returning `201 Created` with `status: "pending_approval"`. The Python thread is freed immediately back to the server pool.
4. The database records `status: "pending_approval"`, and the LangGraph checkpointer marks the pending task as waiting at the `gate` node.

### 3. Re-Entrant Resumption without Redundant Work
When the human reviewer takes action via `POST /refunds/{id}/decision`:
1. The endpoint fetches the graph state by `thread_id`.
2. It calls `graph.invoke(Command(resume=decision_payload), config)`.
3. LangGraph reconstructs the graph state from the checkpoint database and injects `decision_payload` as the return value of the `interrupt()` expression inside `gate`.
4. Execution **resumes directly from the gate node**. Earlier nodes (`intake` and `assess`) are **not re-run**, ensuring idempotency and avoiding duplicate API calls or re-drafting.
5. Execution proceeds smoothly to `execute` (recording the payment and audit log) and `notify` (generating customer message).

---

## Screen recording

Use the [demo script](REFUND_DEMO_SCRIPT.md) for a 5–8 minute walkthrough and
the [project and LLM guide](REFUND_PROJECT_AND_LLM.md) for the architecture
explanation. Record the deployed URL in 1080p with your own voice. Review the
first 20 seconds for audio and keep credentials and API keys off camera.

---

## 📡 API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Web UI review dashboard with pending queue & audit log |
| `POST` | `/auth/login` | Signs in a support or finance account and sets a session cookie |
| `GET` | `/auth/me` | Returns the signed-in username and role |
| `POST` | `/auth/logout` | Revokes the current session |
| `GET` | `/health` | Healthcheck endpoint (`status`, `threshold`, `database`) |
| `POST` | `/refunds` | Starts a refund workflow run for support |
| `GET` | `/refunds/pending` | Lists runs waiting for finance review |
| `POST` | `/refunds/{id}/decision` | Submits a finance decision (`approve`, `edit`, `reject`) |
| `GET` | `/refunds` | Lists the requester’s own refunds or all refunds for finance |
| `GET` | `/refunds/{id}` | Gets a specific refund request |
| `GET` | `/audit-logs` | Finance audit log (who decided what and when) |
| `GET` | `/orders` | Mock orders database catalog |

---

## 🔒 Security & Secrets Note
This repository contains **no hardcoded secrets or API keys**. All configuration is loaded from environment variables or sensible offline mock defaults.

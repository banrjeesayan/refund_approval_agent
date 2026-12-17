# Refund Approval Agent

Refund Desk is a sandbox for support and finance teams to process refund requests. Support submits a request against a mock order. The app drafts a decision, a refund amount, and a reason. Drafts above the approval threshold go to finance for review. Other drafts are resolved automatically. Every final decision has an audit entry and a customer message draft. Approved refunds are recorded as simulated payments in SQLite, and staff can copy the message draft for manual follow-up.

[GitHub repository](https://github.com/banrjeesayan/refund_approval_agent)

## Technology stack

| Tool or library | Where it is used |
| --- | --- |
| Python and FastAPI | The backend serves the dashboard and REST API. Uvicorn runs the web server. See [app/api.py](app/api.py). |
| Pydantic and Pydantic Settings | Validate API payloads, require positive amounts in whole-cent increments, and load configuration from environment variables or `.env`. See [app/models.py](app/models.py) and [app/config.py](app/config.py). |
| React and React DOM | Render sign-in, refund intake, the finance queue, and decision details. The browser calls the backend using the Fetch API. See [frontend/](frontend/). |
| Jinja2, Node.js, npm, and esbuild | Jinja2 serves the HTML shell. npm installs frontend dependencies, and esbuild bundles the React app for FastAPI to serve. See [app/templates/index.html](app/templates/index.html) and [frontend/package.json](frontend/package.json). |
| LangGraph and `langgraph-checkpoint-sqlite` | Run the refund workflow and persist its state using `SqliteSaver` so finance can resume a pending request. See [app/graph.py](app/graph.py). |
| Google Gemini API and `google-genai` | Optionally generate the refund assessment. The default model is `gemini-2.5-flash`. Local Python rules handle offline operation and fallback. See [app/graph.py](app/graph.py). |
| SQLite and Python's `sqlite3` | Store seeded mock orders, refund requests, simulated payments, finance audit entries, and session token hashes. LangGraph keeps its checkpoints in the same database file. See [app/database.py](app/database.py) and [app/auth.py](app/auth.py). |
| pytest and HTTPX | Exercise API routes through FastAPI's TestClient and verify graph behavior and restart persistence. See [tests/](tests/). |
| Docker and Docker Compose | Build the frontend and Python service, expose the web app, and keep the SQLite database on a named volume. See [Dockerfile](Dockerfile) and [docker-compose.yml](docker-compose.yml). |

## Architecture diagram

```mermaid
flowchart TD
    Support["Support dashboard"] -->|"POST /refunds"| API["FastAPI"]
    API --> Intake["intake · Load the mock order"]
    Intake --> Assess["assess · Draft decision, amount, and reason"]
    Assess <-->|"Optional model call"| Gemini["Google Gemini API"]
    Assess --> Gate{"gate · Drafted amount above the threshold?"}
    Gate -->|"At or below threshold"| Execute["execute · Save final decision, audit entry, and any mock payment"]
    Gate -->|"Above threshold"| Pause["Pause with pending_approval"]
    Pause -->|"Save graph state"| DB[("SQLite · orders, requests, payments, audit, sessions, checkpoints")]
    Pause --> Finance["Finance dashboard · Approve, edit, or reject"]
    Finance -->|"POST /refunds/{refund_id}/decision"| Resume["FastAPI · Resume saved graph run"]
    DB -->|"Load checkpoint"| Resume
    Resume --> Execute
    Execute --> DB
    Execute --> Notify["notify · Save customer message draft"]
```

## How the application works

1. **Intake.** A support operator selects a mock order in the dashboard and enters the requested amount and the customer's reported issue. The form shows the line items so the operator can name the relevant product in the description. API clients can also supply an `item_sku`. FastAPI checks the order and, when a SKU is supplied, verifies that it belongs to the order and that the requested amount fits within the item total. The graph then loads the order.
2. **Assessment.** Gemini or local rules propose `approve`, `partial`, or `deny`, with a suggested amount and reason. The app saves the draft and its source with the request.
3. **Approval gate.** The app compares the **drafted amount** with `APPROVAL_THRESHOLD` (default **$100.00**). A draft at or below the threshold resolves as `automated_agent`. A denial records a $0.00 refund. A draft above the threshold returns `pending_approval` and appears in the finance queue.
4. **Execution.** After an automatic or finance decision, the app commits the final outcome, audit entry, and any approved mock payment in one SQLite transaction. A rejected request keeps its original requested amount in the record and shows a final refund of $0.00.
5. **Customer message.** The app formats and saves a text draft in `customer_message`. An approval draft includes the final amount and reason. A rejection draft tells the customer how to follow up. Staff can open **View details** and select **Copy draft**. Message delivery is manual.

### How the Google Gemini API is used

When `LLM_PROVIDER=gemini` and a Gemini key is configured, the `assess` step calls `client.models.generate_content()` through the Google Gen AI SDK. The prompt includes the mock order details, the customer's reported issue, the requested amount, and the selected item when available. Gemini returns JSON with `decision`, `amount`, and `reason`.

Python checks the decision label, the proposed amount, and the reason. It caps the amount at the lower of the customer's request and order total, rounds to cents, and sets denials to $0.00. A valid model assessment is recorded as `gemini`. If the configured Gemini mode has no key or all configured keys fail to return a usable result, local rules take over and the source is recorded as `rules_fallback`. Set `LLM_PROVIDER=rules` to use the local amount and keyword rules directly. That mode records the source as `rules`.

### How finance review resumes a refund

Support can submit and track its own requests. Finance can review pending drafts and read decision history. Separate logins set an HTTP-only session cookie, and the backend records the signed-in finance username in the audit log.

For drafts above the threshold, the `gate` node calls LangGraph's `interrupt()`. The checkpointer saves the graph state using the refund ID as its `thread_id`. The API returns the pending request, so the browser can close while the draft waits for finance. A restart can recover the pending run from the same SQLite file.

When a reviewer submits a decision, the API resumes that run with `Command(resume=...)`. LangGraph re-enters the gate with the saved draft and continues to execution and notification.

| Finance action | Result |
| --- | --- |
| **Approve** | Use the drafted amount and reason. |
| **Edit** | Update the amount, reason, or both, then approve. The final amount must stay within the request and order total. |
| **Reject** | Record a rejection with a final refund of $0.00. |

See the [project and LLM guide](REFUND_PROJECT_AND_LLM.md) for a longer walkthrough.

## Run locally

Use Python 3.12 and Node.js 24 with npm to match the Docker build.

```bash
git clone https://github.com/banrjeesayan/refund_approval_agent.git
cd refund_approval_agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set different passwords for `SUPPORT_PASSWORD` and `FINANCE_PASSWORD` in `.env`. The default usernames are `support` and `finance`. Set `LLM_PROVIDER=rules` for the offline walkthrough. To try Gemini, set `LLM_PROVIDER=gemini` and supply `GEMINI_API_KEY` in `.env`.

```bash
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn app.api:app --host 0.0.0.0 --port 8000 --reload
```

Open the [dashboard](http://localhost:8000/), [Swagger API documentation](http://localhost:8000/docs), or [health endpoint](http://localhost:8000/health).

### Try both approval paths

Use offline rules and the default $100 threshold for these examples.

1. Sign in as **support**. Choose **New refund** and submit $45 for `ORD-1005` with the reason “Customer changed mind before opening.” **My requests** shows an automatic approval.
2. Submit $120 for `ORD-1004` with the reason “Mechanical Gaming Keyboard arrived damaged.” **My requests** shows that it is awaiting finance.
3. Sign in as **finance** in a separate browser session. In **Review queue**, choose **Edit** for the $120 draft, set the amount to $80, and enter “Approved a refund for the damaged keyboard.”
4. Open **Decision history** and view the refund details to see the $120 request, the $80 final refund, the reviewer, and the customer message draft.

## Deploy with Docker Compose

Clone the repository on a Docker host, copy `.env.example` to `.env`, and set the role passwords and assessment mode as described above. Start the service from the repository root.

```bash
docker compose up -d --build
docker compose logs -f
```

Check it in a separate terminal.

```bash
curl -fsS http://localhost:8000/health
```

Compose stores the database at `/data/refunds.db` inside the `refund_data` volume. Pending requests can be resumed after `docker compose restart`. A regular `docker compose down` retains the named volume for a future startup.

For a hosted submission, use an HTTPS reverse proxy that forwards the original `Host` header. Set `SESSION_COOKIE_SECURE=true`, restrict direct access to port 8000 to the proxy, and check `/health` on the deployed URL. Share the URL with your mentor and send the sign-in credentials privately.

## Run the tests

After installing the Python dependencies, run the test suite in the same virtual environment.

```bash
LLM_PROVIDER=rules APPROVAL_THRESHOLD=100.0 python -m pytest -v
```

| Test file | Coverage |
| --- | --- |
| [tests/test_graph.py](tests/test_graph.py) | Automatic approval, interruption, and resumption after finance approves, edits, or rejects. |
| [tests/test_api.py](tests/test_api.py) | API responses, role permissions, request validation, threshold equality, and audit output. |
| [tests/test_persistence.py](tests/test_persistence.py) | A refund pauses, survives reopening the database, and resumes from its saved checkpoint. |

## Set the approval threshold

Set `APPROVAL_THRESHOLD` in USD in `.env`. For example, the following setting sends drafts above $150.00 to finance and resolves drafts at or below $150.00 automatically.

```dotenv
APPROVAL_THRESHOLD=150.0
```

Restart Uvicorn to reload the setting. With Compose, run `docker compose up -d` to apply the new container environment. Previously submitted runs retain the threshold saved with their graph state. Check the current setting at [`/health`](http://localhost:8000/health).

## Sample audit log

`GET /audit-logs` returns decision records for finance. Each entry records the decision time, final amount, reason, and who made the decision. The `details` object also records the original request, drafted amount, assessment source, review action, and simulated payment reference. Here is a sample from the $120 request that finance edits to $80.

```json
[
  {
    "audit_id": "AUD-F4C90812",
    "refund_id": "REF-3D8B41E2",
    "order_id": "ORD-1004",
    "action": "approved",
    "decider": "finance",
    "decided_amount": 80.0,
    "decided_reason": "Approved a refund for the damaged keyboard.",
    "timestamp": "2026-11-23T12:04:15.890123+00:00",
    "details": {
      "requested_by": "support",
      "requested_amount": 120.0,
      "requested_reason": "Mechanical Gaming Keyboard arrived damaged",
      "item_sku": null,
      "issue_type": null,
      "drafted_amount": 120.0,
      "drafted_reason": "Approved within standard return policy for reason: 'Mechanical Gaming Keyboard arrived damaged'.",
      "assessment_source": "rules",
      "review_action": "edit",
      "payment_id": "PAY-8F21B904",
      "payment_status": "completed"
    }
  }
]
```

## REST API reference

The dashboard calls the FastAPI endpoints below. Sign in through `POST /auth/login` and reuse the session cookie for authenticated requests. The Google Gemini API call, when enabled, runs in the backend during assessment.

| Method and endpoint | Access | Purpose |
| --- | --- | --- |
| `GET /` | Public | Load the React dashboard. |
| `GET /docs` | Public | Open the interactive API reference. |
| `GET /health` | Public | Check database connectivity and the configured threshold. |
| `POST /auth/login` | Public | Sign in and receive a session cookie. |
| `GET /auth/me` | Signed in | Return the session's username and role. |
| `POST /auth/logout` | Current session | Revoke the session and clear its cookie. |
| `GET /orders` | Signed in | Load the seeded mock orders and line items. |
| `POST /refunds` | Support | Validate the request, start the graph, and return the new refund record. |
| `GET /refunds` | Signed in | List a support operator's own requests or all requests for finance. |
| `GET /refunds/{refund_id}` | Requester or finance | Get the original request, assessment, and any final decision and message draft. |
| `GET /refunds/pending` | Finance | List drafts waiting for a reviewer. |
| `POST /refunds/{refund_id}/decision` | Finance | Approve, edit, or reject a draft and resume the saved run. |
| `GET /audit-logs` | Finance | Read completed decisions and their audit details. |

### Example request bodies

Send the following JSON to `POST /refunds` as support.

```json
{
  "order_id": "ORD-1004",
  "amount": 120.0,
  "reason": "Mechanical Gaming Keyboard arrived damaged"
}
```

Use the returned `refund_id` in `POST /refunds/{refund_id}/decision`. Send the following JSON as finance.

```json
{
  "action": "edit",
  "amount": 80.0,
  "reason": "Approved a refund for the damaged keyboard."
}
```

## Configuration and secrets

Use [`.env.example`](.env.example) as the configuration template. The example leaves password and Gemini key values blank. Keep actual values in your local `.env` or the host's environment variables. Git and Docker both exclude the local `.env`.

## Screen recording

Use the [demo script](REFUND_DEMO_SCRIPT.md) for a 5–8 minute walkthrough and
the [project and LLM guide](REFUND_PROJECT_AND_LLM.md) for the architecture
explanation. Record the deployed URL in 1080p with your own voice. Review the
first 20 seconds for audio and keep credentials and API keys off camera.

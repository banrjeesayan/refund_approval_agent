# How the Refund Approval Agent works

Refund Desk is a sandbox for submitting refund requests, reviewing higher-value drafts, and recording final decisions for finance. The app records approved amounts as mock payments in SQLite and generates a customer message draft.

## System overview

| Component | Responsibility |
| --- | --- |
| React | Shows products after an order is selected, collects the customer's description and requested amount, and displays the review queue and decision history. |
| FastAPI | Validates requests, starts or resumes refund runs, and serves the dashboard's data. |
| LangGraph | Runs the five workflow steps. Its SQLite checkpointer saves the state when a request pauses for review. |
| Gemini or offline rules | Produces the draft decision, suggested amount, and reason. |
| SQLite | Stores orders, refund requests, mock payments, audit entries, and graph checkpoints. |

```mermaid
flowchart TD
    A["Support signs in and submits a request"] --> B["intake · Look up the order"]
    B --> C["assess · Draft decision, amount, and reason"]
    C --> D{"Drafted amount above threshold?"}
    D -->|Yes| E["Save checkpoint and wait for finance review"]
    E --> F["Approve, edit, or reject"]
    D -->|No| G["Resolve the draft automatically"]
    F --> H["execute · Record decision and any mock payment"]
    G --> H
    H --> I["notify · Prepare customer message draft"]
```

## A refund run step by step

1. **Intake.** The operator selects an order, checks its line items, and enters what the customer reported and how much they requested. Selecting an order fills in the product list. The operator supplies the actual refund reason. FastAPI checks that the order exists, and the graph loads the order for assessment.
2. **Assess.** Gemini or the offline rules engine proposes `approve`, `partial`, or `deny`, with a suggested amount and reason. The app saves the draft and its assessment source with the request.
3. **Gate.** The backend compares the **drafted amount** with `APPROVAL_THRESHOLD`, which defaults to **$100.00**. A draft above the limit enters `pending_approval`. A draft at or below it resolves automatically. An automated denial records a final refund of **$0.00**.
4. **Execute.** The app saves the final decision and audit entry. It also adds a mock payment when there is an approved amount greater than zero. These writes share one database transaction.
5. **Notify.** The backend formats a message draft using the final outcome. The **Decision details** panel shows the original report, requested amount, drafted amount, final refund, decider, and message draft. **Copy draft** copies the text for the operator.

## How Gemini drafts an assessment

With `LLM_PROVIDER=gemini` and configured credentials, the backend calls the model named by `GEMINI_MODEL`. The app defaults to `gemini-2.5-flash`.

1. **Build the prompt.** Include order information such as the products, order total, currency, and status. Add the requested amount, customer statement, and drafting guidelines. The prompt treats the statement as the customer's account of what happened.
2. **Request a JSON response.** Gemini returns a decision, a proposed amount, and a short reason. A possible response for a damaged chair is shown below.
3. **Validate the response.** Python checks the decision label, amount, and reason. It caps the proposed amount at the lower of the request and order total, rounds to cents, and sets the amount to zero on a denial.
4. **Record the source.** A valid model response is stored as **Gemini**. When Gemini is configured and there are no credentials or no valid responses, the app uses its local rules and records **Rules fallback**. Running with `LLM_PROVIDER=rules` records **Offline rules**.

```json
{
  "decision": "approve",
  "amount": 175.00,
  "reason": "The customer reports a cracked chair leg upon delivery."
}
```

The model assesses the reported claim using the supplied order information. A person can verify what actually happened using evidence such as photos or support records. The offline engine uses simple conditions such as the order total and keyword checks. Payment recording and the threshold check happen in backend code.

## What happens during human review

Support submits and tracks its own requests. Finance reviews pending requests
using a separate login. The API blocks self-review, and the audit uses the
signed-in finance username for the decision. SQLite stores expiring session
tokens as hashes and records the submitter with the request.

LangGraph uses the refund ID as the run identifier. When `gate` calls `interrupt()`, the SQLite checkpointer preserves the draft. The decision endpoint resumes that same run with `Command(resume=...)`. Intake and assessment are already complete.

| Reviewer action | Result |
| --- | --- |
| **Approve** | Use the drafted amount and reason. |
| **Edit** | Update the amount, reason, or both. The API checks that the approved amount stays within the request and order total. |
| **Reject** | Record a rejection and a final amount of $0.00. |

Finance can see the reviewer or automated agent, outcome, final amount, reason, and time in the audit trail. A pending request can be resumed after a restart when the application uses the same database volume.

## Main API routes

| Method and route | Purpose |
| --- | --- |
| `POST /auth/login` | Sign in and receive a session cookie. |
| `POST /refunds` | Submit an order ID, requested amount, and customer reason. |
| `GET /orders` | Load the mock orders and their products. |
| `GET /refunds/pending` | List requests waiting for human review. |
| `POST /refunds/{id}/decision` | Submit a review action and resume the paused run. |
| `GET /refunds/{id}` | Open the saved request, draft, and decision details. |
| `GET /audit-logs` | Load finance decision records. |

Open [API documentation](http://localhost:8000/docs) while the app is running. See [the demo script](REFUND_DEMO_SCRIPT.md) for the click-by-click walkthrough and narration.

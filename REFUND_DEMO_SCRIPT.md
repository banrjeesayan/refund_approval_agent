# Refund Approval Agent demo script

**Run time:** About 6 minutes  
**Format:** Follow each **On screen** instruction and read the **Say** text aloud.

## 1. Start the demo · 0:00–0:45

For rehearsal, configure two distinct passwords in `.env` and start the app
from the project folder. Open [Refund Desk](http://localhost:8000/) in two
separate browser sessions. Sign in as support in one and finance in the other.
For the submitted recording, use the public HTTPS URL, record at 1080p with
your own voice, and check the first 20 seconds of playback. Keep credentials
and API keys off camera.

```bash
LLM_PROVIDER=rules APPROVAL_THRESHOLD=100 docker compose up --build -d
```

This uses the offline rules engine so the walkthrough produces consistent results. If the queue already has entries, use the order ID and the refund ID shown after submission to identify your new requests.

**On screen**  
In the finance session, show the **Review queue**, the **Awaiting review** and **Decisions recorded** counts, and the **Review policy** card.

**Say**

> This is Refund Desk, a sandbox for handling customer refund requests. Support submits the requests. Finance reviews higher-value drafts using a separate sign-in, and each decision is recorded for audit. The policy threshold is one hundred dollars. We compare that limit with the drafted refund amount. Drafts above it wait in the queue. Drafts at or below it resolve automatically.

## 2. Submit and review a small refund · 0:45–1:45

**On screen**

1. In the support session, click **New refund** and select **ORD-1001**.
2. Point out **Wireless Noise-Cancelling Headphones** and the **$85.00** order total in the item list above the description.
3. Enter **The wireless noise-cancelling headphones produce a buzzing sound in the left earcup.** Set **Requested amount** to **85.00** and click **Submit request**.
4. In **Decision details**, show **Refund approved**, the **$85.00** final amount, **Automated agent**, and the customer message draft. Click **Copy draft** to show the confirmation if desired. Close the panel.

**Say**

> When I select an order, the form shows the products that were purchased. I use the item name and enter what the customer actually reported. The order tells me which product they purchased. The customer supplies the reason for the refund. This eighty-five-dollar draft resolves automatically, and the decision details show what the customer requested, what the system drafted, and what it approved.

## 3. Send a larger refund to human review · 1:45–2:45

**On screen**

1. In the support session, click **New refund**, select **ORD-1003**, and enter **The ergonomic office desk chair arrived with a cracked leg.** Request **175.00** and submit.
2. Show **Awaiting finance** in **My requests**. Switch to the finance session and refresh the **Pending Review Queue**. Point out the original customer report beside the draft.
3. Click **Approve**, show the signed-in reviewer, and click **Approve draft**.
4. Show the **$175.00** final amount and the finance username under **Decided by**.

**Say**

> This time the drafted refund is one hundred seventy-five dollars. The workflow saves its progress and waits, so finance can compare the customer’s report with the proposed decision. I approve the draft as written. The app resumes the same refund and records the reviewer with the final decision.

## 4. Edit an amount before approving · 2:45–3:45

**On screen**

1. As support, submit a **120.00** refund for **ORD-1004** with the description **The mechanical gaming keyboard has several keys that do not respond. The customer requested a refund for the order.**
2. Show that the mock order contains an **$80.00 keyboard** and a **$40.00 mouse**.
3. Switch to finance, refresh the queue, and click **Edit**. Enter **80.00** and use the reason **Approve the keyboard refund. The customer is keeping the mouse.** Click **Edit and approve**.
4. In **Decision details**, point out the **$120.00 requested**, **$120.00 drafted**, and **$80.00 final** amounts.

**Say**

> This customer requested one hundred twenty dollars, but only the eighty-dollar keyboard had an issue. The reviewer can change the amount and document why. The decision details retain all three amounts, so finance can see exactly what changed.

## 5. Reject a request and show the audit trail · 3:45–5:00

**On screen**

1. As support, submit a **350.00** refund for **ORD-1002** with the description **The customer requested a return of the 4K monitor after using it for three months.**
2. Switch to finance, refresh the queue, click **Reject**, and use the reason **The return is outside the demo policy window.** Click **Reject refund**.
3. Show the **$0.00** final amount and **No refund issued**. Point out that the original requested amount is still **$350.00**.
4. Open **Decision history** and show the outcomes, reviewer names, and timestamps. Use **View details** to reopen a decision.

**Say**

> A rejection leaves the original request in the record and records a final refund of zero dollars. Finance can see the reviewer’s reason, and the customer message draft uses a neutral explanation. Decision history shows the outcome, who decided it, and when.

## 6. Explain the LLM and close · 5:00–6:00

**On screen**  
Show the workflow diagram in [Project and LLM guide](REFUND_PROJECT_AND_LLM.md), then return to the dashboard.

**Say**

> React displays the form and review queue. FastAPI receives each request, and LangGraph runs five steps: intake, assess, gate, execute, and notify. In Gemini mode, the language model uses the order and the customer’s description to propose an approval, partial refund, or denial. The backend validates that proposal and applies the approval threshold. Today I used offline rules to keep the examples repeatable. The app records mock payments and prepares a message draft that an operator can copy.

To start with your configured Gemini settings, run the following command after the demo. Gemini requires configured credentials, and its recommendations can vary with the claim.

```bash
LLM_PROVIDER=gemini docker compose up -d
```

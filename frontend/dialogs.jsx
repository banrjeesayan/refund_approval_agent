import React, { useEffect, useRef, useState } from "react";
import { claimItem, drafts, money, request, sources } from "./shared";

export function Dialog({ title, subtitle, close, busy = false, children, className = "" }) {
    const dialog = useRef(null);
    useEffect(() => {
        dialog.current.showModal();
    }, []);
    return <dialog ref={dialog} className={className} aria-labelledby="dialog-title"
        onCancel={(event) => { event.preventDefault(); if (!busy) close(); }}>
        <header className="dialog-header">
            <div><h2 id="dialog-title">{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
            <button type="button" className="icon-button" aria-label="Close" onClick={close} disabled={busy}>×</button>
        </header>
        {children}
    </dialog>;
}

function OrderContext({ order }) {
    return <section className="order-context" aria-labelledby="order-items-title">
        <div className="order-context-head">
            <h3 id="order-items-title">Items in {order.order_id}</h3>
            <div className="order-total"><span>Order total</span><strong>{money(order.total_amount)}</strong></div>
        </div>
        {order.items.length ? <ul>{order.items.map((item) =>
            <li key={item.sku}>
                <span className="item-quantity" aria-label={`Quantity ${item.qty}`}>×{item.qty}</span>
                <span className="item-name">{item.name}<small>{item.sku}</small></span>
                <strong>{money(item.price * item.qty)}</strong>
            </li>
        )}</ul> : <p>No items are listed for this order.</p>}
    </section>;
}

export function NewRefund({ orders, initialOrder, loadError, reloadOrders, onSaved, close }) {
    const [orderId, setOrderId] = useState(initialOrder?.order_id ?? "");
    const [reason, setReason] = useState("");
    const [amount, setAmount] = useState("");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const order = orders.find((candidate) => candidate.order_id === orderId);

    function changeOrder(event) {
        setOrderId(event.target.value);
        setReason("");
        setAmount("");
        setError("");
    }

    async function submit(event) {
        event.preventDefault();
        if (reason.trim().length < 3) {
            setError("Describe what happened before submitting.");
            return;
        }
        setBusy(true);
        setError("");
        try {
            const refund = await request("/refunds", {
                order_id: orderId, reason: reason.trim(), amount: Number(amount),
            });
            onSaved(refund);
        } catch (problem) {
            setError(problem.message);
        } finally {
            setBusy(false);
        }
    }

    return <Dialog title="New refund request" subtitle="Choose an order and record what the customer reported." close={close} busy={busy} className="intake-dialog">
        <form onSubmit={submit} aria-busy={busy}>
            <div className="dialog-body">
                <div className="field">
                    <label htmlFor="order">Order</label>
                    <select id="order" value={orderId} onChange={changeOrder} required disabled={busy}>
                        <option value="">Select an order</option>
                        {orders.map((entry) => <option key={entry.order_id} value={entry.order_id}>{entry.order_id} · {entry.customer_name}</option>)}
                    </select>
                </div>
                {loadError && <div className="form-error" role="alert">{loadError} <button className="button secondary" type="button" onClick={reloadOrders}>Retry</button></div>}
                {order && <OrderContext order={order} />}
                <div className="field">
                    <label htmlFor="request-reason">Customer’s description</label>
                    <textarea id="request-reason" rows="3" value={reason} onChange={(event) => setReason(event.target.value)}
                        placeholder="Which product had a problem, and what happened?" aria-describedby="reason-help" minLength={3} required disabled={busy || !order} />
                    <small id="reason-help">Use the product name above and describe what the customer reported.</small>
                </div>
                <div className="field amount-field">
                    <label htmlFor="request-amount">Requested amount (USD)</label>
                    <input id="request-amount" type="number" min="0.01" step="0.01" max={order?.total_amount}
                        value={amount} onChange={(event) => setAmount(event.target.value)} placeholder="e.g. 75.00" required disabled={busy || !order} />
                </div>
                {error && <p className="form-error" role="alert">{error}</p>}
            </div>
            <footer className="dialog-footer">
                <button type="button" className="button secondary" onClick={close} disabled={busy}>Cancel</button>
                <button type="submit" className="button primary" disabled={busy || !order}>{busy ? "Assessing…" : "Submit request"}</button>
            </footer>
        </form>
    </Dialog>;
}

export function ReviewDialog({ item, action, reviewerName, onSaved, close }) {
    const editing = action === "edit";
    const rejecting = action === "reject";
    const [reason, setReason] = useState(editing ? item.drafted_reason ?? "" : "");
    const [amount, setAmount] = useState(item.drafted_amount ?? "");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const max = Math.min(item.requested_amount, item.order_details?.total_amount ?? item.requested_amount);
    const title = { approve: "Approve draft", edit: "Edit and approve", reject: "Reject refund" }[action];

    async function submit(event) {
        event.preventDefault();
        if (rejecting && !reason.trim()) {
            setError("Enter a rejection reason.");
            return;
        }
        setBusy(true);
        setError("");
        try {
            const refund = await request("/refunds/" + encodeURIComponent(item.refund_id) + "/decision", {
                action, reason: reason.trim() || undefined, amount: editing ? Number(amount) : undefined,
            });
            onSaved(refund);
        } catch (problem) {
            setError(problem.message);
        } finally {
            setBusy(false);
        }
    }

    return <Dialog title={title} subtitle={item.refund_id + " · " + item.order_id} close={close} busy={busy}>
        <form onSubmit={submit} aria-busy={busy}>
            <div className="dialog-body">
                <div className="decision-summary"><span>{rejecting ? "Refund to record" : "Drafted refund"}</span><strong>{money(rejecting ? 0 : item.drafted_amount)}</strong></div>
                <p className="identifier">Reviewing as <strong>{reviewerName}</strong></p>
                {editing && <div className="field"><label htmlFor="decision-amount">Refund amount (USD)</label>
                    <input id="decision-amount" type="number" min="0.01" step="0.01" max={max} value={amount}
                        onChange={(event) => setAmount(event.target.value)} required disabled={busy} />
                    <small>Maximum {money(max)}</small>
                </div>}
                {(editing || rejecting) && <div className="field"><label htmlFor="decision-reason">{rejecting ? "Rejection reason" : "Decision reason"}</label>
                    <textarea id="decision-reason" rows="3" value={reason} onChange={(event) => setReason(event.target.value)} required={rejecting} disabled={busy} />
                </div>}
                {error && <p className="form-error" role="alert">{error}</p>}
            </div>
            <footer className="dialog-footer">
                <button className="button secondary" type="button" onClick={close} disabled={busy}>Cancel</button>
                <button className={`button ${rejecting ? "danger-solid" : "primary"}`} type="submit" disabled={busy}>{busy ? "Saving…" : title}</button>
            </footer>
        </form>
    </Dialog>;
}

export function Outcome({ item, issueLabels, close }) {
    const rejected = item.final_decision === "rejected";
    const waiting = item.status === "pending_approval" || item.status === "processing";
    const itemLabel = claimItem(item);
    const decider = item.decider === "automated_agent" ? "Automated agent" : item.decider;
    const [copyStatus, setCopyStatus] = useState("");

    async function copyMessage() {
        try {
            await navigator.clipboard.writeText(item.customer_message);
            setCopyStatus("Message copied.");
        } catch {
            setCopyStatus("Select the draft text to copy it manually.");
        }
    }

    return <Dialog title={waiting ? "Request details" : "Decision details"} subtitle={item.refund_id + " · " + item.order_id} close={close} className="outcome-dialog">
        <div className="dialog-body outcome-body">
            <section className={`outcome-result ${waiting ? "is-waiting" : rejected ? "is-rejected" : ""}`} aria-label="Refund outcome">
                <div className="outcome-result-status">
                    <span className="outcome-status-icon" aria-hidden="true">{waiting ? "◷" : rejected ? "×" : "✓"}</span>
                    <h3>{waiting ? "Awaiting decision" : rejected ? "Refund rejected" : "Refund approved"}</h3>
                </div>
                <div className="outcome-result-amount">
                    <span>{rejected ? "No refund issued" : "Final refund"}</span>
                    <strong>{money(item.final_amount)}</strong>
                </div>
            </section>
            <dl className="outcome-breakdown">
                <div><dt>Customer requested</dt><dd>{money(item.requested_amount)}</dd></div>
                <div><dt>Drafted amount</dt><dd>{money(item.drafted_amount)}<small>{[drafts[item.drafted_decision], sources[item.assessment_source]].filter(Boolean).join(" · ") || "Source not recorded"}</small></dd></div>
                <div><dt>{waiting ? "Submitted by" : "Decided by"}</dt><dd>{(waiting ? item.requested_by : decider) ?? "Unavailable"}</dd></div>
            </dl>
            <div className="outcome-content">
                <div className="outcome-notes">
                    <section>
                        <h3>Original customer report</h3>
                        {itemLabel && <p className="claim-meta">{[itemLabel, issueLabels[item.issue_type]].filter(Boolean).join(" · ")}</p>}
                        <p>{item.reason}</p>
                    </section>
                    <section>
                        <h3>{waiting ? "Draft reason" : "Decision reason"}</h3>
                        <p>{(waiting ? item.drafted_reason : item.final_reason) ?? "Unavailable"}</p>
                    </section>
                </div>
                <section className="outcome-message">
                    <header>
                        <h3>Customer message draft</h3>
                        {item.customer_message && <button className="button secondary" type="button" onClick={copyMessage}>Copy draft</button>}
                    </header>
                    <p className="message-draft">{item.customer_message ?? (waiting ? "Available after a decision is recorded." : "No draft available.")}</p>
                    <p className="copy-status" role="status">{copyStatus}</p>
                </section>
            </div>
        </div>
        <footer className="dialog-footer"><button className="button secondary" type="button" onClick={close}>Close</button></footer>
    </Dialog>;
}

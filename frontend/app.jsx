import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Login } from "./login";
import { NewRefund, Outcome, ReviewDialog } from "./dialogs";
import { claimItem, drafts, money, request, sources, timestamp } from "./shared";

const views = {
    requests: { label: "My requests", glyph: "▤" },
    queue: { label: "Review queue", glyph: "▤" },
    history: { label: "Decision history", glyph: "◷" },
    orders: { label: "Mock orders", glyph: "◇" },
};

function selectedView(allowed) {
    const view = window.location.hash.slice(1);
    return allowed.includes(view) ? view : allowed[0];
}

function Empty({ title, children, action }) {
    return <div className="empty">
        <span className="empty-mark" aria-hidden="true">✓</span>
        <h3>{title}</h3>
        <p>{children}</p>
        {action}
    </div>;
}

function ErrorState({ error, retry }) {
    return <div className="error-state" role="alert"><p>{error}</p><button className="button secondary" onClick={retry}>Retry</button></div>;
}

function Metric({ label, value, icon, tone }) {
    return <article className="metric"><span className={`metric-icon ${tone}`} aria-hidden="true">{icon}</span><div><span>{label}</span><strong>{value}</strong></div></article>;
}

function RefundCard({ item, issueLabels, decide }) {
    const itemLabel = claimItem(item);
    return <article className="request">
        <header>
            <div><h3>{item.order_details?.customer_name ?? "Customer"}</h3><p className="identifier">{item.order_id} · {item.refund_id} · {timestamp(item.created_at)}</p>{item.requested_by && <p className="identifier">Submitted by {item.requested_by}</p>}</div>
            <span className="pill pending">Awaiting review</span>
        </header>
        <div className="comparison">
            <section>
                <div className="comparison-heading"><h4>Customer request</h4><strong>{money(item.requested_amount)}</strong></div>
                {itemLabel && <p className="claim-meta">{[itemLabel, issueLabels[item.issue_type]].filter(Boolean).join(" · ")}</p>}
                <p>{item.reason}</p>
            </section>
            <section className="draft">
                <div className="comparison-heading"><h4>Draft · {drafts[item.drafted_decision] ?? "Pending"}</h4><strong>{money(item.drafted_amount)}</strong></div>
                <p>{item.drafted_reason}</p>
                <small>{sources[item.assessment_source] ?? "Source not recorded"}</small>
            </section>
        </div>
        <footer>
            <span className="identifier">Order total {money(item.order_details?.total_amount)}</span>
            <div className="actions" aria-label={`Decision for ${item.refund_id}`}>
                <button className="button primary" onClick={() => decide(item, "approve")}>Approve</button>
                <button className="button secondary" onClick={() => decide(item, "edit")}>Edit</button>
                <button className="button danger" onClick={() => decide(item, "reject")}>Reject</button>
            </div>
        </footer>
    </article>;
}

function Table({ headers, children }) {
    return <div className="table-wrap" tabIndex={0} role="region" aria-label="Data table">
        <table><thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead><tbody>{children}</tbody></table>
    </div>;
}

function MyRequests({ data, showDetails, retry, openNew }) {
    const labels = {
        pending_approval: ["Awaiting finance", "pending"],
        completed: ["Approved", "approved"],
        rejected: ["Rejected", "rejected"],
        processing: ["Processing", "pending"],
    };
    return <section className="panel">
        <header className="panel-header">
            <div><h2>Submitted refunds</h2><p>Track requests you created and see their outcomes.</p></div>
            <button className="button secondary" onClick={retry}>Refresh</button>
        </header>
        {data.error ? <ErrorState error={data.error} retry={retry} /> : data.items == null ? <p className="loading">Loading your requests…</p> : !data.items.length ?
            <Empty title="No requests yet" action={<button className="button secondary" onClick={() => openNew()}>Create a request</button>}>Your submitted refunds will appear here.</Empty> :
            <Table headers={["Request", "Status", "Requested", "Final refund", "Submitted", "Details"]}>
                {data.items.map((item) => {
                    const [label, tone] = labels[item.status] ?? [item.status, "pending"];
                    return <tr key={item.refund_id}>
                        <td><strong>{item.refund_id}</strong><small>{item.order_id}</small></td>
                        <td><span className={`pill ${tone}`}>{label}</span></td>
                        <td>{money(item.requested_amount)}</td><td>{money(item.final_amount)}</td><td>{timestamp(item.created_at)}</td>
                        <td><button className="button secondary" onClick={() => showDetails(item.refund_id)}>View details</button></td>
                    </tr>;
                })}
            </Table>}
    </section>;
}

function History({ data, showDetails, retry }) {
    const [filter, setFilter] = useState("all");
    const matches = (data.items ?? []).filter((entry) => filter === "all" || entry.action === filter);
    return <section className="panel">
        <header className="panel-header">
            <div><h2>Recorded decisions</h2><p>See the outcome, reviewer, and decision time.</p></div>
            <select aria-label="Filter by outcome" value={filter} onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All outcomes</option><option value="approved">Approved</option><option value="rejected">Rejected</option>
            </select>
        </header>
        {data.error ? <ErrorState error={data.error} retry={retry} /> : data.items == null ? <p className="loading">Loading decisions…</p> : matches.length === 0 ?
            <Empty title="No matching decisions">Completed reviews and automated decisions appear here.</Empty> :
            <Table headers={["Refund", "Outcome", "Amount", "Decided by", "Date and time", "Details"]}>
                {matches.map((entry) => {
                    const rejected = entry.action === "rejected";
                    return <tr key={entry.audit_id}>
                        <td><strong>{entry.refund_id}</strong><small>{entry.order_id}</small></td>
                        <td><span className={`pill ${rejected ? "rejected" : "approved"}`}>{rejected ? "Rejected" : entry.details?.review_action === "edit" ? "Edited and approved" : "Approved"}</span></td>
                        <td>{money(entry.decided_amount)}</td>
                        <td>{entry.decider === "automated_agent" ? "Automated agent" : entry.decider}</td>
                        <td>{timestamp(entry.timestamp)}</td>
                        <td><button className="button secondary" onClick={() => showDetails(entry.refund_id)}>View details</button></td>
                    </tr>;
                })}
            </Table>}
    </section>;
}

function Orders({ data, openNew, retry }) {
    return <section className="panel">
        <header className="panel-header"><div><h2>Order directory</h2><p>Check the products included in each sandbox order.</p></div></header>
        {data.error ? <ErrorState error={data.error} retry={retry} /> : data.items == null ? <p className="loading">Loading orders…</p> : data.items.length === 0 ?
            <Empty title="No mock orders">Orders will appear here when available.</Empty> :
            <Table headers={["Order", "Customer", "Items", "Total", "Action"]}>
                {data.items.map((order) => <tr key={order.order_id}>
                    <td><strong>{order.order_id}</strong><small>{order.status}</small></td><td>{order.customer_name}</td>
                    <td>{order.items.map((item) => `${item.name} ×${item.qty}`).join(", ")}</td>
                    <td>{money(order.total_amount)}</td>
                    <td><button className="button secondary" onClick={() => openNew(order)}>Start refund</button></td>
                </tr>)}
            </Table>}
    </section>;
}

function Policy({ threshold }) {
    return <aside className="policy">
        <header><span className="policy-icon" aria-hidden="true">◇</span><h2>Review policy</h2></header>
        <strong className="threshold">{money(threshold)}</strong>
        <p>Drafts above this amount require human approval.</p>
        <dl>
            <div><dt>At or below {money(threshold)}</dt><dd>The draft resolves automatically.</dd></div>
            <div><dt>Above {money(threshold)}</dt><dd>A reviewer approves, edits, or rejects it.</dd></div>
        </dl>
    </aside>;
}

const emptyData = { items: null, error: null };

const supportViews = ["requests", "orders"];
const financeViews = ["queue", "history"];

function App({ threshold, issueLabels, account, logout }) {
    const finance = account.role === "finance";
    const allowed = finance ? financeViews : supportViews;
    const [view, setView] = useState(() => selectedView(allowed));
    const [pending, setPending] = useState(emptyData);
    const [history, setHistory] = useState(emptyData);
    const [orders, setOrders] = useState(emptyData);
    const [refreshing, setRefreshing] = useState(false);
    const [notice, setNotice] = useState(null);
    const [dialog, setDialog] = useState(null);
    const [myRequests, setMyRequests] = useState(emptyData);
    const refreshSeq = useRef(0);

    async function loadOrders() {
        setOrders((current) => ({ ...current, error: null }));
        try {
            setOrders({ items: await request("/orders"), error: null });
        } catch (problem) {
            setOrders({ items: null, error: problem.message });
        }
    }

    async function loadMyRequests() {
        try {
            setMyRequests({ items: await request("/refunds"), error: null });
        } catch (problem) {
            setMyRequests({ items: null, error: problem.message });
        }
    }

    async function refresh() {
        const sequence = ++refreshSeq.current;
        setRefreshing(true);
        const results = await Promise.allSettled([request("/refunds/pending"), request("/audit-logs")]);
        if (sequence !== refreshSeq.current) return;
        results.forEach((result, index) => {
            const store = index === 0 ? setPending : setHistory;
            store(result.status === "fulfilled" ? { items: result.value, error: null } : { items: null, error: result.reason.message });
        });
        setRefreshing(false);
    }

    useEffect(() => {
        const update = () => {
            const next = selectedView(allowed);
            setView(next);
            if (next === "orders") loadOrders();
            else if (finance) refresh();
            else loadMyRequests();
        };
        update();
        window.addEventListener("hashchange", update);
        return () => window.removeEventListener("hashchange", update);
    }, [allowed, finance]);

    function openNew(order) {
        if (!orders.items) loadOrders();
        setDialog({ kind: "new", order });
    }

    async function showDetails(id) {
        try {
            const item = await request("/refunds/" + encodeURIComponent(id));
            setDialog({ kind: "outcome", item });
        } catch (problem) {
            setNotice({ text: problem.message, error: true });
        }
    }

    function handleSave(item) {
        if (item.status === "pending_approval") {
            setDialog(null);
            window.location.hash = "requests";
            setNotice({ text: `${item.refund_id} is ready for review.` });
        } else {
            setDialog({ kind: "outcome", item });
            setNotice({ text: `Decision recorded for ${item.refund_id}.` });
        }
        if (finance) refresh();
        else loadMyRequests();
    }

    const total = pending.items?.reduce((sum, item) => sum + (item.drafted_amount ?? 0), 0);
    const close = () => setDialog(null);

    return <div className="shell">
        <aside className="sidebar">
            <a className="brand" href={`#${allowed[0]}`}><span className="brand-mark" aria-hidden="true">R</span><span><strong>Refund Desk</strong><small>Store operations</small></span></a>
            <nav aria-label="Workspace">
                {allowed.map((key) => <a key={key} href={`#${key}`} aria-current={view === key ? "page" : undefined}>
                    <span className="nav-icon" aria-hidden="true">{views[key].glyph}</span>{views[key].label}
                    {key === "queue" && pending.items?.length > 0 && <span className="nav-count">{pending.items.length}</span>}
                </a>)}
            </nav>
            <div className="sidebar-foot"><span className="sandbox-icon" aria-hidden="true">◇</span><div><strong>Sandbox</strong><small>Mock payments</small></div></div>
        </aside>

        <div className="workspace">
            <header className="topbar">
                <div className="breadcrumb"><span>Operations</span><span aria-hidden="true">/</span><strong>{views[view].label}</strong></div>
                <div className="account-actions">
                    {!finance && <button className="button primary" onClick={() => openNew()}><span aria-hidden="true">+</span> New refund</button>}
                    <span className="account-label">{finance ? "Finance" : "Support"}</span>
                    <button className="button secondary" onClick={async () => {
                        try { await logout(); } catch (problem) { setNotice({ text: problem.message, error: true }); }
                    }}>Sign out</button>
                </div>
            </header>
            <main>
                <div className="page-heading">
                    <div><h1>{view === "queue" ? "Refund approvals" : views[view].label}</h1>
                        <p>{view === "queue" ? "Review drafted refunds and resolve requests that need a decision." : view === "history" ? "Track refund decisions and open their customer message drafts." : view === "requests" ? "Submit refund requests and follow their progress." : "Review an order’s contents before starting a refund."}</p>
                    </div>
                </div>
                {view === "queue" && <>
                    <div className="metrics" aria-label="Refund activity">
                        <Metric label="Awaiting review" value={pending.items?.length ?? "—"} icon="▤" tone="indigo" />
                        <Metric label="Total awaiting approval" value={money(total)} icon="$" tone="teal" />
                        <Metric label="Decisions recorded" value={history.items?.length ?? "—"} icon="✓" tone="blue" />
                    </div>
                    <div className="queue-layout">
                        <section className="panel" aria-labelledby="pending-title" aria-busy={refreshing}>
                            <header className="panel-header">
                                <div><h2 id="pending-title">Pending Review Queue</h2><p>Compare each request with the proposed refund.</p></div>
                                <button className="button secondary" onClick={refresh} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button>
                            </header>
                            {pending.error ? <ErrorState error={pending.error} retry={refresh} /> : pending.items == null ? <p className="loading">Loading refund requests…</p> : pending.items.length === 0 ?
                                <Empty title="No refunds awaiting review">Drafts above {money(threshold)} will appear here.</Empty> :
                                pending.items.map((item) => <RefundCard key={item.refund_id} item={item} issueLabels={issueLabels} decide={(refund, action) => setDialog({ kind: "review", item: refund, action })} />)}
                        </section>
                        <Policy threshold={threshold} />
                    </div>
                </>}
                {view === "requests" && <MyRequests data={myRequests} showDetails={showDetails} retry={loadMyRequests} openNew={openNew} />}
                {view === "history" && <History data={history} showDetails={showDetails} retry={refresh} />}
                {view === "orders" && <Orders data={orders} openNew={openNew} retry={loadOrders} />}
                <footer className="workspace-footer"><span>Refund Operations Agent</span><a href="/docs">API documentation</a></footer>
            </main>
        </div>

        {notice && <div className={`notice ${notice.error ? "notice-error" : ""}`} role={notice.error ? "alert" : "status"}>
            <span>{notice.text}</span><button className="icon-button" aria-label="Dismiss message" onClick={() => setNotice(null)}>×</button>
        </div>}
        {dialog?.kind === "new" && <NewRefund orders={orders.items ?? []} initialOrder={dialog.order} loadError={orders.error} reloadOrders={loadOrders} onSaved={handleSave} close={close} />}
        {dialog?.kind === "review" && <ReviewDialog item={dialog.item} action={dialog.action} reviewerName={account.username} onSaved={handleSave} close={close} />}
        {dialog?.kind === "outcome" && <Outcome item={dialog.item} issueLabels={issueLabels} close={close} />}
    </div>;
}

function RefundDesk({ threshold, issueLabels }) {
    const [account, setAccount] = useState(undefined);
    const [sessionError, setSessionError] = useState("");

    async function loadSession() {
        setSessionError("");
        try {
            setAccount(await request("/auth/me"));
            if (window.location.pathname === "/login") window.history.replaceState(null, "", "/");
        } catch (problem) {
            if (problem.status === 401) showLogin();
            else setSessionError(problem.message);
        }
    }

    function showLogin() {
        setAccount(null);
        window.history.replaceState(null, "", "/login");
    }

    useEffect(() => {
        loadSession();
        window.addEventListener("refund-session-expired", showLogin);
        return () => window.removeEventListener("refund-session-expired", showLogin);
    }, []);

    if (sessionError) return <ErrorState error={sessionError} retry={loadSession} />;
    if (account === undefined) return <main className="boot"><p>Checking your session…</p></main>;
    if (!account) return <Login onLogin={(user) => {
        window.history.replaceState(null, "", "/");
        setAccount(user);
    }} />;

    return <App key={account.username} threshold={threshold} issueLabels={issueLabels} account={account} logout={async () => {
        await request("/auth/logout", {});
        showLogin();
    }} />;
}

const root = document.getElementById("refund-app");
createRoot(root).render(<RefundDesk threshold={Number(root.dataset.threshold)} issueLabels={JSON.parse(root.dataset.issues)} />);

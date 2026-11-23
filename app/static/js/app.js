let pendingRefundsCache = [];

document.addEventListener("DOMContentLoaded", () => {
    initApp();
});

async function initApp() {
    await loadOrders();
    await refreshData();

    // Set up auto-refresh every 5 seconds
    setInterval(refreshData, 5000);

    document.getElementById("btnRefresh").addEventListener("click", () => {
        refreshData(true);
    });

    document.getElementById("refundForm").addEventListener("submit", handleRefundSubmit);
}

function showAlert(message, type = "info", duration = 6000) {
    const banner = document.getElementById("alertBanner");
    banner.className = `alert-banner alert-${type}`;
    banner.innerHTML = `<span>${message}</span><button class="btn-close" onclick="closeAlert()">&times;</button>`;
    banner.classList.remove("hidden");
    if (duration > 0) {
        setTimeout(closeAlert, duration);
    }
}

function closeAlert() {
    const banner = document.getElementById("alertBanner");
    banner.classList.add("hidden");
}

function fillPreset(orderId, amount, reason) {
    const select = document.getElementById("orderSelect");
    select.value = orderId;
    document.getElementById("refundAmount").value = amount.toFixed(2);
    document.getElementById("refundReason").value = reason;
}

async function loadOrders() {
    try {
        const res = await fetch("/orders");
        if (!res.ok) throw new Error("Failed to load orders");
        const orders = await res.json();

        const select = document.getElementById("orderSelect");
        select.innerHTML = '<option value="" disabled selected>-- Choose an order --</option>';

        const tbody = document.getElementById("ordersTableBody");
        tbody.innerHTML = "";

        orders.forEach(ord => {
            const opt = document.createElement("option");
            opt.value = ord.order_id;
            opt.textContent = `${ord.order_id} - ${ord.customer_name} ($${ord.total_amount.toFixed(2)})`;
            select.appendChild(opt);

            const tr = document.createElement("tr");
            const itemsList = ord.items.map(it => `${it.name} (x${it.qty})`).join(", ");
            tr.innerHTML = `
                <td class="mono"><strong>${ord.order_id}</strong></td>
                <td>
                    <div>${ord.customer_name}</div>
                    <small class="text-secondary">${ord.customer_email}</small>
                </td>
                <td class="amount">$${ord.total_amount.toFixed(2)}</td>
                <td class="text-secondary" style="max-width: 250px; font-size: 11px;">${itemsList}</td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error("Error loading orders:", err);
    }
}

async function refreshData(manual = false) {
    await Promise.all([loadPendingRefunds(), loadAuditLogs()]);
    if (manual) {
        showAlert("Data refreshed from database.", "info", 2000);
    }
}

async function loadPendingRefunds() {
    try {
        const res = await fetch("/refunds/pending");
        if (!res.ok) throw new Error("Failed to load pending refunds");
        const items = await res.json();
        pendingRefundsCache = items;

        const countBadge = document.getElementById("queueCount");
        countBadge.textContent = `${items.length} pending`;

        const emptyState = document.getElementById("emptyPending");
        const tableWrapper = document.getElementById("pendingTableWrapper");
        const tbody = document.getElementById("pendingTableBody");

        if (items.length === 0) {
            emptyState.style.display = "block";
            tableWrapper.style.display = "none";
            return;
        }

        emptyState.style.display = "none";
        tableWrapper.style.display = "block";
        tbody.innerHTML = "";

        items.forEach(item => {
            const tr = document.createElement("tr");
            const customerName = item.order_details ? item.order_details.customer_name : "Unknown Customer";
            const orderTotal = item.order_details ? `$${item.order_details.total_amount.toFixed(2)}` : "-";

            tr.innerHTML = `
                <td>
                    <span class="mono"><strong>${item.refund_id}</strong></span><br>
                    <small class="text-muted">${formatDate(item.created_at)}</small>
                </td>
                <td>
                    <strong>${item.order_id}</strong> (${orderTotal})<br>
                    <small class="text-secondary">${customerName}</small>
                </td>
                <td>
                    <span class="amount">$${item.requested_amount.toFixed(2)}</span><br>
                    <small class="text-secondary">"${escapeHtml(item.reason)}"</small>
                </td>
                <td>
                    <div style="font-size: 12px;">
                        <span class="status-pill pill-pending">Draft: ${item.drafted_decision || 'review'}</span>
                        <strong class="amount" style="margin-left: 6px;">$${(item.drafted_amount || item.requested_amount).toFixed(2)}</strong>
                    </div>
                    <small class="text-secondary" style="display: block; margin-top: 4px;">
                        ${escapeHtml(item.drafted_reason || 'Pending evaluation')}
                    </small>
                </td>
                <td style="text-align: center;">
                    <div class="btn-action-group">
                        <button class="btn btn-approve btn-sm" onclick="approveAsDrafted('${item.refund_id}')" title="Approve with drafted amount and reason">
                            ✓ Approve
                        </button>
                        <button class="btn btn-edit btn-sm" onclick="openEditModal('${item.refund_id}')" title="Edit amount or justification">
                            ✎ Edit
                        </button>
                        <button class="btn btn-reject btn-sm" onclick="openRejectModal('${item.refund_id}')" title="Decline this refund request">
                            ✕ Reject
                        </button>
                    </div>
                </td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error("Error loading pending refunds:", err);
    }
}

async function loadAuditLogs() {
    try {
        const res = await fetch("/audit-logs");
        if (!res.ok) throw new Error("Failed to load audit logs");
        const logs = await res.json();

        const badge = document.getElementById("auditCount");
        badge.textContent = `${logs.length} records`;

        const tbody = document.getElementById("auditTableBody");
        if (logs.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="text-center text-muted">No audit log entries recorded yet.</td></tr>';
            return;
        }

        tbody.innerHTML = "";
        logs.forEach(log => {
            const tr = document.createElement("tr");
            const isAgent = log.decider === "automated_agent";
            const deciderBadge = isAgent
                ? '<span class="decider-agent">🤖 automated_agent</span>'
                : `<span class="decider-human">👤 ${escapeHtml(log.decider)}</span>`;

            let actionBadge = `<span class="status-pill pill-approved">${log.action}</span>`;
            if (log.action.toLowerCase() === "rejected") {
                actionBadge = `<span class="status-pill pill-rejected">${log.action}</span>`;
            }

            tr.innerHTML = `
                <td class="mono" style="font-size: 11px;">${formatDate(log.timestamp)}</td>
                <td class="mono"><strong>${log.refund_id}</strong></td>
                <td class="mono">${log.order_id}</td>
                <td>${actionBadge}</td>
                <td>${deciderBadge}</td>
                <td class="amount">$${log.decided_amount.toFixed(2)}</td>
                <td style="font-size: 12px; color: var(--text-secondary); max-width: 320px;">
                    ${escapeHtml(log.decided_reason)}
                </td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error("Error loading audit logs:", err);
    }
}

async function handleRefundSubmit(e) {
    e.preventDefault();
    const btn = document.getElementById("btnSubmitRefund");
    const orderId = document.getElementById("orderSelect").value;
    const amount = parseFloat(document.getElementById("refundAmount").value);
    const reason = document.getElementById("refundReason").value.trim();

    if (!orderId || isNaN(amount) || !reason) {
        showAlert("Please fill in all fields.", "error");
        return;
    }

    btn.disabled = true;
    btn.innerHTML = "Processing...";

    try {
        const res = await fetch("/refunds", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ order_id: orderId, amount: amount, reason: reason })
        });

        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || "Failed to submit refund request");
        }

        if (data.status === "completed") {
            showAlert(`Refund <strong>${data.refund_id}</strong> for $${data.final_amount.toFixed(2)} went straight through! (Auto-approved by agent)`, "success", 7000);
        } else if (data.status === "pending_approval") {
            showAlert(`Refund <strong>${data.refund_id}</strong> for $${data.requested_amount.toFixed(2)} paused at gate! Awaiting human review in pending queue.`, "info", 7000);
        } else {
            showAlert(`Refund <strong>${data.refund_id}</strong> processed: ${data.status}`, "info");
        }

        // Reset inputs
        document.getElementById("refundAmount").value = "";
        document.getElementById("refundReason").value = "";

        await refreshData();
    } catch (err) {
        showAlert(err.message, "error");
    } finally {
        btn.disabled = false;
        btn.innerHTML = "🚀 Start Refund Run (POST /refunds)";
    }
}

// 1. Approve as drafted
async function approveAsDrafted(refundId) {
    if (!confirm(`Confirm approval of refund ${refundId} as drafted?`)) return;

    try {
        const res = await fetch(`/refunds/${refundId}/decision`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "approve", reviewer: "finance_reviewer" })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Approval failed");

        showAlert(`Refund <strong>${refundId}</strong> successfully approved ($${data.final_amount.toFixed(2)})! Check audit log below.`, "success");
        await refreshData();
    } catch (err) {
        showAlert(err.message, "error");
    }
}

// 2. Edit modal
function openEditModal(refundId) {
    const item = pendingRefundsCache.find(r => r.refund_id === refundId);
    if (!item) return;

    document.getElementById("editRefundId").value = refundId;
    document.getElementById("editAmount").value = (item.drafted_amount || item.requested_amount).toFixed(2);
    document.getElementById("editReason").value = item.drafted_reason || item.reason;
    document.getElementById("editModalOrderInfo").innerHTML = `<strong>Order:</strong> ${item.order_id} (${item.order_details ? item.order_details.customer_name : ''})`;
    document.getElementById("editModalOriginalReq").innerHTML = `<strong>Requested:</strong> $${item.requested_amount.toFixed(2)} - "${escapeHtml(item.reason)}"`;
    document.getElementById("editModalAiDraft").innerHTML = `<strong>AI Drafted:</strong> $${(item.drafted_amount || item.requested_amount).toFixed(2)} - ${escapeHtml(item.drafted_reason || '')}`;

    document.getElementById("editModal").classList.remove("hidden");
}

function closeEditModal() {
    document.getElementById("editModal").classList.add("hidden");
}

async function submitEdit(e) {
    e.preventDefault();
    const refundId = document.getElementById("editRefundId").value;
    const amount = parseFloat(document.getElementById("editAmount").value);
    const reason = document.getElementById("editReason").value.trim();
    const reviewer = document.getElementById("editReviewer").value.trim() || "finance_reviewer";

    if (isNaN(amount) || amount <= 0 || !reason) {
        alert("Please enter a valid amount and justification.");
        return;
    }

    try {
        const res = await fetch(`/refunds/${refundId}/decision`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "edit", amount: amount, reason: reason, reviewer: reviewer })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to submit edited decision");

        closeEditModal();
        showAlert(`Refund <strong>${refundId}</strong> edited & approved for $${data.final_amount.toFixed(2)}!`, "success");
        await refreshData();
    } catch (err) {
        alert(err.message);
    }
}

// 3. Reject modal
function openRejectModal(refundId) {
    document.getElementById("rejectRefundId").value = refundId;
    document.getElementById("rejectReason").value = "Outside return policy window / item condition violation.";
    document.getElementById("rejectModal").classList.remove("hidden");
}

function closeRejectModal() {
    document.getElementById("rejectModal").classList.add("hidden");
}

async function submitReject(e) {
    e.preventDefault();
    const refundId = document.getElementById("rejectRefundId").value;
    const reason = document.getElementById("rejectReason").value.trim();
    const reviewer = document.getElementById("rejectReviewer").value.trim() || "finance_reviewer";

    if (!reason) {
        alert("Please specify a rejection reason.");
        return;
    }

    try {
        const res = await fetch(`/refunds/${refundId}/decision`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "reject", reason: reason, reviewer: reviewer })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to reject refund");

        closeRejectModal();
        showAlert(`Refund <strong>${refundId}</strong> has been rejected. Recorded in audit log.`, "info");
        await refreshData();
    } catch (err) {
        alert(err.message);
    }
}

function formatDate(isoStr) {
    if (!isoStr) return "-";
    try {
        const d = new Date(isoStr);
        return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) + " " + d.toLocaleDateString();
    } catch (e) {
        return isoStr;
    }
}

function escapeHtml(str) {
    if (!str) return "";
    return str
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const dates = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function money(amount) {
    return amount == null ? "—" : currency.format(amount);
}

export function timestamp(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : dates.format(date);
}

export const drafts = { approve: "Approve", partial: "Partial", deny: "Deny" };
export const sources = {
    gemini: "Gemini",
    rules: "Offline rules",
    rules_fallback: "Rules fallback",
    order_validation: "Order validation",
};

export function claimItem(refund) {
    if (!refund.item_sku) return refund.issue_type ? "Entire order" : null;
    return refund.order_details?.items.find((item) => item.sku === refund.item_sku)?.name ?? refund.item_sku;
}

export async function request(url, body) {
    const response = await fetch(url, body === undefined ? { cache: "no-store" } : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
        const detail = data?.detail;
        const message = Array.isArray(detail) ? detail.map((item) => item.msg).join(". ") : detail;
        const error = new Error(message || "The request failed. Please try again.");
        error.status = response.status;
        if (response.status === 401 && url !== "/auth/login" && url !== "/auth/me") {
            window.dispatchEvent(new Event("refund-session-expired"));
        }
        throw error;
    }
    return data;
}

"""Verify both roles and restart persistence against a running Docker Compose app."""

import subprocess
import time
from pathlib import Path

import httpx

from app.config import settings


def sign_in(client, username, password):
    response = client.post("/auth/login", json={"username": username, "password": password})
    response.raise_for_status()
    return response.json()


def submit(client, order_id, amount, reason):
    response = client.post("/refunds", json={"order_id": order_id, "amount": amount, "reason": reason})
    response.raise_for_status()
    return response.json()


def decide(client, refund_id, **decision):
    response = client.post(f"/refunds/{refund_id}/decision", json=decision)
    response.raise_for_status()
    return response.json()


def wait_for_health(client):
    for _ in range(30):
        try:
            if client.get("/health", timeout=2).is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    raise RuntimeError("The refund service did not become healthy after restart")


def main():
    if not settings.SUPPORT_PASSWORD or not settings.FINANCE_PASSWORD:
        raise SystemExit("Set SUPPORT_PASSWORD and FINANCE_PASSWORD in .env before running this check.")

    base_url = "http://localhost:8000"
    with httpx.Client(base_url=base_url) as support, httpx.Client(base_url=base_url) as finance:
        sign_in(support, settings.SUPPORT_USERNAME, settings.SUPPORT_PASSWORD)
        reviewer = sign_in(finance, settings.FINANCE_USERNAME, settings.FINANCE_PASSWORD)

        small = submit(support, "ORD-1005", 45, "Customer requested a return before opening")
        assert small["final_amount"] == 45 and small["decider"] == "automated_agent"

        pending = submit(support, "ORD-1003", 175, "Desk chair arrived with a cracked base")
        refund_id = pending["refund_id"]
        assert pending["status"] == "pending_approval"
        assert support.post(f"/refunds/{refund_id}/decision", json={"action": "approve"}).status_code == 403
        assert any(item["refund_id"] == refund_id for item in finance.get("/refunds/pending").json())

        subprocess.run(["docker", "compose", "restart"], cwd=Path(__file__).resolve().parent, check=True)
        wait_for_health(finance)
        assert any(item["refund_id"] == refund_id for item in finance.get("/refunds/pending").json())

        approved = decide(finance, refund_id, action="approve")
        assert approved["final_amount"] == 175 and approved["decider"] == reviewer["username"]

        keyboard = submit(support, "ORD-1004", 120, "Several keys on the keyboard are sticking")
        edited = decide(finance, keyboard["refund_id"], action="edit", amount=80, reason="Refund for the keyboard.")
        assert edited["final_amount"] == 80

        monitor = submit(support, "ORD-1002", 350, "The customer requested a return after three months")
        rejected = decide(finance, monitor["refund_id"], action="reject", reason="Outside the demo return window.")
        assert rejected["final_amount"] == 0

        ids = {item["refund_id"] for item in (small, pending, keyboard, monitor)}
        logs = finance.get("/audit-logs").json()
        assert len([entry for entry in logs if entry["refund_id"] in ids]) == 4
        print("Verified role separation, restart persistence, three review decisions, and the audit trail.")


if __name__ == "__main__":
    main()

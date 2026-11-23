import httpx
import time
import subprocess

client = httpx.Client(base_url="http://localhost:8000", timeout=15.0)

print("--- Step 1: Small refund (<= 100 auto-approved) ---")
r1 = client.post("/refunds", json={"order_id": "ORD-1005", "amount": 45.0, "reason": "Customer requested refund before dispatch"})
res1 = r1.json()
print("Small refund result:", res1["refund_id"], "Status:", res1["status"], "Decider:", res1["decider"])
assert res1["status"] == "completed"
assert res1["decider"] == "automated_agent"

print("\n--- Step 2: Large refund (to pause at gate) ---")
r2 = client.post("/refunds", json={"order_id": "ORD-1003", "amount": 175.0, "reason": "Desk chair cracked base"})
res2 = r2.json()
ref2_id = res2["refund_id"]
print("Large refund created:", ref2_id, "Status:", res2["status"])
assert res2["status"] == "pending_approval"

pending = client.get("/refunds/pending").json()
print("Pending queue count before restart:", len(pending))
assert any(p["refund_id"] == ref2_id for p in pending)

print("\n--- Step 3: Restarting Docker container while refund is pending ---")
subprocess.run(["docker", "compose", "restart"], cwd="/home/sayan-banerjee/Desktop/Refund approval agent", check=True)
time.sleep(5)

print("\n--- Step 4: Verify pending queue after restart ---")
pending_after = client.get("/refunds/pending").json()
print("Pending queue count after restart:", len(pending_after))
assert any(p["refund_id"] == ref2_id for p in pending_after)
print("SUCCESS: Pending refund survived Docker container restart!")

print("\n--- Step 5: Approve the pending refund ---")
app_res = client.post(f"/refunds/{ref2_id}/decision", json={"action": "approve", "reviewer": "finance_lead_alex"}).json()
print("Approved result:", app_res["status"], "Amount:", app_res["final_amount"], "Decider:", app_res["decider"])
assert app_res["status"] == "completed"

print("\n--- Step 6: Large refund edited ---")
r3 = client.post("/refunds", json={"order_id": "ORD-1004", "amount": 120.0, "reason": "Sticky keys on keyboard"}).json()
ref3_id = r3["refund_id"]
edit_res = client.post(f"/refunds/{ref3_id}/decision", json={"action": "edit", "amount": 80.0, "reason": "Approved partial refund with 33% retained", "reviewer": "tech_lead_bob"}).json()
print("Edited result:", edit_res["status"], "Amount:", edit_res["final_amount"], "Decider:", edit_res["decider"])
assert edit_res["final_amount"] == 80.0

print("\n--- Step 7: Large refund rejected ---")
r4 = client.post("/refunds", json={"order_id": "ORD-1002", "amount": 350.0, "reason": "Want full refund after 120 days"}).json()
ref4_id = r4["refund_id"]
rej_res = client.post(f"/refunds/{ref4_id}/decision", json={"action": "reject", "reason": "Beyond 30-day policy limit", "reviewer": "policy_officer_carol"}).json()
print("Rejected result:", rej_res["status"], "Amount:", rej_res["final_amount"], "Decider:", rej_res["decider"])
assert rej_res["final_amount"] == 0.0

print("\n--- Step 8: Audit Log verification ---")
audit_logs = client.get("/audit-logs").json()
print(f"Total audit records: {len(audit_logs)}")
for log in audit_logs:
    print(f"{log['timestamp']} | {log['refund_id']} | {log['action']} | {log['decider']} | ${log['decided_amount']} | {log['decided_reason']}")

assert len(audit_logs) == 4
print("\n🎉 ALL 8 INTEGRATION & RESTART VERIFICATION CHECKS PASSED PERFECTLY!")

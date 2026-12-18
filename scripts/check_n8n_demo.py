"""Exercise the published n8n schedule through ticket creation only; demo and mock required."""
import json
import time
from urllib.request import ProxyHandler, Request, build_opener
from uuid import NAMESPACE_URL, uuid5

BASE = "http://127.0.0.1:8001"
OPENER = build_opener(ProxyHandler({}))


def request(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    call = Request(BASE + path, data=data, method=method, headers=headers or {})
    if data is not None: call.add_header("Content-Type", "application/json")
    with OPENER.open(call, timeout=15) as result:
        return json.load(result)


def main():
    overview = request("GET", "/desk/api/overview")
    if overview.get("data_scope") != "demo" or overview.get("synthetic") is not True:
        raise RuntimeError("Refusing a non-demo backend")
    settings = request("GET", "/desk/api/settings")
    if settings["live_enabled"] or settings["daily_budget_usd"] or settings["request_cap_usd"] or not settings["automation_mock"]:
        raise RuntimeError("Demo must block all paid requests")
    if not settings["automation_enabled"] or not settings["auto_route"]:
        request("PUT", "/desk/api/settings", dict(settings, automation_enabled=True, automation_mock=True, auto_route=True))
    cases = [
        ("route-v1", "[DEMO n8n] VPN i monitor stacji dokujacej", "VPN timeout, monitor stacji dokujacej nie dziala.", "done", ["network", "hardware"]),
        ("human-v1", "[DEMO n8n] Podejrzane MFA i problem VPN", "Podejrzane MFA bez inicjowania logowania. VPN nie dziala.", "escalated", ["security", "access", "network"]),
    ]
    for key, title, description, expected, categories in cases:
        headers = {"Idempotency-Key": str(uuid5(NAMESPACE_URL, "resolveai:n8n-demo:" + key))}
        payload = dict(title=title, description=description)
        ticket = request("POST", "/tickets", payload, headers)
        repeated = request("POST", "/tickets", payload, headers)
        assert repeated["id"] == ticket["id"], "Duplicate submission created a second ticket"
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            detail = request("GET", f"/desk/api/tickets/{ticket['id']}")
            if detail["automation"] and detail["automation"][0]["status"] in {"done", "escalated", "cancelled"}: break
            time.sleep(1)
        else: raise RuntimeError("n8n schedule did not finish the job within 100 seconds")
        assert len(detail["automation"]) == len(detail["analyses"]) == 1, "Duplicated job or analysis"
        assert detail["automation"][0]["status"] == expected, "Unexpected automation decision"
        analysis = detail["analyses"][0]
        assert analysis["mock"] is True and analysis["cost_usd"] == 0
        assert analysis["result"]["categories"] == categories
        action = "automation.routed" if expected == "done" else "automation.escalated"
        assert any(event["actor"] == "n8n" and event["action"] == action for event in detail["audit"])
        if expected == "done":
            assert detail["ticket"]["categories"] == categories
            assert detail["ticket"]["primary_team_id"] and detail["ticket"]["supporting_team_ids"]
            assert detail["ticket"]["primary_team_id"] not in detail["ticket"]["supporting_team_ids"]
        else: assert detail["ticket"]["escalated"] is True
        print(f"PASS: ticket {ticket['id']}, scheduled n8n -> {expected}, one mock analysis, 0 USD")
    after = request("GET", "/desk/api/overview")
    assert after["ai_cost_usd"] == after["analyzed_tickets"] == after["auto_triaged_tickets"] == 0
    print("PASS: duplicate submissions suppressed; mock excluded from real AI KPIs. No manual analysis request sent.")
    return 0


if __name__ == "__main__":
    try: raise SystemExit(main())
    except Exception:
        raise SystemExit("Demo workflow verification failed; inspect local job history. No secrets printed.")

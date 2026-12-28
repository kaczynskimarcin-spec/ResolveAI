"""Import and publish only ResolveAI workflows. Secrets travel over stdin, never CLI arguments."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from uuid import uuid4

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def docker_path():
    path = shutil.which("docker")
    candidates = [path, str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/DockerDesktop/resources/bin/docker.exe"), "C:/Program Files/Docker/Docker/resources/bin/docker.exe"]
    return next((value for value in candidates if value and Path(value).is_file()), "docker")


def run_docker(*arguments, data=None):
    result = subprocess.run([docker_path(), "compose", *arguments], cwd=ROOT, input=data, capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError("n8n command failed. No credential, command output or input payload printed.")
    return result.stdout


def ensure_secret(name):
    relative=str(ENV.relative_to(ROOT))
    tracked = subprocess.check_output(["git", "ls-files", relative], cwd=ROOT)
    ignored = subprocess.run(["git", "check-ignore", relative], cwd=ROOT, capture_output=True)
    if tracked.strip() or ignored.returncode != 0:
        raise RuntimeError(".env must be ignored and untracked before credentials can be configured.")
    existing = dotenv_values(ENV).get(name)
    if existing and len(existing) >= 32: return existing
    value = secrets.token_urlsafe(48)
    content = ENV.read_text(encoding="utf-8-sig") if ENV.exists() else ""
    import re
    line = name + "=" + value
    expression = r"(?m)^\s*(?:export\s+)?" + re.escape(name) + r"\s*=.*$"
    content = re.sub(expression, lambda _: line, content) if re.search(expression, content) else content.rstrip("\n") + "\n" + line + "\n"
    ENV.write_text(content, encoding="utf-8")
    return value


def workflow(scope="demo", port=None):
    port = port or {'demo':8001,'live':8000,'pilot':8002}[scope]
    base = f"http://host.docker.internal:{port}/desk/api/automation/jobs"
    credential_id = f"resolveai-{scope}-automation-v1"
    credentials = {"httpHeaderAuth": {"id": credential_id, "name": f"ResolveAI {scope} automation"}}
    def http(identifier, name, url, position, body=None):
        parameters = dict(method="POST", url=url, authentication="genericCredentialType", genericAuthType="httpHeaderAuth", options={"timeout": 45000})
        if body:
            parameters.update(sendBody=True, specifyBody="json", jsonBody=body)
        return dict(id=identifier, name=name, type="n8n-nodes-base.httpRequest", typeVersion=4.2,
                    position=position, parameters=parameters, credentials=deepcopy(credentials))
    nodes = [dict(id="schedule", name="Co 10 sekund", type="n8n-nodes-base.scheduleTrigger", typeVersion=1.2,
                  position=[0, 0], parameters={"rule": {"interval": [{"field": "seconds", "secondsInterval": 10}]}}),
             http("claim", "Odbierz jedno zadanie", base + "/claim", [240, 0]),
             http("analyze", "Analiza ze stałym ID", "=" + base + "/{{ $json.id }}/analyze", [480, 0], '={{ JSON.stringify({lease_token: $json.lease_token}) }}'),
             dict(id="branch", name="Routing dozwolony?", type="n8n-nodes-base.if", typeVersion=2.2, position=[720, 0],
                  parameters={"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                    "conditions": [{"id": "route", "leftValue": "={{ $json.disposition }}", "rightValue": "route", "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"}, "options": {}}),
             http("route", "Przypisz główny i wspierające", "=" + base + "/{{ $json.id }}/finish", [980, -100], '={{ JSON.stringify({lease_token: $json.lease_token, decision: "route"}) }}'),
             http("human", "Eskaluj do konsultanta", "=" + base + "/{{ $json.id }}/finish", [980, 100], '={{ JSON.stringify({lease_token: $json.lease_token, decision: "escalate"}) }}')]
    def edge(name): return {"node": name, "type": "main", "index": 0}
    return dict(id={'demo':'ResolveAIDemoV1','live':'ResolveAILiveV1','pilot':'ResolveAIPilotV1'}[scope], name="ResolveAI - automatyczny triage" + {'demo':' (lokalnie)','live':'','pilot':' (pilotaż)'}[scope],
                nodes=nodes, connections={"Co 10 sekund": {"main": [[edge("Odbierz jedno zadanie")]]},
                "Odbierz jedno zadanie": {"main": [[edge("Analiza ze stałym ID")]]},
                "Analiza ze stałym ID": {"main": [[edge("Routing dozwolony?")]]},
                "Routing dozwolony?": {"main": [[edge("Przypisz główny i wspierające")], [edge("Eskaluj do konsultanta")]]}},
                active=False, settings={"executionOrder": "v1", "saveDataSuccessExecution": "none", "saveDataErrorExecution": "none", "saveManualExecutions": False, "timezone": "Europe/Warsaw"})


def import_payload(kind, payload):
    filename = "/tmp/resolveai-" + uuid4().hex + ".json"
    # filename consists only of a fixed path and a hex UUID; no user-controlled shell text.
    command = f"umask 077; cat > {filename}; n8n import:{kind} --input={filename}; result=$?; rm -f {filename}; exit $result"
    run_docker("exec", "-T", "n8n", "sh", "-c", command, data=json.dumps(payload, ensure_ascii=False).encode())


def main():
    global ENV
    parser = argparse.ArgumentParser(description="Configure and publish a single ResolveAI n8n workflow; demo by default.")
    parser.add_argument("--scope", choices=("demo", "live", "pilot"), default="demo")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.scope=='pilot':ENV=ROOT/'.env.pilot'
    if args.port is not None and not 1024 <= args.port <= 65535: parser.error("Invalid backend port")
    try:
        token = ensure_secret("DEMO_AUTOMATION_TOKEN" if args.scope == "demo" else "AUTOMATION_TOKEN")
        definition = workflow(args.scope, args.port)
        credential = dict(id=f"resolveai-{args.scope}-automation-v1", name=f"ResolveAI {args.scope} automation",
                          type="httpHeaderAuth", data={"name": "X-ResolveAI-Token", "value": token})
        import_payload("credentials", [credential])
        import_payload("workflow", [definition])
        run_docker("exec", "-T", "n8n", "n8n", "publish:workflow", "--id=" + definition["id"])
    except Exception:
        print("n8n setup failed. Credentials remain private; inspect the local n8n configuration.", file=sys.stderr); return 1
    print(f"ResolveAI {args.scope} workflow imported and published. Reload the backend to load its local automation token.")
    return 0


if __name__ == "__main__": raise SystemExit(main())

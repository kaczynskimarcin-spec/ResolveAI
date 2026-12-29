# ResolveAI

**Python · FastAPI · PostgreSQL · SQLAlchemy** · Optional integrations with [n8n](n8n/README.md) and OpenAI

Working in IT support, I wanted employees to be able to say “My VPN won’t connect” without having to guess which team handles it.

![A ticket goes through triage to either guided self-service or an IT agent](docs/triage.svg)

## A day at Orion Works

Six teams share the queue at Orion Works, a fictional company. A fresh [demo database](demo/README.md) starts with 50 sample tickets and one overdue SLA case. The screenshots show a session with local rules, [eight open tickets](docs/screenshots/desk.png) and 52 resolved.

![Resolved tickets and their assigned teams](docs/screenshots/resolved.png)

| VPN connection | Suspicious invoice email |
| --- | --- |
| [![Employee confirms the VPN fix](docs/screenshots/vpn.png)](docs/screenshots/vpn.png) | [![Security Operations reviews an escalation](docs/screenshots/security.png)](docs/screenshots/security.png) |
| The employee tried three steps and confirmed the fix to close the ticket. | Security Operations received a high-priority ticket. Only an agent can send the draft reply. |

[View response and resolution deadlines](docs/screenshots/sla.png)

## Run locally

Use Python 3.13 in a virtual environment. Start Docker and configure [`.env`](docs/reference.md#przygotowanie-bazy-backendu) from [the example](https://github.com/kaczynskimarcin-spec/ResolveAI/blob/main/.env.example).

```sh
python -m pip install -r requirements.txt
docker compose up -d --wait postgres
python -m scripts.init_database
python -m scripts.start
```

Open the [employee portal](http://127.0.0.1:8001/portal) or the [IT desk](http://127.0.0.1:8001/desk). The local demo runs without login or an API key. Keep it on localhost.

[Polish guide and tests](docs/guide-pl.md) · [Architecture](docs/architecture.md) · [Evaluation results](docs/validation-report.md)
